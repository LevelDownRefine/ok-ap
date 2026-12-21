"""闪亮奇珍折扣采购。"""

from collections.abc import Callable

from ok import TaskDisabledException

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList as F
from src.data.page import page_home, page_main
from src.icons import Icons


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

    def _buy_page(self, page: int, feature: F) -> None:
        """购买当前分类的可见商品，连续 2 秒未找到目标时结束。

        Args:
            page: 允许点击商品的分类。
            feature: 折扣标记或幻彩星结卡模板。
        """
        area = self.box_of_screen(0.13, 0.09, 0.94, 0.80)
        idle_since = None
        pending = False
        for frame in self.loop(40):
            if frame is None:
                continue
            current = self._get_page(frame)
            if current == self.PURCHASE and pending:
                if self.find_one(F.shiny_maximum, frame=frame):
                    self.click(0.665, 0.628, after_sleep=1)
                    pending = False
                else:
                    self.click(0.762, 0.57, after_sleep=1)
            if current != page:
                continue

            item = self.find_one(feature, box=area, frame=frame)
            if item and feature == F.shiny_rainbow and self.find_one(F.shiny_sold, box=item, frame=frame):
                item = None
            if not item:
                if idle_since is None:
                    idle_since = self.active_time()
                elif self.active_time() - idle_since >= 2:
                    return
                continue

            idle_since = None
            pending = True
            if feature == F.shiny_discount:
                # 折扣标记位于左上角，点击商品图标中心。
                x, y = item.center()
                self.click(x / self.width + 104 / 1920, y / self.height + 91 / 1080, after_sleep=1)
            else:
                self.click_box(item, after_sleep=1)

    def run(self):
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()

        def select_category(frame, current):
            if current in self.CATEGORIES:
                self.click(0.07, page / 1080, after_sleep=1)
            elif current is None and (entry := self.find_one(F.shiny_entry, frame=frame)):
                self.click_box(entry, after_sleep=1)

        for page, feature in (
            (self.CHARACTER, F.shiny_discount),
            (self.CARDS, F.shiny_rainbow),
            (self.KIBO, F.shiny_discount),
        ):
            self._wait_page(page, select_category)
            self._buy_page(page, feature)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_entry, frame=frame):
                break
            if self._get_page(frame) in self.CATEGORIES:
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
