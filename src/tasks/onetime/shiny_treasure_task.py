"""闪亮奇珍折扣采购。"""

from collections.abc import Callable

from ok import TaskDisabledException, WaitFailedException

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList as F
from src.data.page import page_home, page_main
from src.icons import Icons


class ShinyTreasureTask(BaseGameTask):
    """家园中枢 → 闪亮奇珍 → 角色养成 → 幻彩星结卡 → 奇波养成。"""

    PAGES = (F.shiny_character, F.shiny_cards, F.shiny_kibo)
    TAB_Y = (222, 334, 446, 557, 670)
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
        """核对商店、当前分类和列表位置，避免滚动过程中误买相邻分类。"""
        index = 2 if page == F.shiny_tail else self.PAGES.index(page)
        y = self.TAB_Y[index]
        area = self.box_of_screen(0.049, (y + 10) / 1080, 0.092, (y + 46) / 1080)
        return (
            self._coin(frame, False)
            and self.find_one(F.shiny_logo, frame=frame)
            and self.find_one(F.shiny_selected, box=area, frame=frame)
            and self.find_one(page, frame=frame)
        )

    def _select_category(self, page) -> None:
        """点击分类或向下滚动，直到目标页的标题图标就位。"""
        for frame in self.loop(10):
            if frame is None:
                continue
            if self._on_page(frame, page):
                return
            if page == F.shiny_tail:
                if self._on_page(frame, F.shiny_kibo):
                    self.scroll(0.5, 0.5, -24, after_sleep=1)
            elif self.find_one(F.shiny_logo, frame=frame) and self._coin(frame, False):
                self.click(0.07, self.TAB_Y[self.PAGES.index(page)] / 1080, after_sleep=1)
            elif entry := self.find_one(F.shiny_entry, frame=frame):
                self.click_box(entry, after_sleep=1)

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
            if page == F.shiny_cards and not self.find_one(F.shiny_rainbow, box=card, frame=frame):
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
        self._select_category(page)
        for _ in range(12):
            for frame in self.loop(2, raise_if_time_out=False):
                if frame is not None and self._on_page(frame, page):
                    targets = self._targets(frame, page)
                    if targets:
                        break
            else:
                return
            self._buy(page, len(targets))
            if page == F.shiny_cards:
                return

    def run(self):
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()
        for page in (*self.PAGES, F.shiny_tail):
            self._buy_page(page)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_entry, frame=frame):
                break
            if self.find_one(F.shiny_logo, frame=frame):
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
