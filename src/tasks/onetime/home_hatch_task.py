"""逐行检查家园孵化柱并领取已孵化的奇波。"""

import cv2
import numpy as np
from ok.feature.Box import Box

from src.core.base_game_task import BaseGameTask
from src.data.page import page_home, page_home_building, page_main
from src.icons import Icons


class HomeHatchTask(BaseGameTask):
    MAX_SCROLLS = 20
    MAX_CLAIMS = 4
    SCROLL_STEP = -9

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "领取孵化奇波"
        self.description = "逐行检查家园孵化柱并领取已完成的孵化"
        self.icon = Icons.Task

    def _claim_station(self):
        claim_area = self.box_of_screen(0.18, 0.49, 0.25, 0.90)
        for _ in range(self.MAX_CLAIMS):
            if not self.wait_click_feature(
                "home_hatch_collect",
                box=claim_area,
                time_out=2,
                raise_if_not_found=False,
                after_sleep=1,
            ):
                break
            self.wait_feature("home_hatch_result", time_out=45, raise_if_not_found=True)
            self.click(self.box_of_screen(0.76, 0.68, 0.80, 0.72))
            self.sleep(1)
        self.send_key("esc", after_sleep=1)
        self.ui_ensure(page_home_building)

    def _scan_band(self, top, bottom):
        area = self.box_of_screen(0.08, top, 0.80, bottom)
        frame = self.next_frame()
        stations = self.find_feature("home_hatch_station", box=area, frame=frame, threshold=0.8)
        for station in sorted(stations, key=lambda item: (item.y, item.x)):
            target = Box(max(0, station.x - 8), max(0, station.y - 8), station.width + 16, station.height + 16)
            if self.wait_click_feature(
                "home_hatch_station", box=target, time_out=2, raise_if_not_found=False, after_sleep=1
            ):
                self._claim_station()

    def run(self):
        self.ui_ensure(page_home)
        self.wait_click_feature("home_building_manage", time_out=10, raise_if_not_found=True, after_sleep=1)
        self.ui_ensure(page_home_building)
        self.scroll_relative(0.5, 0.55, 100)
        self.sleep(1)
        for _ in range(self.MAX_SCROLLS):
            self._scan_band(0.14, 0.43)
            before = self.next_frame()
            self.scroll_relative(0.5, 0.55, self.SCROLL_STEP)
            self.sleep(1)
            after = self.next_frame()
            h, w = before.shape[:2]
            previous = cv2.cvtColor(
                before[int(h * 0.16) : int(h * 0.80), int(w * 0.10) : int(w * 0.78)], cv2.COLOR_BGR2GRAY
            )
            current = cv2.cvtColor(
                after[int(h * 0.16) : int(h * 0.80), int(w * 0.10) : int(w * 0.78)], cv2.COLOR_BGR2GRAY
            )
            if float(np.mean(cv2.absdiff(previous, current))) < 3:
                self._scan_band(0.43, 0.84)
                break
        self.ui_ensure(page_main)
