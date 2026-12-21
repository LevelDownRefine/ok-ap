"""闪亮奇珍折扣采购。"""

from ok import TaskDisabledException

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList as F
from src.data.page import page_home, page_main
from src.icons import Icons


class ShinyTreasureTask(BaseGameTask):
    """家园中枢 → 闪亮奇珍 → 角色养成 → 幻彩星结卡 → 奇波养成。"""

    CHARACTER, CARDS, KIBO, TREASURE, GIFT = CATEGORIES = (222, 334, 446, 558, 670)
    PURCHASE = -1
    PURCHASE_MAX = -2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "闪亮奇珍"
        self.description = "按最大数量购买角色养成和奇波养成的折扣商品，星结卡只买幻彩"
        self.icon = Icons.Task

    def _get_page(self, frame) -> int | None:
        """优先识别购买弹窗，再按左栏光圈位置识别分类。未识别时返回 None。"""
        track = self.box_of_screen(0.57, 0.54, 0.715, 0.60)
        if slider := self.find_one(F.shiny_slider, box=track, frame=frame):
            x = slider.center()[0] * 1920 / self.width
            return self.PURCHASE_MAX if abs(x - 1338) <= 3 else self.PURCHASE
        area = self.box_of_screen(0.049, 232 / 1080, 0.092, 716 / 1080)
        if selected := self.find_one(F.shiny_selected, box=area, frame=frame):
            # 光圈模板中心在分类点击位置下方 28 像素（1080p）。
            y = selected.center()[1] * 1080 / self.height - 28
            for page in self.CATEGORIES:
                if abs(y - page) <= 18:
                    return page
        return None

    def _wait_page(self, target: int) -> None:
        """进入闪亮奇珍并点击目标分类，直到对应光圈亮起。"""
        for frame in self.loop(10):
            if frame is None:
                continue
            current = self._get_page(frame)
            if current == target:
                return
            if current in self.CATEGORIES:
                self.click(0.07, target / 1080, after_sleep=1)
            elif current is None and (entry := self.find_one(F.shiny_entry, frame=frame)):
                self.click_box(entry, after_sleep=1)

    def _find_item(self, frame, features: list[F]):
        """以折扣标记定位商品，仅在同一张商品卡内检查其余模板。"""
        area = self.box_of_screen(0.13, 0.09, 0.94, 0.80)
        badge, *required = features
        if not required:
            return self.find_one(badge, box=area, frame=frame)
        for item in self.find_feature(badge, box=area, frame=frame):
            x, y = item.center()
            left, top = x / self.width, y / self.height
            card = self.box_of_screen(left, top, left + 210 / 1920, top + 200 / 1080)
            if all(self.find_one(key, box=card, frame=frame) for key in required):
                return item
        return None

    def _buy_page(self, page: int, features: list[F]) -> None:
        """购买当前分类的可见商品，连续 2 秒未找到目标时结束。

        Args:
            page: 允许点击商品的分类。
            features: 首项为折扣标记，其余为该商品必须匹配的模板。
        """
        idle_since = None
        for frame in self.loop(40):
            if frame is None or self.is_loading_screen(frame):
                idle_since = None
                continue
            current = self._get_page(frame)
            if current == self.PURCHASE_MAX:
                idle_since = None
                self.click(0.665, 0.628)
            elif current == self.PURCHASE:
                idle_since = None
                self.click(0.762, 0.57)
            elif current == page and (item := self._find_item(frame, features)):
                idle_since = None
                self.click_box(item)
            elif self.handle_claim_popup(frame):
                idle_since = None
            elif idle_since is None:
                idle_since = self.active_time()
            elif self.active_time() - idle_since >= 2:
                return
            self.sleep(0.2)

    def run(self):
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()

        for page, features in (
            (self.CHARACTER, [F.shiny_discount]),
            (self.CARDS, [F.shiny_discount, F.shiny_rainbow]),
            (self.KIBO, [F.shiny_discount]),
        ):
            self._wait_page(page)
            self._buy_page(page, features)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_entry, frame=frame):
                break
            if self._get_page(frame) in self.CATEGORIES:
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
