"""闪亮奇珍折扣采购。"""

from collections.abc import Callable

from ok import TaskDisabledException, WaitFailedException

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList as F
from src.data.page import page_home, page_main
from src.icons import Icons
from src.image.stability import hamming_distance, perceptual_hash


class ShinyTreasureTask(BaseGameTask):
    """家园中枢 → 闪亮奇珍 → 角色养成 → 幻彩星结卡 → 奇波养成。"""

    CHARACTER, CARDS, KIBO = 222, 334, 446
    SHOP_COIN = (0.844, 0.01, 0.88, 0.074)
    DIALOG_COIN = (0.885, 0.01, 0.922, 0.074)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "闪亮奇珍"
        self.description = "按最大数量购买角色养成和奇波养成的折扣商品，星结卡只买幻彩"
        self.icon = Icons.Task

    def _coin(self, frame, opened):
        bounds = self.DIALOG_COIN if opened else self.SHOP_COIN
        return self.find_one(F.shiny_coin, box=self.box_of_screen(*bounds), frame=frame)

    def _wait_purchase_dialog(self, opened: bool, pre_action: Callable | None = None) -> None:
        """等待购买弹窗打开或关闭。

        Args:
            opened: True 等待弹窗打开，False 等待弹窗关闭并返回商品列表。
            pre_action: 仍处于来源页面时执行的操作，接收当前帧。
        """
        for frame in self.loop(10):
            if frame is None:
                continue
            if self._coin(frame, opened):
                return
            if pre_action and self._coin(frame, not opened):
                pre_action(frame)

    def _on_page(self, frame, page):
        """按左侧选中光圈确认商店分类。"""
        y = page
        area = self.box_of_screen(0.049, (y + 10) / 1080, 0.092, (y + 46) / 1080)
        return (
            self._coin(frame, False)
            and self.find_one(F.shiny_logo, frame=frame)
            and self.find_one(F.shiny_selected, box=area, frame=frame)
        )

    def _select_category(self, page) -> None:
        """点击分类直到对应光圈亮起。"""
        for frame in self.loop(10):
            if frame is None:
                continue
            if self._on_page(frame, page):
                return
            if self.find_one(F.shiny_logo, frame=frame) and self._coin(frame, False):
                self.click(0.07, page / 1080, after_sleep=1)
            elif entry := self.find_one(F.shiny_entry, frame=frame):
                self.click_box(entry, after_sleep=1)

    def _scroll_kibo(self) -> None:
        """在奇波养成分类内滚动，列表画面未变化时重试。"""
        before = None
        for frame in self.loop(10):
            if frame is None or not self._on_page(frame, self.KIBO):
                continue
            h, w = frame.shape[:2]
            current = perceptual_hash(frame[h // 6 : 3 * h // 4, w // 6 : 9 * w // 10])
            if before is not None and hamming_distance(before, current) > 8:
                return
            before = current
            self.scroll(0.5, 0.5, -24, after_sleep=1)

    def _targets(self, frame, page):
        """只搜索完整两行。星结卡页额外要求卡面匹配幻彩。"""
        area = self.box_of_screen(0.13, 0.09, 0.94, 0.80)
        badges = self.find_feature(F.shiny_discount, box=area, frame=frame)
        targets = []
        for badge in badges:
            x, y = badge.center()
            cx, cy = x / self.width + 104 / 1920, y / self.height + 91 / 1080
            card = self.box_of_screen(cx - 0.05, cy - 0.08, cx + 0.05, cy + 0.08)
            if self.find_one(F.shiny_sold, box=card, frame=frame):
                continue
            if page == self.CARDS and not self.find_one(F.shiny_rainbow, box=card, frame=frame):
                continue
            targets.append((cx, cy))
        return targets

    def _buy(self, page, count: int) -> None:
        """重新定位商品，确认滑块到顶后只提交一次，并等待可买数量减少。"""

        def open_item(frame):
            if self._on_page(frame, page):
                targets = self._targets(frame, page)
                if len(targets) == count:
                    self.click(*targets[0], after_sleep=1)

        self._wait_purchase_dialog(True, open_item)
        for frame in self.loop(10):
            if frame is None or not self._coin(frame, True):
                continue
            if self.find_one(F.shiny_maximum, frame=frame):
                self.click(0.665, 0.628, after_sleep=1)
                break
            self.click(0.762, 0.57, after_sleep=1)
        self._wait_purchase_dialog(False)
        for frame in self.loop(10, raise_if_time_out=WaitFailedException(f"Unconfirmed purchase: {page}")):
            if frame is not None and self._on_page(frame, page) and len(self._targets(frame, page)) < count:
                return

    def _buy_page(self, page) -> None:
        """每次结算后重新扫描，避免沿用列表重排前的坐标。"""
        for _ in range(12):
            for frame in self.loop(2, raise_if_time_out=False):
                if frame is not None and self._on_page(frame, page):
                    targets = self._targets(frame, page)
                    if targets:
                        break
            else:
                return
            self._buy(page, len(targets))
            if page == self.CARDS:
                return

    def run(self):
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()
        for page in (self.CHARACTER, self.CARDS, self.KIBO):
            self._select_category(page)
            self._buy_page(page)
        self._scroll_kibo()
        self._buy_page(self.KIBO)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_entry, frame=frame):
                break
            if self.find_one(F.shiny_logo, frame=frame):
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
