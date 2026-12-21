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

    CHARACTER, CARDS, KIBO, TREASURE, GIFT = CATEGORIES = (222, 334, 446, 558, 670)
    PURCHASE = -1
    DIALOG_COIN = (0.885, 0.01, 0.922, 0.074)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "闪亮奇珍"
        self.description = "按最大数量购买角色养成和奇波养成的折扣商品，星结卡只买幻彩"
        self.icon = Icons.Task

    def _get_page(self, frame) -> int | None:
        """优先识别购买弹窗，再按左栏光圈位置识别分类。未识别时返回 None。"""
        if self.find_one(F.shiny_coin, box=self.box_of_screen(*self.DIALOG_COIN), frame=frame):
            return self.PURCHASE
        area = self.box_of_screen(0.049, 232 / 1080, 0.092, 716 / 1080)
        if selected := self.find_one(F.shiny_selected, box=area, frame=frame):
            # 光圈模板中心在分类点击位置下方 28 像素（1080p）。
            y = selected.center()[1] * 1080 / self.height - 28
            for page in self.CATEGORIES:
                if abs(y - page) <= 18:
                    return page
        return None

    def _wait_page(self, target: int, pre_action: Callable | None = None) -> None:
        """等待目标分类或购买弹窗出现。

        Args:
            target: 目标分类或 PURCHASE。
            pre_action: 未到达时执行的操作，接收当前帧和识别到的页面。
        """
        for frame in self.loop(10):
            if frame is None:
                continue
            current = self._get_page(frame)
            if current == target:
                return
            if pre_action:
                pre_action(frame, current)

    def _scroll_kibo(self) -> None:
        """在奇波养成分类内滚动，列表画面未变化时重试。"""
        before = None
        for frame in self.loop(10):
            if frame is None or self._get_page(frame) != self.KIBO:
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

        def open_item(frame, current):
            if current == page:
                targets = self._targets(frame, page)
                if len(targets) == count:
                    self.click(*targets[0], after_sleep=1)

        self._wait_page(self.PURCHASE, open_item)
        for frame in self.loop(10):
            if frame is None or self._get_page(frame) != self.PURCHASE:
                continue
            if self.find_one(F.shiny_maximum, frame=frame):
                self.click(0.665, 0.628, after_sleep=1)
                break
            self.click(0.762, 0.57, after_sleep=1)
        self._wait_page(page)
        for frame in self.loop(10, raise_if_time_out=WaitFailedException(f"Unconfirmed purchase: {page}")):
            if frame is not None and self._get_page(frame) == page and len(self._targets(frame, page)) < count:
                return

    def _buy_page(self, page) -> None:
        """每次结算后重新扫描，避免沿用列表重排前的坐标。"""
        for _ in range(12):
            for frame in self.loop(2, raise_if_time_out=False):
                if frame is not None and self._get_page(frame) == page:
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

        def select_category(frame, current):
            if current in self.CATEGORIES:
                self.click(0.07, page / 1080, after_sleep=1)
            elif current is None and (entry := self.find_one(F.shiny_entry, frame=frame)):
                self.click_box(entry, after_sleep=1)

        for page in (self.CHARACTER, self.CARDS, self.KIBO):
            self._wait_page(page, select_category)
            self._buy_page(page)
        self._scroll_kibo()
        self._buy_page(self.KIBO)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_entry, frame=frame):
                break
            if self._get_page(frame) in self.CATEGORIES:
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
