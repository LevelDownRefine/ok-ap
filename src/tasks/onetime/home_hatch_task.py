"""逐行检查家园孵化柱并领取已孵化的奇波。"""

from collections.abc import Callable

from src.data.feature_list import FeatureList
from src.icons import Icons
from src.tasks.onetime.home_building_task import HomeBuildingTask


class HomeHatchTask(HomeBuildingTask):
    MAX_CLAIMS = 4
    MAX_BUILDINGS = 3
    building_feature = FeatureList.home_hatch_station

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.visible = False
        self.name = "自动孵化"
        self.description = "目前仅支持收取"
        self.icon = Icons.Task

    def confirm_building_entry(self, pre_action: Callable[[], None]) -> None:
        """尝试进入孵化柱并等待详情页。

        Args:
            pre_action: 每次检查前尝试进入建筑的操作。
        """
        self.wait_feature(
            FeatureList.tutorial_close,
            box=self.box_of_screen(0.63, 0.79, 0.69, 0.89),
            time_out=10,
            raise_if_not_found=True,
            pre_action=pre_action,
        )

    def process_building(self) -> None:
        """领取当前孵化柱中已完成的奇波，最多领取四次。"""
        claim_area = self.box_of_screen(0.18, 0.49, 0.25, 0.90)
        claimed = 0
        for _ in range(self.MAX_CLAIMS):
            if not self.wait_click_feature(
                FeatureList.home_hatch_collect,
                box=claim_area,
                time_out=2,
                raise_if_not_found=False,
                after_sleep=1,
            ):
                break
            self.logger.info(f"孵化领取：已点击第 {claimed + 1} 次领取，等待结果")
            # 领取点击可能未生效；结果页未出现时重新识别并点击，保证流程稳定。
            self.wait_feature(
                FeatureList.home_hatch_result,
                time_out=10,
                raise_if_not_found=True,
                post_action=lambda: self.wait_click_feature(
                    FeatureList.home_hatch_collect, box=claim_area, time_out=1,
                    raise_if_not_found=False,
                ),
            )
            self.wait_feature(
                FeatureList.tutorial_close,
                box=self.box_of_screen(0.63, 0.79, 0.69, 0.89),
                time_out=10,
                raise_if_not_found=True,
                post_action=self._close_hatch_result,
            )
            claimed += 1
        self.logger.info(f"孵化领取：本柱完成 {claimed} 次领取")

    def _close_hatch_result(self) -> None:
        # 左侧可能被活动入口遮挡。只在结果页点击底部关闭提示，避开放生等操作。
        if self.find_one(FeatureList.home_hatch_result):
            self.click(0.5, 0.93, after_sleep=1)
        else:
            self.sleep(0.1)

