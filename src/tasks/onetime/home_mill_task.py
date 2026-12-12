"""家园磨坊生产。复用家园建筑扫描，按配置轮流排产并领取成品。"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

import cv2
import numpy as np
from ok import Box, TaskDisabledException

from src.data.feature_list import FeatureList
from src.data.page import page_home_building
from src.icons import Icons
from src.tasks.home_orders.interface import is_detail, item_name, material_choice_info
from src.tasks.onetime.home_building_task import HomeBuildingTask
from src.tasks.onetime.home_daily_task import HomeDailyTask

_RECIPE_GRID = (0.24, 0.14, 0.63, 0.82)
# 与家园订单共用的生产界面。只读标题行，排除上方类别和下方库存。
_DETAIL_TITLE = (0.655, 0.186, 0.765, 0.225)
_INGREDIENT = (0.676, 0.334)
_QUANTITY_MAX = (0.866, 0.770)
_QUANTITY = (0.730, 0.747, 0.797, 0.789)
_START_BUTTON = (0.766, 0.839)
_PICKER_COUNTS = (0.28, 0.422, 0.72, 0.485)
_PICKER_CONFIRM = (0.729, 0.694)
_PICKER_CLOSE = (0.822, 0.264)
_PICKER_BUTTON_BOX = (0.640, 0.665, 0.820, 0.725)
_FIRST_CLAIM_BOX = (0.21, 0.49, 0.248, 0.555)
_CARD_DIM_LEVEL = 215
_CARD_DIM_DELTA = 10

# 磨坊的 7 种产物：配置标签（可翻译）→ assets/lang/home_mill.json 里的匹配键。
PRODUCTS = (
    ("生产·盐", "product_salt"),
    ("生产·金麦面粉", "product_wheat_flour"),
    ("生产·新月薯泥", "product_moon_potato"),
    ("生产·狼椒粉", "product_wolf_pepper"),
    ("生产·红茄酱", "product_tomato_sauce"),
    ("生产·玉米粉", "product_corn_flour"),
    ("生产·派派粉", "product_pie_flour"),
)
PRODUCT_LABELS = {key: label for label, key in PRODUCTS}


def normalize(text) -> str:
    """统一 OCR 文本格式。

    Args:
        text: 待处理的识别文本。

    Returns:
        去除空白并统一全半角和大小写的字符串。
    """
    return "".join(unicodedata.normalize("NFKC", text or "").split()).casefold()


def _amounts(text: str, *, unit_cost: int | None = None) -> tuple[float, int] | None:
    """解析选料弹窗中的库存和用量。

    Args:
        text: 库存文本，可带单位和分母。
        unit_cost: 仅显示库存时使用的单份用量。

    Returns:
        库存和用量组成的二元组。无法解析或用量为零时返回 None。
    """
    text = normalize(text).replace("⁄", "/").replace("∕", "/")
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


def _join_words(words: list[Box]) -> list[Box]:
    """合并同一行相邻的 OCR 文本片段。

    Args:
        words: 待合并的文字框列表。

    Returns:
        合并后的文字框列表，保留不同卡片的独立位置。
    """
    lines: list[Box] = []
    for word in sorted(words, key=lambda b: b.x):
        if not word.name:
            continue
        for i, line in enumerate(lines):
            height = max(line.height, word.height)
            gap = word.x - (line.x + line.width)
            if not -height * 0.3 <= gap <= height or abs(line.center()[1] - word.center()[1]) > height * 0.45:
                continue
            lines[i] = Box(
                line.x,
                min(line.y, word.y),
                to_x=word.x + word.width,
                to_y=max(line.y + line.height, word.y + word.height),
                name=f"{line.name}{word.name}",
            )
            break
        else:
            lines.append(word)
    return lines


class HomeMillTask(HomeBuildingTask):
    """磨坊生产：先收菜，再按配置的优先级把配方排进磨坊队列。"""

    MAX_BUILDINGS = 1
    building_feature = FeatureList.home_building_mill

    IDLE_SLOT_BOX = (0.105, 0.510, 0.165, 0.866)
    QUEUE_CAPACITY = 4
    UNIT_COST: Final = 3
    MIN_BATCH_SIZE: Final = 2

    def __init__(self, *args, **kwargs):
        """初始化磨坊生产配置。

        Args:
            *args: 传给建筑任务基类的位置参数。
            **kwargs: 传给建筑任务基类的关键字参数。
        """
        super().__init__(*args, **kwargs)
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
                "灰卡用相对亮度判定": False,
            }
        )
        produce_note = "要在磨坊里生产的产物；按下面的先后顺序排队，原料不够的自动跳过。"
        self.config_description = {label: produce_note for label, _ in PRODUCTS}
        self.config_description.update(
            {
                "优先高品质食材": "配方原料可替换时，从左往右（低品质→高品质）挑哪一端。",
                "先执行家园每日收菜": "开始生产前先跑一次「家园每日」的收菜，保证原料入账。",
                "循环执行": "队列满后等待下一轮，按顺序轮流排产。所有启用的配方均未排产成功时结束。",
                "灰卡用相对亮度判定": "默认按绝对亮度判灰卡（1080p SDR 实测）。开 HDR 或显卡色彩增强时勾上，"
                "改成与同帧其它卡片比亮度：只有明显更暗才算灰卡；同帧其它产物卡片不足 2 张时不判灰卡。",
            }
        )

    def is_building_open(self) -> bool:
        """等待翻书动画结束并检查磨坊页面。

        Returns:
            识别到磨坊操作界面时返回 True。
        """
        # 翻书动画可能超过基类点击后的等待时间。等图标落位，避免基类再次点击详情页。
        if self._in_mill(self.frame):
            return True
        for frame in self.loop(1.5, raise_if_time_out=False):
            if self._in_mill(frame):
                return True
            if frame is not None and self._ui_page_appear_in_frame(page_home_building, frame):
                break
            self.sleep(0.1)
        return False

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

    def _in_picker(self, frame) -> bool:
        """检查选料弹窗是否打开。

        Args:
            frame: 待检查的游戏画面。

        Returns:
            识别到选料弹窗时返回 True。
        """
        if frame is None:
            return False
        # 短文本（如日文「使用」）或禁用按钮可能不满足按钮检测，沿用家园订单的弹窗识别。
        if material_choice_info(frame) is not None:
            return True
        h, w = frame.shape[:2]
        if np.median(frame[round(0.41 * h) : round(0.43 * h), round(0.49 * w) : round(0.51 * w)]) < 200:
            return False
        if any(
            np.median(frame[int(y * h) - 3 : int(y * h) + 3, int(x * w) - 3 : int(x * w) + 3]) >= 120
            for x, y in ((0.30, 0.20), (0.05, 0.50))
        ):
            return False
        return (
            self.find_button(self.box_of_screen(*_PICKER_BUTTON_BOX), frame=frame, name="mill_material_use") is not None
        )

    def _words(self, frame, box, *, enlarge=False):
        """识别指定区域的文字并合并相邻片段。

        Args:
            frame: 当前游戏画面。
            box: 相对屏幕的左、上、右、下边界。
            enlarge: 是否将区域放大两倍后识别。

        Returns:
            映射到原图坐标的文字框列表。没有画面时返回空列表。
        """
        if frame is None:
            return []
        if not enlarge:
            return _join_words(self.ocr(*box, frame=frame, threshold=0.35))
        # ok-script 的 target_height 只做缩小。小字漏检时放大局部，再映射回原帧。
        h, w = frame.shape[:2]
        left, top, right, bottom = (round(v * size) for v, size in zip(box, (w, h, w, h), strict=True))
        crop = cv2.resize(frame[top:bottom, left:right], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        return [
            Box(left + word.x / 2, top + word.y / 2, word.width / 2, word.height / 2, name=word.name)
            for word in _join_words(self.ocr(frame=crop, threshold=0.35))
        ]

    def _matches(self, key, text, *, suffix=False):
        """按各语言的匹配规则检查识别文本。

        Args:
            key: 语言资源中的匹配键。
            text: OCR 识别文本。
            suffix: 是否只要求末尾匹配，以兼容品质前缀。

        Returns:
            任一语言的规则命中时返回 True。
        """
        # 游戏和脚本可以使用不同语言。保留原文供日文匹配，同时兼容简繁混识。
        module = self.lang.home_order if key == "queue_idle" else self.lang.home_mill
        matchers = self.fix_match_regex(module.matchers_for_all_locales(key))
        for value in {normalize(text), normalize(item_name(text))}:
            for matcher in matchers:
                if isinstance(matcher, str):
                    expected = normalize(matcher)
                    if value == expected or (suffix and value.endswith(expected)):
                        return True
                elif suffix:
                    if any(m.end() == len(value) for m in matcher.finditer(value)):
                        return True
                elif matcher.fullmatch(value):
                    return True
        return False

    def _leave_interrupted_mill(self):
        """关闭残留的选料弹窗，若仍在磨坊则退回建筑管理。"""
        self._close_picker()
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
        except TaskDisabledException:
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
            if self._count_idle_slots(frame) or self.find_one(
                FeatureList.home_hatch_collect, box=self.box_of_screen(*_FIRST_CLAIM_BOX), frame=frame
            ):
                return
            self.sleep(3)

    def _count_idle_slots(self, frame) -> int | None:
        """统计生产队列中的空位图标。

        Args:
            frame: 当前磨坊画面。没有可用画面时传 None。

        Returns:
            命中的空位数，范围为 0 到 QUEUE_CAPACITY（含）。
            没有可用画面时返回 None。
        """
        if frame is None:
            return None
        return len(
            self.find_feature(
                FeatureList.home_production_idle,
                box=self.box_of_screen(*self.IDLE_SLOT_BOX),
                frame=frame,
                limit=self.QUEUE_CAPACITY,
            )
        )

    def _wait_idle_count(self, accept_idle=None, settle_time: float = 0, raise_on_timeout: bool = True) -> int | None:
        """等待生产队列的空位数量满足条件。

        Args:
            accept_idle: 接收空位数的判定函数，省略时接受任意有效计数。
            settle_time: 判定条件需要连续满足的秒数。
            raise_on_timeout: 超时时是否抛出异常。

        Returns:
            满足条件的空位数，0 表示队列已满。关闭超时异常后，超时返回 None。

        Raises:
            RuntimeError: 等待超时且启用了超时异常。
        """

        def match_idle_count():
            """用单元素元组保留零空位这一有效结果。"""
            frame = self.frame
            if self._in_mill(frame):
                free = self._count_idle_slots(frame)
                if free is not None and (accept_idle is None or accept_idle(free)):
                    # 0 个空位也是有效计数，包装后 wait_until 不会当成未命中。
                    return (free,)
            return None

        match = self.wait_until(match_idle_count, time_out=5, settle_time=settle_time)
        if match is not None:
            return match[0]
        if raise_on_timeout:
            raise RuntimeError(self.tr("磨坊操作未确认，请检查游戏画面和生产队列。"))
        return None

    def _collect(self) -> None:
        """领取已完成的产物，空位未增加时重试一次。"""
        free = self._wait_idle_count()
        assert free is not None
        area = self.box_of_screen(*_FIRST_CLAIM_BOX)

        for attempt in range(2):
            if not self._wait_click_claim(area) and attempt == 0:
                return
            updated = self._wait_idle_count(lambda count: count > free, settle_time=1, raise_on_timeout=False)
            if updated is not None:
                self.logger.info(f"磨坊领取已确认，空位 {free} → {updated}")
                return
            self.logger.info(f"磨坊第 {attempt + 1} 次领取未确认，领取前有 {free} 个空位")
        self.log_warning("磨坊领取未确认，重新检查队列")

    def _process_round(self, enabled_recipes: list[str]) -> bool:
        """领取一次成品，轮流尝试配方直到队列已满或无法继续排产。

        Args:
            enabled_recipes: 按配置顺序排列的已启用配方标识。

        Returns:
            队列已满时返回 True，所有配方均未成功时返回 False。
        """
        self._collect()
        while idle_count := self._wait_idle_count():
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

    def _produce_one(self, recipe: str, idle_count: int) -> bool:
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
        if not self._select_recipe(card, recipe):
            self.logger.info(f"磨坊跳过 {recipe}，未确认配方选中")
            return False
        if not self._pick_material(recipe):
            return False
        quantity = self._set_max(recipe, idle_count)
        if quantity is None:
            return False
        self.logger.info(f"磨坊开始生产 {recipe} × {quantity}，排产前有 {idle_count} 个空位")
        self.click(*_START_BUTTON)
        # 连续命中 1 秒，避免单帧漏检被误判为排产成功。
        if self._wait_idle_count(lambda count: count == idle_count - 1, settle_time=1, raise_on_timeout=False) is None:
            self.logger.info(f"磨坊跳过 {recipe}，未确认排产后空位减少")
            return False
        return True

    def _set_max(self, recipe: str, idle_count: int) -> int | None:
        """点击 MAX 并核对生产数量。

        Args:
            recipe: 当前选中的配方标识。
            idle_count: 排产前的空位数，用于检查队列是否变化。

        Returns:
            达到最低批量的生产份数，超时仍无法确认时返回 None。
        """
        self.click(*_QUANTITY_MAX, after_sleep=0.3)
        quantity = None
        for frame in self.loop(3, raise_if_time_out=False):
            if (
                self._in_mill(frame)
                and self._detail_matches(frame, recipe)
                and self._count_idle_slots(frame) == idle_count
            ):
                quantity = self._quantity(frame)
                if quantity is not None and quantity >= self.MIN_BATCH_SIZE:
                    return quantity
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {recipe}，MAX 后未确认可排产，最后读到的数量为 {quantity}")
        return None

    def _select_recipe(self, card, key):
        """点击配方卡片并核对详情标题。

        Args:
            card: 配方名称的文字框。
            key: 目标配方标识。

        Returns:
            详情标题匹配目标配方时返回 True。
        """
        x, y = card.center()
        for dx in (0.09, 0.0):
            self.click(int(x + dx * self.width), int(y))
            for frame in self.loop(1.5, raise_if_time_out=False):
                if self._in_mill(frame) and self._detail_matches(frame, key):
                    return True
                self.sleep(0.15)
        return False

    def _detail_matches(self, frame, key):
        """检查详情标题是否以目标产物名称结尾。

        Args:
            frame: 当前磨坊画面。
            key: 目标配方标识。

        Returns:
            标题匹配时返回 True。
        """
        # 详情可能带品质前缀。只匹配标题末尾，防止西语 sal 命中 salsa de tomate。
        return any(self._matches(key, word.name, suffix=True) for word in self._words(frame, _DETAIL_TITLE))

    def _quantity(self, frame):
        """读取生产数量框中的份数。

        Args:
            frame: 当前磨坊画面。

        Returns:
            识别到的整数份数，无法确定唯一数字时返回 None。
        """
        words = self._words(frame, _QUANTITY)
        value = normalize(words[0].name) if len(words) == 1 else ""
        return int(value) if value.isdecimal() else None

    def _card_level(self, frame, word):
        """测量配方标题上方的背景亮度。

        Args:
            frame: 当前磨坊画面。
            word: 配方标题的文字框。

        Returns:
            区域平均亮度，区域为空时返回 None。
        """
        h, w = frame.shape[:2]
        cx, cy = word.center()
        x1, x2 = max(int(cx - 0.02 * w), 0), max(int(cx + 0.02 * w), 0)
        y1, y2 = max(int(cy - 0.035 * h), 0), max(int(cy - 0.012 * h), 0)
        roi = frame[y1:y2, x1:x2]
        return float(roi.mean()) if roi.size else None

    def _product_levels(self, frame, words, exclude=None) -> list[float]:
        """收集同一画面中其他配方卡片的亮度。

        Args:
            frame: 当前磨坊画面。
            words: 配方区域内的文字框列表。
            exclude: 需要排除的目标文字框。

        Returns:
            可用于比较的卡片背景亮度列表。
        """
        levels = []
        for word in words:
            if word is exclude:
                continue
            if not any(self._matches(key, word.name) for _, key in PRODUCTS):
                continue
            level = self._card_level(frame, word)
            if level is not None:
                levels.append(level)
        return levels

    def _card_dimmed(self, frame, word, key=None, words=None) -> bool:
        """按固定亮度阈值或同帧其他卡片的亮度判断配方是否置灰。

        Args:
            frame: 当前磨坊画面。
            word: 目标配方标题的文字框。
            key: 用于日志的配方标识。
            words: 同帧文字框列表，省略时按需重新识别。

        Returns:
            确认卡片置灰时返回 True，亮度信息不足时返回 False。
        """
        level = self._card_level(frame, word)
        if level is None:
            return False
        if self.config.get("灰卡用相对亮度判定", False):
            peers = self._product_levels(
                frame,
                words if words is not None else self._words(frame, _RECIPE_GRID),
                exclude=word,
            )
            if len(peers) < 2:
                return False  # 同帧其它卡片不足 2 张：宁可不跳过，也不按失准的参照判死
            reference = float(np.median(peers))
            dimmed = level < reference - _CARD_DIM_DELTA
        else:
            dimmed = level < _CARD_DIM_LEVEL
        if dimmed:
            self.log_info(f"Card looks grey (level {level:.0f}), skipped: {PRODUCT_LABELS.get(key, '')}")
        return dimmed

    def _find_recipe(self, key):
        """在配方列表中查找可选卡片。

        Args:
            key: 目标配方标识。

        Returns:
            配方标题的文字框，卡片置灰或查找超时时返回 None。
        """
        enlarge = False
        for frame in self.loop(3, raise_if_time_out=False):
            if self._in_mill(frame):
                words = self._words(frame, _RECIPE_GRID, enlarge=enlarge)
                for word in words:
                    if self._matches(key, word.name):
                        return None if self._card_dimmed(frame, word, key, words) else word
                enlarge = True
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {key}，未找到配方")
        return None

    def _pick_material(self, key):
        """按品质偏好选择库存足够生产最低批量的原料。

        Args:
            key: 目标配方标识，用于记录跳过原因。

        Returns:
            确认选料并返回磨坊，或已关闭固定原料详情时返回 True。库存不足或未确认选料时返回 False。

        Raises:
            RuntimeError: 跳过配方时无法关闭选料弹窗。
        """

        def popup():
            """识别选料弹窗或固定原料详情。

            Returns:
                选料弹窗返回 picker，物品详情返回 detail，未命中返回 None。
            """
            frame = self.frame
            if self._in_picker(frame):
                return "picker"
            if frame is not None and is_detail(frame):
                return "detail"
            return None

        result = self.wait_until(
            popup, time_out=6, pre_action=lambda: self.click(*_INGREDIENT, after_sleep=1), settle_time=0
        )
        if not result:
            self.logger.info(f"磨坊跳过 {key}，未识别到选料弹窗或物品详情")
            return False
        if result == "detail":
            self.send_key("esc", after_sleep=0.4)
            return True

        # 不同配方的选项数和起点不同。按实际库存文字定位，跳过库存不足的品质。
        enlarge = False
        for frame in self.loop(2, raise_if_time_out=False):
            if not self._in_picker(frame):
                continue
            slots = [
                (word.center(), amounts)
                for word in self._words(frame, _PICKER_COUNTS, enlarge=enlarge)
                if (amounts := _amounts(word.name, unit_cost=self.UNIT_COST))
            ]
            if slots:
                break
            enlarge = not enlarge
            self.sleep(0.15)
        else:
            self.logger.info(f"磨坊跳过 {key}，未读到品质库存")
            self._close_picker()
            return False
        minimum_stock = self.UNIT_COST * self.MIN_BATCH_SIZE
        available = [center for center, (owned, cost) in slots if owned >= max(cost, minimum_stock)]
        if not available:
            self.logger.info(f"磨坊跳过 {key}，没有品质满足最低库存 {minimum_stock}")
            self._close_picker()
            return False
        x, y = max(available) if self.config.get("优先高品质食材", False) else min(available)
        self.click(x, y - round(0.05 * self.height))
        for frame in self.loop(2, raise_if_time_out=False):
            if self._in_picker(frame) and self._slot_selected(frame, x, y):
                break
            self.sleep(0.15)
        else:
            self.logger.info(f"磨坊跳过 {key}，未确认品质选中")
            self._close_picker()
            return False
        self.click(*_PICKER_CONFIRM)
        for frame in self.loop(3, raise_if_time_out=False):
            if self._in_mill(frame) and not self._in_picker(frame):
                return True
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {key}，未确认选料完成")
        self._close_picker()
        return False

    @staticmethod
    def _slot_selected(frame, x, y):
        """检查原料槽上边缘的金色选中标记。

        Args:
            frame: 选料弹窗画面。
            x: 库存文字中心的横坐标，单位为像素。
            y: 库存文字中心的纵坐标，单位为像素。

        Returns:
            检测到连续的金色高亮时返回 True。
        """
        # 选中槽位的上边缘有一条连续的金色高亮，避免点空后确认了默认品质。
        h, w = frame.shape[:2]
        strip = frame[y - round(0.126 * h) : y - round(0.086 * h), x - round(0.019 * w) : x + round(0.019 * w)]
        hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, np.array([12, 32, 190]), np.array([35, 255, 255]))
        return bool((gold > 0).mean(axis=1).max() > 0.5)

    def _close_picker(self):
        """关闭已打开的选料弹窗并等待其消失。

        Raises:
            RuntimeError: 点击关闭后仍未确认弹窗消失。
        """
        if not self._in_picker(self.next_frame()):
            return
        self.click(*_PICKER_CLOSE)
        for frame in self.loop(3, raise_if_time_out=False):
            if frame is not None and not self._in_picker(frame):
                return
            self.sleep(0.15)
        raise RuntimeError(self.tr("磨坊操作未确认，请检查游戏画面和生产队列。"))
