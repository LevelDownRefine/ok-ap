import unittest
from unittest.mock import MagicMock, call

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
        task.send_key.assert_called_once_with("esc", after_sleep=1)
        names = [entry[0] for entry in task.mock_calls]
        self.assertLess(names.index("wait_feature"), names.index("click"))

    def test_bottom_scans_remaining_rows_once(self):
        import numpy as np

        task = MagicMock()
        task.MAX_SCROLLS = 20
        task.SCROLL_STEP = -9
        from ok.feature.Box import Box

        task.box_of_screen.return_value = Box(10, 16, 68, 64)
        task.next_frame.return_value = np.zeros((100, 100, 3), dtype=np.uint8)
        task.scroll_position_unchanged.side_effect = [(123, False), (125, True)]
        HomeHatchTask.run(task)
        self.assertEqual(task._scan_band.call_args_list, [call(0.14, 0.43), call(0.43, 0.84)])
        task.scroll_relative.assert_called_once_with(0.5, 0.55, 100)
        task.scroll_frame.assert_called_once_with(task.box_of_screen.return_value, -9, delay=1)
        self.assertEqual(task.scroll_position_unchanged.call_args_list[1].kwargs, {"threshold": 3})

    def test_scroll_helper_uses_area_center_and_detects_stop(self):
        import numpy as np
        from ok.feature.Box import Box

        from src.core.base_game_task import BaseGameTask

        task = MagicMock()
        box = Box(10, 20, 60, 40)
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        task.next_frame.return_value = frame
        self.assertIs(BaseGameTask.scroll_frame(task, box, -9, delay=1), frame)
        task.scroll.assert_called_once_with(40, 40, -9)
        task.sleep.assert_called_once_with(1)
        initial, stopped = BaseGameTask.scroll_position_unchanged(box, frame, None)
        self.assertFalse(stopped)
        _, stopped = BaseGameTask.scroll_position_unchanged(box, frame, initial)
        self.assertTrue(stopped)

    def test_claim_stops_after_four(self):
        task = MagicMock()
        task.MAX_CLAIMS = 4
        task.wait_click_feature.return_value = True
        HomeHatchTask._claim_station(task)
        self.assertEqual(task.wait_click_feature.call_count, 4)
        self.assertEqual(task.wait_feature.call_count, 4)


if __name__ == "__main__":
    unittest.main()
