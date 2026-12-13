"""家园磨坊生产。复用家园建筑扫描，按配置轮流排产并领取成品。"""

from __future__ import annotations

import re

import cv2
import numpy as np
from ok import TaskDisabledException

from src.data.feature_list import FeatureList
from src.data.page import page_home_building
from src.icons import Icons
from src.tasks.home_orders.interface import clean, item_name
from src.tasks.onetime.home_building_task import HomeBuildingTask
from src.tasks.onetime.home_daily_task import HomeDailyTask

_RECIPE_GRID = (0.24, 0.14, 0.63, 0.82)
# 与家园订单共用的生产界面。只读标题行，排除上方类别和下方库存。
_DETAIL_TITLE = (0.655, 0.186, 0.765, 0.225)
_INGREDIENT = (0.676, 0.334)
_MIN_BATCH_SIZE = 2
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


def normalize(text: str | None) -> str:
    """统一 OCR 文本的空白、全角字符和大小写。

    Args:
        text: 待清理的识别文本。

    Returns:
        清理后的文本，输入为 None 时返回空字符串。
    """
    return clean(text or "").casefold()


def _has_enough_stock(text: str, minimum: int) -> bool:
    """判断当前品质的原料是否足够排产。

    Args:
        text: 选料弹窗中的库存文本，例如「411」或「1.5万」。
        minimum: 最低原料数量。

    Returns:
        库存达到最低数量时返回 True，无法识别时返回 False。
    """
    text = normalize(text)
    integer = r"(?:\d+|\d{1,3}(?:,\d{3})+)"
    if re.fullmatch(integer, text):
        return int(text.replace(",", "")) >= minimum

    match = re.fullmatch(rf"({integer}(?:\.\d+)?)([km万萬])", text)
    if not match:
        return False
    number, unit = match.groups()
    scale = {"k": 1_000, "m": 1_000_000, "万": 10_000, "萬": 10_000}
    return float(number.replace(",", "")) >= minimum / scale[unit]


class HomeMillTask(HomeBuildingTask):
    """磨坊生产：先收菜，再按配置的优先级把配方排进磨坊队列。"""

    MAX_BUILDINGS = 1
    building_feature = FeatureList.home_building_mill

    IDLE_SLOT_BOX = (0.105, 0.510, 0.165, 0.866)
    QUEUE_CAPACITY = 4
    UNIT_COST = 3  # 当前磨坊配方每份消耗 3 个原料。

    def __init__(self, *args, **kwargs):
        """初始化磨坊任务和排产配置。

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
                "循环间隔(秒)": "两轮之间等多久；0 表示自动等队列空出位置（推荐），填正数就固定等这么多秒。",
                "灰卡用相对亮度判定": "默认按绝对亮度判灰卡（1080p SDR 实测）。开 HDR 或显卡色彩增强时勾上，"
                "改成与同帧其它卡片比亮度：只有明显更暗才算灰卡；同帧其它产物卡片不足 2 张时不判灰卡。",
            }
        )

    def _in_mill(self, frame) -> bool:
        """通过磨坊图标识别生产界面，并排除建筑管理页。

        Args:
            frame: 当前游戏画面。

        Returns:
            确认处于磨坊生产界面时返回 True。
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
        """检查原料选择弹窗是否可见。

        Args:
            frame: 当前游戏画面。

        Returns:
            在指定区域找到「使用」按钮时返回 True。
        """
        if frame is None:
            return False
        return (
            self.find_one(FeatureList.confirm_button_2, box=self.box_of_screen(*_PICKER_BUTTON_BOX), frame=frame)
            is not None
        )

    def _matches(self, key, text, *, suffix=False):
        """使用各语言的匹配规则核对识别文本。

        Args:
            key: 产物或队列状态的匹配键。
            text: OCR 识别文本。
            suffix: 是否允许匹配内容前带有品质等前缀。

        Returns:
            任一语言的规则匹配成功时返回 True。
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
        """清理上次中断时遗留的选料弹窗和磨坊界面。"""
        self._close_picker()
        if self._in_mill(self.next_frame()):
            self.send_key("esc", after_sleep=1)
            self.ui_ensure(page_home_building)

    def run(self) -> None:
        """重置排产进度，按配置收菜后进入建筑管理查找磨坊。"""
        self.total_started = 0
        self._product_offset = 0
        self.info_set(self.tr("已排产"), 0)
        self._leave_interrupted_mill()
        if self.config.get("先执行家园每日收菜", True):
            self._claim_home_daily()
        super().run()

    def process_building(self) -> None:
        """在当前磨坊领取产物并排产。

        开启循环时，满队列等待下一轮。有空位但整轮排产失败，且领取未腾出新空位时结束。
        """
        keys = [key for label, key in PRODUCTS if self.config.get(label, True)]
        try:
            while True:
                free = self._collect()
                started = self._produce(keys, free)
                after = self._collect()
                if not self.config.get("循环执行", False) or not keys:
                    break
                # _produce 还有空位时返回，说明已整轮未排产。只有收取腾出新空位才需要再试。
                if after and after == free - started:
                    self.logger.info(f"磨坊整轮未排产，仍有 {after} 个空位，结束循环")
                    break
                self._wait_next_round(after)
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
        """尝试执行家园每日收菜，收菜失败时记录警告并继续排产。"""
        # claim 自己通过页面拓扑回到家园中枢。
        try:
            task = self.get_task_by_class(HomeDailyTask)
            if task is not None:
                task.claim()
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_warning(f"Home daily claim failed, continue with the mill: {exc}")

    def _wait_next_round(self, free):
        """等待配置的循环间隔。间隔为零且队列已满时，等待空位或可领取产物出现。

        Args:
            free: 领取后的队列空位数。
        """
        try:
            interval = self.config_float("循环间隔(秒)")
        except ValueError:
            interval = 0
        if interval > 0:
            self.sleep(interval)
            return
        if free:
            return
        for frame in self.loop(6 * 3600, raise_if_time_out=False):
            if not self._in_mill(frame):
                return
            if self._count_idle_slots(frame) != free or self.find_one(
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
        """等待队列空位数满足指定条件。

        Args:
            accept_idle: 接收空位数的判断函数。省略时接受任意有效计数，包括零。
            settle_time: 条件需要连续成立的秒数。
            raise_on_timeout: 超时时是否抛出异常。

        Returns:
            满足条件的空位数。超时且未要求抛出异常时返回 None。

        Raises:
            RuntimeError: 等待超时且 raise_on_timeout 为 True。
        """

        def match_idle_count():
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

    def _collect(self) -> int:
        """领取已完成的产物，并核对领取后的空位数。

        Returns:
            当前队列空位数，没有可领取产物时返回原空位数。

        Raises:
            RuntimeError: 无法读取队列，或重试领取后仍未确认空位增加。
        """
        free = self._wait_idle_count()
        assert free is not None
        area = self.box_of_screen(*_FIRST_CLAIM_BOX)

        for attempt in range(2):
            if not self._wait_click_claim(area) and attempt == 0:
                return free
            updated = self._wait_idle_count(lambda count: count > free, settle_time=1, raise_on_timeout=False)
            if updated is not None:
                self.logger.info(f"磨坊领取已确认，空位 {free} → {updated}")
                return updated
            self.logger.info(f"磨坊第 {attempt + 1} 次领取未确认，领取前有 {free} 个空位")
        raise RuntimeError(self.tr("磨坊操作未确认，请检查游戏画面和生产队列。"))

    def _produce(self, keys, free):
        """从上次成功排产的下一项开始轮流尝试，直到队列满或整轮没有成功排产。

        Args:
            keys: 按配置顺序排列的启用配方键。
            free: 开始排产时的队列空位数。

        Returns:
            本次成功加入队列的批次数，每批占用一个空位。
        """
        started = 0
        while free and keys:
            previous_free = free
            offset = self._product_offset
            for step in range(len(keys)):
                index = (offset + step) % len(keys)
                if not self._produce_one(keys[index], free):
                    continue
                self._product_offset = (index + 1) % len(keys)
                free -= 1
                started += 1
                self.total_started += 1
                self.info_set(self.tr("已排产"), self.total_started)
                if not free:
                    break
            if free == previous_free:
                break
        return started

    def _produce_one(self, key, free):
        """尝试按最大可生产份数提交一批产物。

        Args:
            key: 目标配方键。
            free: 提交前的队列空位数。

        Returns:
            确认空位减少一格时返回 True。提交前跳过配方时返回 False。

        Raises:
            RuntimeError: 点击生产后无法确认队列变化，停止排产以免重复提交。
        """
        card = self._find_recipe(key)
        if card is None:
            return False
        if not self._select_recipe(card, key):
            self.logger.info(f"磨坊跳过 {key}，未确认配方已选中")
            return False
        # 盐只有一种原料品质，直接通过 MAX 确认可生产数量。
        if key != "product_salt" and not self._pick_material(key, self.UNIT_COST):
            self._close_picker()
            self.wait_building_open()
            return False
        self.click(*_QUANTITY_MAX, after_sleep=0.3)
        quantity = None
        for frame in self.loop(3, raise_if_time_out=False):
            if self._in_mill(frame) and self._detail_matches(frame, key) and self._count_idle_slots(frame) == free:
                quantity = self._quantity(frame)
                if quantity is not None and quantity >= _MIN_BATCH_SIZE:
                    break
            self.sleep(0.15)
        else:
            self.logger.info(f"磨坊跳过 {key}，MAX 后未确认可排产，最后读到的数量为 {quantity}")
            return False
        self.logger.info(f"磨坊开始生产 {key} × {quantity}，排产前有 {free} 个空位")
        self.click(*_START_BUTTON)
        # 连续命中 1 秒后才确认，避免单帧漏检被误判为排产成功。
        self._wait_idle_count(lambda count: count == free - 1, settle_time=1)
        return True

    def _select_recipe(self, card, key):
        """尝试点击卡片的不同位置，等待详情切换到目标配方。

        Args:
            card: 配方名称的识别框。
            key: 目标配方键。

        Returns:
            确认详情标题匹配时返回 True，重试后仍未匹配时返回 False。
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
        """核对详情标题，允许产物名称带品质前缀。

        Args:
            frame: 磨坊画面。
            key: 目标配方键。

        Returns:
            标题末尾匹配目标产物时返回 True。
        """
        # 详情可能带品质前缀。只匹配标题末尾，防止西语 sal 命中 salsa de tomate。
        return any(self._matches(key, word.name, suffix=True) for word in self.ocr(*_DETAIL_TITLE, frame=frame))

    def _quantity(self, frame):
        """读取生产数量栏中的数字。

        Args:
            frame: 磨坊画面。

        Returns:
            当前选中的生产份数。未识别到唯一的纯数字时返回 None。
        """
        words = self.ocr(*_QUANTITY, frame=frame)
        value = normalize(words[0].name) if len(words) == 1 else ""
        return int(value) if value.isdecimal() else None

    def _card_level(self, frame, word):
        """测量配方标题上方的卡片底色。

        Args:
            frame: 磨坊画面。
            word: 配方标题识别框。

        Returns:
            取样区域的平均亮度，区域为空时返回 None。
        """
        h, w = frame.shape[:2]
        cx, cy = word.center()
        x1, x2 = max(int(cx - 0.02 * w), 0), max(int(cx + 0.02 * w), 0)
        y1, y2 = max(int(cy - 0.035 * h), 0), max(int(cy - 0.012 * h), 0)
        roi = frame[y1:y2, x1:x2]
        return float(roi.mean()) if roi.size else None

    def _product_levels(self, frame, words, exclude=None) -> list[float]:
        """收集同帧其他配方卡片的亮度作为参照。

        Args:
            frame: 磨坊画面。
            words: 配方列表的文字识别框。
            exclude: 需要排除的标题识别框。

        Returns:
            所有成功取样的配方卡片亮度。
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
        """根据标题上方的底色判断配方卡片是否置灰。

        Args:
            frame: 磨坊画面。
            word: 目标卡片的标题识别框。
            key: 用于记录日志的配方键。
            words: 同帧的配方列表识别结果。相对亮度模式下省略时重新识别。

        Returns:
            卡片亮度低于阈值时返回 True。取样失败或相对模式下参照卡片不足两张时返回 False。
        """
        level = self._card_level(frame, word)
        if level is None:
            return False
        if self.config.get("灰卡用相对亮度判定", False):
            peers = self._product_levels(
                frame,
                words if words is not None else self.ocr(*_RECIPE_GRID, frame=frame),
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
        """在配方列表中查找目标卡片。

        Args:
            key: 目标配方键。

        Returns:
            配方名称的识别框。卡片置灰或超时未找到时返回 None。
        """
        for frame in self.loop(3, raise_if_time_out=False):
            if self._in_mill(frame):
                words = self.ocr(*_RECIPE_GRID, frame=frame)
                for word in words:
                    if self._matches(key, word.name):
                        return None if self._card_dimmed(frame, word, key, words) else word
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {key}，未找到配方")
        return None

    def _pick_material(self, key, unit_cost):
        """按品质偏好选择库存足够的原料并确认使用。

        Args:
            key: 用于记录跳过原因的配方键。
            unit_cost: 生产一份所需的原料数量。

        Returns:
            确认返回磨坊时返回 True。库存不足或无法确认选料时返回 False，由调用方清理弹窗。
        """
        if not self.wait_feature(
            FeatureList.confirm_button_2,
            box=self.box_of_screen(*_PICKER_BUTTON_BOX),
            time_out=10,
            post_action=lambda: self.click(*_INGREDIENT, after_sleep=1),
            raise_if_not_found=False,
        ):
            self.logger.info(f"磨坊跳过 {key}，未识别到选料弹窗")
            return False

        # 不同配方的选项数和起点不同。按实际库存文字定位，跳过库存不足的品质。
        for frame in self.loop(2, raise_if_time_out=False):
            if not self._in_picker(frame):
                continue
            if slots := self.ocr(*_PICKER_COUNTS, frame=frame):
                break
            self.sleep(0.15)
        else:
            self.logger.info(f"磨坊跳过 {key}，未识别到原料库存")
            return False
        minimum_stock = unit_cost * _MIN_BATCH_SIZE
        available = [word.center() for word in slots if _has_enough_stock(word.name, minimum_stock)]
        if not available:
            self.logger.info(f"磨坊跳过 {key}，没有品质满足最低库存 {minimum_stock}")
            return False
        x, y = max(available) if self.config.get("优先高品质食材", False) else min(available)
        self.click(x, y - round(0.05 * self.height))
        for frame in self.loop(2, raise_if_time_out=False):
            if self._in_picker(frame) and self._slot_selected(frame, x, y):
                break
            self.sleep(0.15)
        else:
            self.logger.info(f"磨坊跳过 {key}，未确认选中原料品质")
            return False
        self.click(*_PICKER_CONFIRM)
        for frame in self.loop(3, raise_if_time_out=False):
            if self._in_mill(frame) and not self._in_picker(frame):
                return True
            self.sleep(0.15)
        self.logger.info(f"磨坊跳过 {key}，选料后未确认返回磨坊")
        return False

    @staticmethod
    def _slot_selected(frame, x, y):
        """检查原料卡片上边缘是否有连续的金色高亮。

        Args:
            frame: 选料弹窗画面。
            x: 库存文字中心的横坐标。
            y: 库存文字中心的纵坐标。

        Returns:
            检测到选中高亮时返回 True。
        """
        # 选中槽位的上边缘有一条连续的金色高亮，避免点空后确认了默认品质。
        h, w = frame.shape[:2]
        strip = frame[y - round(0.126 * h) : y - round(0.086 * h), x - round(0.019 * w) : x + round(0.019 * w)]
        hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, np.array([12, 32, 190]), np.array([35, 255, 255]))
        return bool((gold > 0).mean(axis=1).max() > 0.5)

    def _close_picker(self):
        """关闭仍在显示的选料弹窗，等待「使用」按钮消失。

        Raises:
            RuntimeError: 关闭后仍无法确认弹窗消失。
        """
        if not self._in_picker(self.next_frame()):
            return
        self.click(*_PICKER_CLOSE)
        for frame in self.loop(3, raise_if_time_out=False):
            if frame is not None and not self._in_picker(frame):
                return
            self.sleep(0.15)
        raise RuntimeError(self.tr("磨坊操作未确认，请检查游戏画面和生产队列。"))
