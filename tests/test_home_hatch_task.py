import unittest
from unittest.mock import MagicMock, call

from src.tasks.onetime.home_building_task import HomeBuildingTask
from src.tasks.onetime.home_hatch_task import HomeHatchTask


class HomeHatchTaskTest(unittest.TestCase):
    def test_claim_is_bounded_and_closes_result_before_next_claim(self):
        task = MagicMock()
        task.MAX_CLAIMS = 4
        task.wait_click_feature.side_effect = [True, True, False]
        HomeHatchTask.process_building(task)
        self.assertEqual(task.wait_click_feature.call_count, 3)
        self.assertEqual(task.wait_feature.call_count, 4)
        result_waits = task.wait_feature.call_args_list[::2]
        task.wait_click_feature.side_effect = None
        result_waits[0].kwargs["post_action"]()
        task.wait_click_feature.assert_called_with(
            "home_hatch_collect", box=task.box_of_screen.return_value, time_out=1, raise_if_not_found=False
        )
        close_waits = task.wait_feature.call_args_list[1::2]
        self.assertTrue(all(entry.args[0] == "tutorial_close" for entry in close_waits))
        for entry in close_waits:
            entry.kwargs["pre_action"]()
        self.assertEqual(task.click.call_args_list, [call(0.5, 0.93, after_sleep=1)] * 2)

    def test_scan_collects_matches_across_frames_once_per_column(self):
        from ok.feature.Box import Box

        task = MagicMock()
        task.ROW_COUNT = HomeBuildingTask.ROW_COUNT
        task.COLUMN_COUNT = HomeBuildingTask.COLUMN_COUNT
        task.ROW_BOUNDARIES = HomeBuildingTask.ROW_BOUNDARIES
        task.COLUMN_BOUNDARIES = HomeBuildingTask.COLUMN_BOUNDARIES
        task.box_of_screen.return_value = Box(80, 14, 720, 29)
        first = Box(100, 20, 10, 10)
        repeated = Box(105, 20, 10, 10)
        third = Box(470, 20, 10, 10)
        task.loop.return_value = ["frame1", "frame2"]
        task.find_feature.side_effect = [[first], [repeated, third]]
        task._find_row_buildings.side_effect = lambda: HomeBuildingTask._find_row_buildings(task)
        self.assertEqual(HomeBuildingTask._process_row(task), 2)
        self.assertEqual([entry.kwargs["frame"] for entry in task.find_feature.call_args_list], ["frame1", "frame2"])
        for entry in task.wait_until.call_args_list:
            entry.kwargs["pre_action"]()
        self.assertEqual(task.click_box.call_args_list, [call(first, after_sleep=1), call(third, after_sleep=1)])
        self.assertEqual(task.process_building.call_count, 2)

    def test_two_rows_in_same_column_are_distinct(self):
        from ok.feature.Box import Box

        task = MagicMock()
        task.ROW_COUNT = HomeBuildingTask.ROW_COUNT
        task.COLUMN_COUNT = HomeBuildingTask.COLUMN_COUNT
        task.ROW_BOUNDARIES = HomeBuildingTask.ROW_BOUNDARIES
        task.COLUMN_BOUNDARIES = HomeBuildingTask.COLUMN_BOUNDARIES
        task.box_of_screen.return_value = Box(80, 140, 720, 580)
        task.loop.return_value = ["frame1", "frame2"]
        upper = Box(100, 200, 20, 20)
        lower = Box(100, 500, 20, 20)
        task.find_feature.side_effect = [[upper, lower], [upper, lower]]
        result = HomeBuildingTask._find_row_buildings(task)
        self.assertEqual(result, {(0, 0): upper, (1, 0): lower})

    def test_bottom_two_rows_allow_empty_last_cell(self):
        from ok.feature.Box import Box

        task = MagicMock()
        task.ROW_COUNT = HomeBuildingTask.ROW_COUNT
        task.COLUMN_COUNT = HomeBuildingTask.COLUMN_COUNT
        task.ROW_BOUNDARIES = HomeBuildingTask.ROW_BOUNDARIES
        task.COLUMN_BOUNDARIES = HomeBuildingTask.COLUMN_BOUNDARIES
        task.box_of_screen.return_value = Box(154, 270, 1382, 572)
        task.loop.return_value = ["frame"]
        upper = [Box(x, 410, 60, 60) for x in (270, 617, 964, 1311)]
        lower = [Box(x, 710, 60, 60) for x in (270, 617, 964)]
        task.find_feature.return_value = upper + lower
        result = HomeBuildingTask._find_row_buildings(task)
        self.assertEqual(set(result), {(0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 1), (1, 2)})

    def test_bottom_scans_remaining_rows_once(self):
        task = MagicMock()
        task.ROW_COUNT = HomeBuildingTask.ROW_COUNT
        task.COLUMN_COUNT = HomeBuildingTask.COLUMN_COUNT
        task.ROW_BOUNDARIES = HomeBuildingTask.ROW_BOUNDARIES
        task.MAX_SCROLLS = 20
        task.MAX_BUILDINGS = 3
        task._process_row.return_value = 0
        task._scroll_to_next_row_at_end.return_value = True
        HomeBuildingTask.run(task)
        self.assertEqual(task._process_row.call_args_list, [call(), call()])
        task._scroll_to_next_row_at_end.assert_called_once_with()

    def test_skips_penultimate_row_when_last_reaches_limit(self):
        task = MagicMock()
        task.ROW_COUNT = HomeBuildingTask.ROW_COUNT
        task.COLUMN_COUNT = HomeBuildingTask.COLUMN_COUNT
        task.ROW_BOUNDARIES = HomeBuildingTask.ROW_BOUNDARIES
        task.MAX_SCROLLS = 20
        task.MAX_BUILDINGS = 3
        task._process_row.side_effect = [1, 2]
        task._scroll_to_next_row_at_end.return_value = True
        HomeBuildingTask.run(task)
        self.assertEqual(task._process_row.call_args_list, [call(), call()])

    def test_stops_after_three_matches(self):
        task = MagicMock()
        task.ROW_COUNT = HomeBuildingTask.ROW_COUNT
        task.COLUMN_COUNT = HomeBuildingTask.COLUMN_COUNT
        task.ROW_BOUNDARIES = HomeBuildingTask.ROW_BOUNDARIES
        task.MAX_SCROLLS = 20
        task.MAX_BUILDINGS = 3
        task._process_row.side_effect = [1, 2]
        task._scroll_to_next_row_at_end.return_value = False
        HomeBuildingTask.run(task)
        self.assertEqual(task._process_row.call_count, 2)
        self.assertEqual(task._scroll_to_next_row_at_end.call_count, 2)

    def test_claim_stops_after_four(self):
        task = MagicMock()
        task.MAX_CLAIMS = 4
        task.wait_click_feature.return_value = True
        HomeHatchTask.process_building(task)
        self.assertEqual(task.wait_click_feature.call_count, 4)
        self.assertEqual(task.wait_feature.call_count, 8)


if __name__ == "__main__":
    unittest.main()
