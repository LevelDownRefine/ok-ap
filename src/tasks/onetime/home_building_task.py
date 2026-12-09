"""家园建筑列表扫描与任务基类。"""

from ok.feature.Box import Box

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList
from src.data.page import page_home, page_home_building, page_main
from src.image.stability import hamming_distance, perceptual_hash


class HomeBuildingTask(BaseGameTask):
    """扫描并处理家园建筑。

    家园建筑扫描流程：
    ├─ 进入建筑管理
    └─ 逐两行检查目标建筑
       ├─ 多帧扫描两行，按行列去重
       ├─ 依次处理找到的建筑
       │  ├─ 点击建筑，等待子类确认进入
       │  ├─ 调用子类处理建筑
       │  └─ 返回建筑管理
       ├─ 累计达到目标建筑数量上限则结束
       ├─ 向下滚动两次，每次一行
       └─ 到达列表末尾后
          ├─ 先处理最后一行
          └─ 未达到数量上限时，再处理倒数第二行
    """

    ROW_BOUNDARIES = (0.20, 0.49, 0.78)
    COLUMN_BOUNDARIES = (0.08, 0.26, 0.44, 0.62, 0.80)
    MAX_SCROLLS = 10
    MAX_BUILDINGS: int
    building_feature: FeatureList

    def is_building_open(self) -> bool:
        """判断是否进入建筑详情页，由子类实现。

        Returns:
            bool: 已进入详情页时为 True。
        """
        raise NotImplementedError

    def process_building(self) -> None:
        """处理已打开的建筑，由子类实现。"""
        raise NotImplementedError

    def _find_row_buildings(self, top: float, bottom: float) -> dict[tuple[int, int], Box]:
        """多帧识别两行建筑，并按行列去重。

        Args:
            top: 扫描区域上边界占屏幕高度的比例。
            bottom: 扫描区域下边界占屏幕高度的比例。

        Returns:
            dict[tuple[int, int], Box]: 行列序号到匹配位置的映射。
        """
        area = self.box_of_screen(self.COLUMN_BOUNDARIES[0], top, self.COLUMN_BOUNDARIES[-1], bottom)
        stations: dict[tuple[int, int], Box] = {}
        # 建筑图标会变化，多帧扫描并按列去重，避免漏检或重复处理。
        for frame in self.loop(2, raise_if_time_out=False):
            for station in self.find_feature(self.building_feature, box=area, frame=frame, threshold=0.8):
                x, y = station.center()
                x_ratio = self.COLUMN_BOUNDARIES[0] + (x - area.x) / area.width * (self.COLUMN_BOUNDARIES[-1] - self.COLUMN_BOUNDARIES[0])
                y_ratio = top + (y - area.y) / area.height * (bottom - top)
                column = next((i for i, (left, right) in enumerate(zip(self.COLUMN_BOUNDARIES, self.COLUMN_BOUNDARIES[1:], strict=False))
                               if left <= x_ratio < right), None)
                row = next((i for i, (top_edge, bottom_edge) in enumerate(zip(self.ROW_BOUNDARIES, self.ROW_BOUNDARIES[1:], strict=False))
                            if top_edge <= y_ratio < bottom_edge), None)
                if column is not None and row is not None and (row, column) not in stations:
                    stations[row, column] = station
        return stations

    def _process_row(self, top: float, bottom: float) -> int:
        """查找并处理指定纵向区域中两行的建筑。

        Args:
            top: 扫描区域上边界占屏幕高度的比例。
            bottom: 扫描区域下边界占屏幕高度的比例。

        Returns:
            int: 区域内识别并处理的建筑数量。
        """
        stations = self._find_row_buildings(top, bottom)
        for (row, column), station in sorted(stations.items()):
            self.wait_until(
                self.is_building_open,
                time_out=10,
                raise_if_not_found=True,
                pre_action=lambda station=station: self.click_box(station, after_sleep=1),
            )
            self.logger.info(f"建筑扫描：扫描区 {top:.2f}–{bottom:.2f} 第 {row + 1} 行第 {column + 1} 列发现建筑")
            self.process_building()
            self.send_key("esc", after_sleep=1)
            self.ui_ensure(page_home_building)
        return len(stations)

    def _scroll_to_next_row_at_end(self) -> bool:
        """向下滚动一行，并判断列表是否已到末尾。

        Returns:
            bool: 滚动前后的列表画面近似不变时返回 True。
        """
        area = self.box_of_screen(0.0880, 0.1213, 0.7995, 0.8694)
        before = perceptual_hash(area.crop_frame(self.next_frame()))
        self.scroll_relative(0.5, 0.5, -9, after_sleep=0.2)
        after = perceptual_hash(area.crop_frame(self.next_frame()))
        return hamming_distance(before, after) <= 3

    def run(self) -> None:
        """遍历建筑列表，处理目标建筑并返回主界面。"""
        self.ui_ensure(page_home)
        self.wait_click_feature(FeatureList.home_building_manage, time_out=10, raise_if_not_found=True, after_sleep=1)
        self.ui_ensure(page_home_building)
        matched = 0
        for scroll_index in range(self.MAX_SCROLLS):
            self.logger.info(f"建筑扫描：检查第 {scroll_index + 1} 行")
            matched += self._process_row(self.ROW_BOUNDARIES[0], self.ROW_BOUNDARIES[-1])
            if matched >= self.MAX_BUILDINGS:
                break
            reached_end = self._scroll_to_next_row_at_end()
            if not reached_end:
                reached_end = self._scroll_to_next_row_at_end()
            if reached_end:
                self.logger.info("建筑扫描：列表已停止，检查最后两行")
                self._process_row(self.ROW_BOUNDARIES[0], self.ROW_BOUNDARIES[-1])
                break
        else:
            self.logger.warning(f"建筑扫描：达到 {self.MAX_SCROLLS} 次滚动上限")
        self.ui_ensure(page_main)
