"""逐行检查家园孵化柱并领取已孵化的奇波。"""

from ok.feature.Box import Box

from src.core.base_game_task import BaseGameTask
from src.data.page import page_home, page_home_building, page_main
from src.icons import Icons
from src.image.stability import hamming_distance, perceptual_hash


class HomeHatchTask(BaseGameTask):
    MAX_SCROLLS = 20
    MAX_CLAIMS = 4
    SCROLL_STEP = -10

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "领取孵化奇波"
        self.description = "逐行检查家园孵化柱并领取已完成的孵化"
        self.icon = Icons.Task

    def _claim_station(self):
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
            self.logger.info("孵化领取：已点击第 %d 次领取，等待结果", claimed + 1)
            self.wait_feature("home_hatch_result", time_out=45, raise_if_not_found=True)
            self.click(self.box_of_screen(0.76, 0.68, 0.80, 0.72), after_sleep=1)
            claimed += 1
        self.logger.info("孵化领取：本柱完成 %d 次领取", claimed)
        self.send_key("esc", after_sleep=1)
        self.ui_ensure(page_home_building)

    def _scan_band(self, top, bottom):
        area = self.box_of_screen(0.08, top, 0.80, bottom)
        frame = self.next_frame()
        stations = self.find_feature("home_hatch_station", box=area, frame=frame, threshold=0.8)
        self.logger.info("孵化领取：扫描区 %.2f–%.2f 找到 %d 个柱子", top, bottom, len(stations))
        for station in sorted(stations, key=lambda item: (item.y, item.x)):
            target = Box(max(0, station.x - 8), max(0, station.y - 8), station.width + 16, station.height + 16)
            if self.wait_click_feature(
                "home_hatch_station", box=target, time_out=2, raise_if_not_found=False, after_sleep=1
            ):
                self.logger.info("孵化领取：进入柱子，位置 (%d, %d)", station.x, station.y)
                self._claim_station()
            else:
                self.logger.warning("孵化领取：柱子位置 (%d, %d) 未能点击", station.x, station.y)

    def run(self):
        self.ui_ensure(page_home)
        self.wait_click_feature("home_building_manage", time_out=10, raise_if_not_found=True, after_sleep=1)
        self.ui_ensure(page_home_building)
        self.scroll_relative(0.5, 0.55, 100, after_sleep=1)
        for scroll_index in range(self.MAX_SCROLLS):
            self.logger.info("孵化领取：检查第 %d 行", scroll_index + 1)
            self._scan_band(0.14, 0.43)
            area = self.box_of_screen(0.0880, 0.1213, 0.7995, 0.8694)
            before = perceptual_hash(area.crop_frame(self.next_frame()))
            self.scroll(*area.center(), self.SCROLL_STEP, after_sleep=0.2)
            after = self.next_frame()
            after_hash = perceptual_hash(area.crop_frame(after))
            distance = hamming_distance(before, after_hash)
            self.logger.info("孵化领取：第 %d 次滚动，画面差异 %d", scroll_index + 1, distance)
            if distance <= 3:
                self.logger.info("孵化领取：列表已停止，检查剩余区域")
                self._scan_band(0.43, 0.84)
                break
        else:
            self.logger.warning("孵化领取：达到 %d 次滚动上限", self.MAX_SCROLLS)
        self.ui_ensure(page_main)
