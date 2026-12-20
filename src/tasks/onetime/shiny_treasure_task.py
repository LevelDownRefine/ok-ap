"""闪亮奇珍按勾选的商品购买，单次运行每种最多提交一次。"""

from collections.abc import Callable

from ok import TaskDisabledException, WaitFailedException

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList as F
from src.data.page import page_home, page_main
from src.icons import Icons

ITEMS = {
    "惊雷锐冠": F.shiny_crown,
    "蝶变映镜": F.shiny_butterfly,
    "无畏荣章": F.shiny_badge,
    "怨念的气息": F.shiny_breath,
    "火热的熔岩": F.shiny_lava,
    "格外坚硬的矿石": F.shiny_ore,
    "地底的宝物": F.shiny_relic,
    "雷鸣活木": F.shiny_wood,
    "血月雾华": F.shiny_flower,
    "明暗石": F.shiny_stone,
}


class ShinyTreasureTask(BaseGameTask):
    """家园中枢 → 闪亮奇珍 → 奇波养成 → 按最大数量购买。"""

    TAB_Y = (222, 334, 446, 557, 670)
    SHOP_COIN = (0.844, 0.01, 0.88, 0.074)
    DIALOG_COIN = (0.885, 0.01, 0.922, 0.074)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "闪亮奇珍"
        self.description = "按最大数量购买勾选的奇波养成材料"
        self.icon = Icons.Task
        self.default_config.update(dict.fromkeys(ITEMS, False))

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

    def _select_category(self, index: int) -> None:
        """点击左侧分类，等待对应位置出现选中光圈。"""
        y = self.TAB_Y[index]
        area = self.box_of_screen(0.049, (y + 10) / 1080, 0.092, (y + 46) / 1080)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_logo, frame=frame) and self._coin(frame, False):
                if self.find_one(F.shiny_selected, box=area, frame=frame):
                    return
                self.click(0.07, y / 1080, after_sleep=1)
            elif entry := self.find_one(F.shiny_entry, frame=frame):
                self.click_box(entry, after_sleep=1)

    def _sold_out(self, frame, feature):
        """识别当前商品卡片中央的售罄标记。"""
        row, col = divmod(list(ITEMS.values()).index(feature), 6)
        x, y = 402 + col * 257, 291 + row * 360
        area = self.box_of_screen((x - 45) / 1920, (y - 24) / 1080, (x + 45) / 1920, (y + 24) / 1080)
        return self.find_one(F.shiny_sold, box=area, frame=frame)

    def _buy(self, feature) -> None:
        """只在商品可见且未售罄时打开弹窗，确认滑块到顶后提交一次。"""

        def open_item(frame):
            if not self.find_one(F.shiny_logo, frame=frame):
                return
            item = self.find_one(feature, frame=frame)
            if item and not self._sold_out(frame, feature):
                self.click_box(item, after_sleep=1)

        for frame in self.loop(3, raise_if_time_out=False):
            if frame is None or not self._coin(frame, False):
                continue
            if self._sold_out(frame, feature):
                return
            if self.find_one(feature, frame=frame):
                break
        else:
            return
        self._wait_purchase_dialog(True, open_item)
        for frame in self.loop(10):
            if frame is None or not self._coin(frame, True):
                continue
            if self.find_one(F.shiny_maximum, frame=frame):
                self.click(0.665, 0.628, after_sleep=1)
                break
            self.click(0.762, 0.57, after_sleep=1)
        self._wait_purchase_dialog(False)
        for frame in self.loop(10, raise_if_time_out=WaitFailedException(f"Unconfirmed purchase: {feature}")):
            if frame is not None and self._coin(frame, False) and self._sold_out(frame, feature):
                return

    def run(self):
        requested = [feature for name, feature in ITEMS.items() if self.config[name] is True]
        if not requested:
            return
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()
        self._select_category(2)
        for feature in requested:
            self._buy(feature)
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(F.shiny_entry, frame=frame):
                break
            if self.find_one(F.shiny_logo, frame=frame):
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
