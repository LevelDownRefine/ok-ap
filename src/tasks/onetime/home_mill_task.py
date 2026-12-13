"""家园磨坊生产。复用家园建筑扫描，按配置轮流排产并领取成品。"""

from __future__ import annotations

import re
from typing import Final

from ok import TaskDisabledException

from src.data.feature_list import FeatureList
from src.data.page import page_home_building
from src.icons import Icons
from src.tasks.home_orders.interface import clean
from src.tasks.onetime.home_building_task import HomeBuildingTask, MaterialPicker, PickerCloseTimeout
from src.tasks.onetime.home_daily_task import HomeDailyTask

_QUANTITY_MAX = (0.866, 0.770)
_QUANTITY = (0.730, 0.747, 0.797, 0.789)
_START_BUTTON = (0.766, 0.839)
_PICKER_COUNTS = (0.28, 0.422, 0.72, 0.485)
_UI_TIMEOUT = 10
# 按磨坊卡片的固定顺序列出配方图标。
PRODUCTS = (
    ("生产·盐", FeatureList.home_mill_salt),
    ("生产·金麦面粉", FeatureList.home_mill_wheat_flour),
    ("生产·新月薯泥", FeatureList.home_mill_moon_potato),
    ("生产·狼椒粉", FeatureList.home_mill_wolf_pepper),
    ("生产·红茄酱", FeatureList.home_mill_tomato_sauce),
    ("生产·玉米粉", FeatureList.home_mill_corn_flour),
    ("生产·派派粉", FeatureList.home_mill_pie_flour),
)


def _amounts(text: str, *, unit_cost: int | None = None) -> tuple[float, int] | None:
    """解析选料弹窗中的库存和用量。

    Args:
        text: 库存文本，可带单位和分母。
        unit_cost: 仅显示库存时使用的单份用量。

    Returns:
        库存和用量组成的二元组。无法解析或用量为零时返回 None。
    """
    text = clean(text).casefold().replace("⁄", "/").replace("∕", "/")
    if unit_cost is not None and "/" not in text:
        text = f"{text}/{unit_cost}"
    match = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?([km万萬]?)/(\d{1,3}(?:,\d{3})+|\d+)", text)
    if not match:
        return None
    whole, decimal, unit, required = match.groups()
    total = int(required.replace(",", ""))
    if not total or (decimal and not unit):
        return None
    scale = {"": 1, "k": 1000, "m": 1000000, "万": 10000, "萬": 10000}[unit]
    return float(whole.replace(",", "") + (decimal or "")) * scale, total


class HomeMillTask(HomeBuildingTask):
    """磨坊生产：先收菜，再按配置的优先级把配方排进磨坊队列。"""

    MAX_BUILDINGS = 1
    building_feature = FeatureList.home_building_mill

    UNIT_COST: Final = 3
    MIN_BATCH_SIZE: Final = 2

    def __init__(self, *args, **kwargs):
        """初始化磨坊生产配置。

        Args:
            *args: 传给建筑任务基类的位置参数。
            **kwargs: 传给建筑任务基类的关键字参数。
        """
        super().__init__(*args, **kwargs)
        self.picker = MaterialPicker(self)
        self.name = "磨坊生产"
        self.description = "在家园中枢的磨坊里按优先级自动生产。"
        self.icon = Icons.Task
        self.default_config = {label: True for label, _ in PRODUCTS}
        self.default_config.update(
            {
                "优先高品质食材": False,
                "先执行家园每日收菜": True,
                "循环执行": False,
                "循环间隔(秒)": 0,
            }
        )
        produce_note = "要在磨坊里生产的产物；按下面的先后顺序排队，原料不够的自动跳过。"
        self.config_description = {label: produce_note for label, _ in PRODUCTS}
        self.config_description.update(
            {
                "优先高品质食材": "配方原料可替换时，从左往右（低品质→高品质）挑哪一端。",
                "先执行家园每日收菜": "开始生产前先跑一次「家园每日」的收菜，保证原料入账。",
                "循环执行": "队列满后等待下一轮，按顺序轮流排产。所有启用的配方均未排产成功时结束。",
            }
        )

    def _in_mill(self, frame) -> bool:
        """根据磨坊图标和页面状态判断是否已进入磨坊。

        Args:
            frame: 待检查的游戏画面。

        Returns:
            命中磨坊图标且已离开建筑管理页时返回 True。
        """
        # 网格滚动时同一图标也可能经过详情页左侧，需排除建筑管理页。
        if frame is None:
            return False
        icon = self.find_one(
            self.building_feature,
            box=self.box_of_screen(0.1224, 0.3454, 0.2010, 0.4389),
            threshold=0.6,
            frame=frame,
        )
        return icon is not None and not self._ui_page_appear_in_frame(page_home_building, frame)

    def _leave_interrupted_mill(self):
        """关闭残留的选料弹窗，若仍在磨坊则退回建筑管理。"""
        self.picker.ensure_close(require_picker=True)
        if self._in_mill(self.next_frame()):
            self.send_key("esc", after_sleep=1)
            self.ui_ensure(page_home_building)

    def run(self) -> None:
        """按配置收取家园产物并查找磨坊。

        Raises:
            RuntimeError: 未找到磨坊或无法确认磨坊操作。
        """
        self.total_started = 0
        self._recipe_offset = 0
        self._mill_found = False
        self.info_set(self.tr("已排产"), 0)
        self._leave_interrupted_mill()
        if self.config.get("先执行家园每日收菜", True):
            self._claim_home_daily()
        super().run()
        if not self._mill_found:
            raise RuntimeError(self.tr("未在建筑管理中找到磨坊，请确认磨坊建在「生产建筑」里"))

    def process_building(self) -> None:
        """留在同一座磨坊内完成所有轮次，正常退出由建筑基类负责。"""
        self._mill_found = True
        enabled_recipes = [key for label, key in PRODUCTS if self.config.get(label, True)]
        try:
            while self._process_round(enabled_recipes):
                if not enabled_recipes or not self.config.get("循环执行", False):
                    break
                self._wait_next_round()
        except (TaskDisabledException, PickerCloseTimeout):
            raise
        except Exception:
            # 识别失败时尽量收起已知界面，保留原始异常。停止任务后不再发送操作。
            try:
                self._leave_interrupted_mill()
            except TaskDisabledException:
                raise
            except Exception as exc:
                self.log_warning(f"Could not leave the mill: {exc}")
            raise

    def _claim_home_daily(self):
        """尝试收取家园产物，收取失败时记录警告并继续磨坊任务。"""
        # claim 自己通过页面拓扑回到家园中枢。
        try:
            task = self.get_task_by_class(HomeDailyTask)
            if task is not None:
                task.claim()
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_warning(f"Home daily claim failed, continue with the mill: {exc}")

    def _wait_next_round(self):
        """等待配置的间隔，自动模式下等待空位或领取按钮出现。"""
        try:
            interval = self.config_float("循环间隔(秒)")
        except ValueError:
            interval = 0
        if interval > 0:
            self.sleep(interval)
            return
        for frame in self.loop(6 * 3600, raise_if_time_out=False):
            if not self._in_mill(frame):
                return
            if self.queue.get_available_num(frame) or self.find_one(
                FeatureList.home_hatch_collect, box=self.box_of_screen(*self.queue.CLAIM_BOX), frame=frame
            ):
                return
            self.sleep(3)

    def _process_round(self, enabled_recipes: list[FeatureList]) -> bool:
        """领取一次成品，轮流尝试配方直到队列已满或无法继续排产。

        Args:
            enabled_recipes: 按配置顺序排列的已启用配方标识。

        Returns:
            队列已满时返回 True，所有配方均未成功时返回 False。
        """
        available = self.queue.wait_available_num()
        if (
            available < self.queue.CAPACITY
            and self.queue.wait_click_claim()
            and not self.queue.wait_update(
                available, post_action=lambda: self.queue.wait_click_claim(time_out=1, after_sleep=0)
            )
        ):
            self.log_warning("磨坊领取未确认，重新检查队列")
        while idle_count := self.queue.wait_available_num():
            for step in range(len(enabled_recipes)):
                index = (self._recipe_offset + step) % len(enabled_recipes)
                if self._produce_one(enabled_recipes[index], idle_count):
                    self._recipe_offset = (index + 1) % len(enabled_recipes)
                    self.total_started += 1
                    self.info_set(self.tr("已排产"), self.total_started)
                    break
            else:
                self.logger.info(f"磨坊剩余 {idle_count} 个空位，无配方排产成功，结束任务")
                return False
        return True

    def _produce_one(self, recipe: FeatureList, idle_count: int) -> bool:
        """尝试将一批产物加入队列。

        Args:
            recipe: 目标配方标识。
            idle_count: 排产前的空位数。

        Returns:
            空位减少一个并持续一秒时返回 True，跳过配方或未确认排产时返回 False。
        """
        card = self._find_recipe(recipe)
        if card is None:
            return False
        if not self._select_recipe(card):
            self.logger.info(f"磨坊跳过 {recipe}，未确认配方选中")
            return False
        # 盐只有一种品质，无需打开选料弹窗。
        if recipe != FeatureList.home_mill_salt and not self._pick_material(recipe):
            return False
        quantity = self._set_max(card, idle_count)
        if quantity is None:
            return False
        self.logger.info(f"磨坊开始生产 {recipe} × {quantity}，排产前有 {idle_count} 个空位")

        def start():
            # 仅在配方和生产数量仍与预览一致时重试。
            frame = self.frame
            if self._recipe_selected(frame, card) and self._quantity(frame) == quantity:
                self.click(*_START_BUTTON, after_sleep=1)
            else:
                self.sleep(0.15)

        if not self.queue.wait_update(idle_count, post_action=start, expected=idle_count - 1):
            self.logger.info(f"磨坊跳过 {recipe}，未确认排产后空位减少")
            return False
        return True

    def _set_max(self, card, idle_count: int) -> int | None:
        """点击 MAX 并核对生产数量。

        Args:
            card: 当前配方图标的匹配框。
            idle_count: 排产前的空位数，用于检查队列是否变化。

        Returns:
            达到最低批量的生产份数，超时仍无法确认时返回 None。
        """
        self.click(*_QUANTITY_MAX, after_sleep=0.3)
        quantity = None
        for frame in self.loop(_UI_TIMEOUT, raise_if_time_out=False):
            if (
                self._in_mill(frame)
                and self._recipe_selected(frame, card)
                and self.queue.get_available_num(frame) == idle_count
            ):
                quantity = self._quantity(frame)
                if quantity is not None and quantity >= self.MIN_BATCH_SIZE:
                    return quantity
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {card.name}，MAX 后未确认可排产，最后读到的数量为 {quantity}")
        return None

    def _find_recipe(self, recipe):
        """在配方图标的固定位置附近查找，容许列表轻微偏移。

        Args:
            recipe: 配方图标模板。

        Returns:
            图标匹配框，超时未找到时返回 None。
        """
        for frame in self.loop(_UI_TIMEOUT, raise_if_time_out=False):
            if self._in_mill(frame) and (
                card := self.find_one(recipe, frame=frame, horizontal_variance=0.01, vertical_variance=0.025)
            ):
                return card
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {recipe}，未找到配方图标")
        return None

    def _recipe_selected(self, frame, card) -> bool:
        """匹配目标卡片左上角的选中框。

        Args:
            frame: 当前磨坊画面。
            card: 配方图标的匹配框。

        Returns:
            目标卡片显示选中框时返回 True。
        """
        x, y = card.center()
        x, y = x / self.width, y / self.height
        area = self.box_of_screen(x - 0.14, y - 0.08, x - 0.10, y - 0.02)
        return self.find_one(FeatureList.home_mill_recipe_selected, box=area, frame=frame) is not None

    def _select_recipe(self, card) -> bool:
        """点击配方图标并等待选中框出现。

        Args:
            card: 配方图标的匹配框。

        Returns:
            确认选中目标卡片时返回 True。
        """
        return bool(
            self.wait_until(
                lambda: self._recipe_selected(self.frame, card),
                pre_action=lambda: self.click_box(card, after_sleep=0.4),
                time_out=_UI_TIMEOUT,
                settle_time=0,
            )
        )

    def _quantity(self, frame):
        """读取生产数量框中的份数。

        Args:
            frame: 当前磨坊画面。

        Returns:
            识别到的整数份数，无法确定唯一数字时返回 None。
        """
        words = self.ocr(*_QUANTITY, frame=frame)
        value = clean(words[0].name) if len(words) == 1 else ""
        return int(value) if value.isdecimal() else None

    def _pick_material(self, key):
        """按品质偏好选择库存足够生产最低批量的原料。

        Args:
            key: 目标配方标识，用于记录跳过原因。

        Returns:
            确认选料并返回磨坊时返回 True。库存不足或未确认选料时返回 False。

        Raises:
            RuntimeError: 跳过配方时无法关闭选料弹窗。
        """

        if not self.picker.ensure_open():
            self.logger.info(f"磨坊跳过 {key}，未识别到选料弹窗")
            self.picker.ensure_close()
            return False

        for frame in self.loop(_UI_TIMEOUT, raise_if_time_out=False):
            if not self.picker.is_open(frame):
                continue
            slots = [
                (word, amounts)
                for word in self.ocr(*_PICKER_COUNTS, frame=frame)
                if (amounts := _amounts(word.name, unit_cost=self.UNIT_COST))
            ]
            if slots:
                break
            self.sleep(0.15)
        else:
            self.logger.info(f"磨坊跳过 {key}，未读到品质库存")
            self.picker.ensure_close()
            return False

        minimum_stock = self.UNIT_COST * self.MIN_BATCH_SIZE
        available = [word for word, (owned, cost) in slots if owned >= max(cost, minimum_stock)]
        if not available:
            self.logger.info(f"磨坊跳过 {key}，没有品质满足最低库存 {minimum_stock}")
            self.picker.ensure_close()
            return False
        choose = max if self.config.get("优先高品质食材", False) else min
        material = choose(available, key=lambda word: word.center()[0])
        if self.picker.ensure_select(material) and self.picker.ensure_confirm():
            return True
        self.logger.info(f"磨坊跳过 {key}，未确认选料完成")
        self.picker.ensure_close()
        return False
