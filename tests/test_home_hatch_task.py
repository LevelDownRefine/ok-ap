import unittest
from unittest.mock import MagicMock, call, patch

from src.tasks.onetime.home_hatch_task import HomeHatchTask


class HomeHatchTaskTest(unittest.TestCase):
    def test_claim_is_bounded_and_closes_result_before_next_claim(self):
        task = MagicMock()
        task.MAX_CLAIMS = 4
        task.wait_click_feature.side_effect = [True, True, False]
        HomeHatchTask._claim_station(task)
        self.assertEqual(task.wait_click_feature.call_count, 3)
        self.assertEqual(task.wait_feature.call_count, 2)
        self.assertEqual(task.click.call_count, 2)
        self.assertEqual(task.click.call_args_list, [call(task.box_of_screen.return_value, after_sleep=1)] * 2)
        task.send_key.assert_called_once_with("esc", after_sleep=1)
        task.logger.info.assert_any_call("孵化领取：本柱完成 2 次领取")
        names = [entry[0] for entry in task.mock_calls]
        self.assertLess(names.index("wait_feature"), names.index("click"))

    def test_scan_checks_each_column_and_claims_each_match(self):
        task = MagicMock()
        task.box_of_screen.side_effect = ["col1", "col2", "col3", "col4"]
        task.wait_feature.side_effect = ["station1", None, "station3", None]
        HomeHatchTask._process_row(task, 0.14, 0.43)
        self.assertEqual(task.box_of_screen.call_count, 4)
        self.assertEqual([c.kwargs["box"] for c in task.wait_feature.call_args_list],
                         ["col1", "col2", "col3", "col4"])
        self.assertTrue(all("frame" not in c.kwargs for c in task.wait_feature.call_args_list))
        self.assertEqual(task.click_box.call_args_list, [call("station1", after_sleep=1), call("station3", after_sleep=1)])
        self.assertEqual(task._claim_station.call_count, 2)

    def test_bottom_scans_remaining_rows_once(self):
        task = MagicMock()
        task.MAX_SCROLLS = 20
        task._scroll_to_next_row_at_end.return_value = True
        HomeHatchTask.run(task)
        self.assertEqual(task._process_row.call_args_list,
                         [call(0.14, 0.43), call(0.25, 0.49), call(0.54, 0.78)])
        task._scroll_to_next_row_at_end.assert_called_once_with()

    def test_scroll_checks_if_list_stopped(self):
        task = MagicMock()
        task.next_frame.side_effect = ["before", "after"]
        task.box_of_screen.return_value.crop_frame.side_effect = ["before crop", "after crop"]
        with patch("src.tasks.onetime.home_hatch_task.perceptual_hash", side_effect=[1, 2]), \
             patch("src.tasks.onetime.home_hatch_task.hamming_distance", return_value=2):
            self.assertTrue(HomeHatchTask._scroll_to_next_row_at_end(task))
        task.scroll_relative.assert_called_once_with(0.5, 0.5, -9, after_sleep=0.2)

    def test_claim_stops_after_four(self):
        task = MagicMock()
        task.MAX_CLAIMS = 4
        task.wait_click_feature.return_value = True
        HomeHatchTask._claim_station(task)
        self.assertEqual(task.wait_click_feature.call_count, 4)
        self.assertEqual(task.wait_feature.call_count, 4)


if __name__ == "__main__":
    unittest.main()
