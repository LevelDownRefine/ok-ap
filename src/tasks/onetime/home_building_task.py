"""家园建筑列表扫描与任务基类。"""

from __future__ import annotations

from typing import Final

from ok.feature.Box import Box

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList
from src.data.page import page_home, page_home_building, page_main
from src.image.stability import hamming_distance, perceptual_hash


class HomeBuildingTask(BaseGameTask):
    """扫描并处理家园建筑。

    家园建筑扫描流程：
    ├─ 进入建筑管理
    ├─ 每轮扫描两行
    │  ├─ _find_row_buildings 多帧检测建筑，按行列去重
    │  ├─ 按行列倒序逐个调用 _visit_building
    │  │  ├─ 点击建筑，等待生产队列出现
    │  │  ├─ 调用子类处理建筑
    │  │  └─ 返回建筑管理
    │  ├─ 每处理完一个建筑计数一次，达到数量上限立即停止
    │  └─ 向下滚动两行，画面未移动则停止
    └─ 扫描结束后返回主界面
    """

    ROW_COUNT: Final = 2
    COLUMN_COUNT: Final = 4
    ROW_BOUNDARIES: Final = (0.20, 0.78)
    COLUMN_BOUNDARIES: Final = (0.08, 0.80)
    MAX_SCROLLS: Final = 5
    MAX_BUILDINGS: int
    building_feature: FeatureList

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.queue = ProductionQueue(self)

    def is_building_open(self, frame=None) -> bool:
        """判断生产队列是否可见。"""
        return self.find_one(FeatureList.home_production_queue, box=self.box_of_screen(0.175, 0.65, 0.26, 0.81), threshold=0.8, frame=frame) is not None

    def wait_building_open(self, pre_action=None) -> None:
        """等待普通布局或锻造铺的生产队列出现。

        Args:
            pre_action: 每次检查前执行的操作。
        """
        self.wait_feature(
            FeatureList.home_production_queue,
            box=self.box_of_screen(0.175, 0.65, 0.26, 0.81),
            threshold=0.8,
            time_out=10,
            pre_action=pre_action,
            raise_if_not_found=True,
        )

    def process_building(self) -> None:
        """处理已打开的建筑，由子类实现。"""
        raise NotImplementedError

    def _find_row_buildings(self) -> dict[tuple[int, int], Box]:
        """多帧识别两行建筑，并按行列去重。

        Returns:
            dict[tuple[int, int], Box]: 行列序号到匹配位置的映射。
        """
        area = self.box_of_screen(
            self.COLUMN_BOUNDARIES[0], self.ROW_BOUNDARIES[0], self.COLUMN_BOUNDARIES[-1], self.ROW_BOUNDARIES[-1]
        )
        stations: dict[tuple[int, int], Box] = {}
        # 建筑图标会变化，多帧扫描并按列去重，避免漏检或重复处理。
        for frame in self.loop(2, raise_if_time_out=False):
            for station in self.find_feature(self.building_feature, box=area, frame=frame, threshold=0.8):
                column = int((station.center()[0] - area.x) * self.COLUMN_COUNT / area.width)
                row = int((station.center()[1] - area.y) * self.ROW_COUNT / area.height)
                if 0 <= column < self.COLUMN_COUNT and 0 <= row < self.ROW_COUNT and (row, column) not in stations:
                    stations[row, column] = station
        return stations

    def _visit_building(self, station: Box) -> None:
        """进入建筑，处理后返回建筑管理。

        Args:
            station: 建筑模板匹配框。
        """

        def enter():
            # 翻书时建筑列表已消失，避免再次点击详情页。
            if self.ui_page_appear(page_home_building):
                self.click_box(station, after_sleep=1)

        self.wait_building_open(pre_action=enter)
        self.logger.info(f"建筑扫描：已进入坐标 {station.center()} 的建筑")
        self.process_building()
        self.send_key("esc", after_sleep=1)
        self.ui_ensure(page_home_building)

    def _scroll_to_next_row_at_end(self) -> bool:
        """向下滚动两行，并判断列表是否已到末尾。

        Returns:
            bool: 滚动前后的列表画面近似不变时返回 True。
        """
        area = self.box_of_screen(0.0880, 0.1213, 0.7995, 0.8694)
        before = perceptual_hash(area.crop_frame(self.next_frame()))
        self.scroll_relative(0.5, 0.5, -18, after_sleep=0.2)
        after = perceptual_hash(area.crop_frame(self.next_frame()))
        return hamming_distance(before, after) <= 3

    def run(self) -> None:
        """遍历建筑列表，处理目标建筑并返回主界面。"""
        self.ui_ensure(page_home)
        self.wait_click_feature(FeatureList.home_building_manage, time_out=10, raise_if_not_found=True, after_sleep=1)
        self.ui_ensure(page_home_building)
        matched = 0
        for scroll_index in range(self.MAX_SCROLLS):
            self.logger.info(f"建筑扫描：检查第 {scroll_index * self.ROW_COUNT + 1} 行起的两行")
            stations = self._find_row_buildings()
            # 末尾画面可能与上一屏重叠，倒数第二行可能已识别过，因此先处理最后一行。
            for indices in sorted(stations, reverse=True):
                self._visit_building(stations[indices])
                matched += 1
                if matched >= self.MAX_BUILDINGS:
                    break
            if matched >= self.MAX_BUILDINGS or self._scroll_to_next_row_at_end():
                self.logger.info("建筑扫描：结束")
                break
        else:
            self.logger.warning(f"建筑扫描：达到 {self.MAX_SCROLLS} 次滚动上限")
        self.ui_ensure(page_main)


class ProductionQueue:
    """操作建筑详情左侧的四个队列槽位。"""

    CAPACITY: Final = 4
    IDLE_SLOT_BOX: Final = (0.105, 0.510, 0.165, 0.866)
    CLAIM_BOX: Final = (0.18, 0.49, 0.25, 0.90)

    def __init__(self, task: HomeBuildingTask):
        self.task = task

    def get_available_num(self, frame) -> int | None:
        """统计单帧中的空位。

        Args:
            frame: 建筑详情画面。

        Returns:
            空位数，满队列返回 0，无画面返回 None。
        """
        if frame is None:
            return None
        return len(
            self.task.find_feature(
                FeatureList.home_production_idle,
                box=self.task.box_of_screen(*self.IDLE_SLOT_BOX),
                frame=frame,
                limit=self.CAPACITY,
            )
        )

    def wait_available_num(self) -> int:
        """等待建筑详情可见后读取空位数量。

        Returns:
            当前空位数，包括满队列时的 0。

        Raises:
            RuntimeError: 超时仍未取得有效画面。
        """
        for frame in self.task.loop(10, raise_if_time_out=False):
            if frame is not None and self.task.is_building_open(frame):
                count = self.get_available_num(frame)
                if count is not None:
                    return count
        raise RuntimeError(self.task.tr("磨坊操作未确认，请检查游戏画面和生产队列。"))

    def wait_update(
        self, previous: int, pre_action=None, post_action=None, time_out: float = 10, *, expected: int | None = None
    ) -> bool:
        """等待空位变化持续一秒，无效画面不触发补点。

        Args:
            previous: 操作前的空位数。
            pre_action: 每次取帧前执行的操作。
            post_action: 空位仍未变化时执行的重试操作。
            time_out: 超时秒数。
            expected: 排产后的目标空位数。省略时等待领取使空位增加。

        Returns:
            确认队列变化时返回 True，超时返回 False。
        """
        current = None

        def updated():
            nonlocal current
            frame = self.task.frame
            current = self.get_available_num(frame) if frame is not None and self.task.is_building_open(frame) else None
            if current is None:
                return False
            return current > previous if expected is None else current == expected

        def retry():
            if current == previous and post_action is not None:
                post_action()

        return bool(
            self.task.wait_until(
                updated,
                time_out=time_out,
                pre_action=pre_action,
                post_action=retry,
                settle_time=1,
            )
        )

    def wait_click_claim(self, time_out: float = 10, after_sleep: float = 1) -> bool:
        """在四个槽位中等待并点击领取篮子。

        Args:
            time_out: 超时秒数。
            after_sleep: 点击后等待的秒数。

        Returns:
            找到领取按钮并点击时返回 True。
        """
        return bool(
            self.task.wait_click_feature(
                FeatureList.home_hatch_collect,
                box=self.task.box_of_screen(*self.CLAIM_BOX),
                time_out=time_out,
                raise_if_not_found=False,
                after_sleep=after_sleep,
            )
        )


class PickerCloseTimeout(RuntimeError):
    """关闭超时，避免异常清理时再次尝试关闭。"""


class MaterialPicker:
    """操作建筑原料弹窗，由调用方决定选哪个品质。"""

    INGREDIENT: Final = (0.676, 0.334)
    CONFIRM: Final = (0.729, 0.694)
    CLOSE_BOX: Final = (0.80, 0.23, 0.85, 0.29)
    BUTTON_BOX: Final = (0.640, 0.665, 0.820, 0.725)

    def __init__(self, task: HomeBuildingTask):
        self.task = task
        self._selected: Box | None = None

    def is_open(self, frame) -> bool:
        """检查选料弹窗是否打开。

        Args:
            frame: 待检查的游戏画面。

        Returns:
            识别到选料弹窗时返回 True。
        """
        if frame is None:
            return False
        return (
            self.task.find_one(FeatureList.confirm_button_2, box=self.task.box_of_screen(*self.BUTTON_BOX), frame=frame)
            is not None
        )

    def ensure_open(self) -> bool:
        """等待使用按钮出现，未打开时重试点击原料。"""
        self._selected = None
        return bool(
            self.task.wait_until(
                lambda: self.is_open(self.task.frame),
                time_out=10,
                settle_time=0,
                post_action=lambda: self.task.click(*self.INGREDIENT, after_sleep=1),
            )
        )

    def ensure_select(self, material: Box) -> bool:
        """点击库存数字上方的品质卡，等待选中标记。

        Args:
            material: 目标原料的库存数字框。

        Returns:
            确认目标品质选中时返回 True。
        """
        self._selected = None
        x, y = material.center()
        for frame in self.task.loop(10, raise_if_time_out=False):
            if not self.is_open(frame):
                self.task.sleep(0.15)
                continue
            if self._slot_selected(frame, x, y):
                self._selected = material
                return True
            self.task.click(x, y - round(0.05 * self.task.height), after_sleep=0.5)
        return False

    def ensure_confirm(self) -> bool:
        """仅在目标品质仍选中时点击使用，确认返回建筑详情。"""
        if self._selected is None:
            return False
        clicked = False
        for frame in self.task.loop(10, raise_if_time_out=False):
            if self.is_open(frame):
                if not self._slot_selected(frame, *self._selected.center()):
                    return False
                self.task.click(*self.CONFIRM, after_sleep=0.5)
                clicked = True
            elif clicked and frame is not None and self.task.is_building_open(frame):
                self._selected = None
                return True
            else:
                self.task.sleep(0.15)
        return False

    def _slot_selected(self, frame, x, y) -> bool:
        """匹配库存数字上方的品质卡选中框。

        Args:
            frame: 选料弹窗画面。
            x: 库存数字中心的横坐标，单位为像素。
            y: 库存数字中心的纵坐标，单位为像素。

        Returns:
            目标品质卡显示选中框时返回 True。
        """
        x, y = x / self.task.width, y / self.task.height
        area = self.task.box_of_screen(x - 0.03, y - 0.13, x + 0.03, y - 0.09)
        return self.task.find_one(FeatureList.home_mill_material_selected, box=area, frame=frame) is not None

    def ensure_close(self, require_picker: bool = False) -> bool:
        """关闭选料弹窗，连续两帧未见按钮才确认关闭。

        Args:
            require_picker: 启动或异常清理时，先确认是选料弹窗，避免关闭其他界面。

        Raises:
            RuntimeError: 点击关闭后仍未确认弹窗消失。
        """
        self._selected = None
        area = self.task.box_of_screen(*self.CLOSE_BOX)
        absent = False
        for frame in self.task.loop(10, raise_if_time_out=False):
            if frame is None:
                absent = False
                continue
            picker_visible = self.is_open(frame)
            if picker_visible:
                require_picker = False
            if not require_picker and (
                close := self.task.find_one(FeatureList.home_claim_cross, box=area, frame=frame)
            ):
                self.task.click_box(close, after_sleep=0.5)
                absent = False
                continue
            if absent and not picker_visible:
                return True
            absent = not picker_visible
            self.task.sleep(0.15)
        raise PickerCloseTimeout(self.task.tr("磨坊操作未确认，请检查游戏画面和生产队列。"))
