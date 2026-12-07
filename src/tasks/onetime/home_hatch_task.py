"""逐行检查家园孵化柱并领取已孵化的奇波。"""

from src.core.base_game_task import BaseGameTask
from src.data.page import page_home, page_home_building, page_main
from src.icons import Icons
from src.image.stability import hamming_distance, perceptual_hash


class HomeHatchTask(BaseGameTask):
    MAX_SCROLLS = 20
    MAX_CLAIMS = 4

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "领取孵化奇波"
        self.description = "逐行检查家园孵化柱并领取已完成的孵化"
        self.icon = Icons.Task

    def _claim_station(self):
        """领取当前孵化柱中已完成的奇波，最多领取四次后返回建筑列表。"""
        claim_area = self.box_of_screen(0.18, 0.49, 0.25, 0.90)
        claimed = 0
        for _ in range(self.MAX_CLAIMS):
            if not self.wait_click_feature(
                "home_hatch_collect",
                box=claim_area,
                time_out=2,
                raise_if_not_found=False,
                after_sleep=1,
            ):
                break
            self.logger.info(f"孵化领取：已点击第 {claimed + 1} 次领取，等待结果")
            self.wait_feature("home_hatch_result", time_out=45, raise_if_not_found=True)
            self.click(self.box_of_screen(0.76, 0.68, 0.80, 0.72), after_sleep=1)
            claimed += 1
        self.logger.info(f"孵化领取：本柱完成 {claimed} 次领取")
        self.send_key("esc", after_sleep=1)
        self.ui_ensure(page_home_building)

    def _process_row(self, top, bottom):
        """查找并处理指定纵向区域中一行的孵化柱。

        Args:
            top: 扫描区域上边界占屏幕高度的比例。
            bottom: 扫描区域下边界占屏幕高度的比例。
        """
        for column in range(4):
            left = 0.08 + column * 0.18
            area = self.box_of_screen(left, top, left + 0.18, bottom)
            station = self.wait_feature(
                "home_hatch_station",
                box=area,
                threshold=0.8,
                time_out=2,
                raise_if_not_found=False,
            )
            if station:
                self.click_box(station, after_sleep=1)
                self.logger.info(f"孵化领取：扫描区 {top:.2f}–{bottom:.2f} 第 {column + 1} 列发现柱子")
                self._claim_station()

    def _scroll_to_next_row_at_end(self):
        """向下滚动一行，并判断列表是否已到末尾。

        Returns:
            bool: 滚动前后的列表画面近似不变时返回 True。
        """
        area = self.box_of_screen(0.0880, 0.1213, 0.7995, 0.8694)
        before = perceptual_hash(area.crop_frame(self.next_frame()))
        self.scroll_relative(0.5, 0.5, -9, after_sleep=0.2)
        after = perceptual_hash(area.crop_frame(self.next_frame()))
        return hamming_distance(before, after) <= 3

    def run(self):
        self.ui_ensure(page_home)
        self.wait_click_feature("home_building_manage", time_out=10, raise_if_not_found=True, after_sleep=1)
        self.ui_ensure(page_home_building)
        for scroll_index in range(self.MAX_SCROLLS):
            self.logger.info(f"孵化领取：检查第 {scroll_index + 1} 行")
            self._process_row(0.14, 0.43)
            if self._scroll_to_next_row_at_end():
                self.logger.info("孵化领取：列表已停止，检查最后两行")
                self._process_row(0.25, 0.49)
                self._process_row(0.54, 0.78)
                break
        else:
            self.logger.warning(f"孵化领取：达到 {self.MAX_SCROLLS} 次滚动上限")
        self.ui_ensure(page_main)
