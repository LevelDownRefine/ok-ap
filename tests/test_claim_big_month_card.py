import unittest
from unittest.mock import Mock, call

from src.data.feature_list import FeatureList as F
from src.tasks.onetime.claim_daily_task import ClaimDailyTask


class TestClaimBigMonthCard(unittest.TestCase):
    def test_weekly_limit_only_after_task_claim(self):
        task = object.__new__(ClaimDailyTask)
        task.ui_ensure = Mock(return_value=True)
        task.loop = Mock(side_effect=[["before", "claim", "delay", "limit", "limit", "done"], ["reward"]])
        task.is_loading_screen = task.handle_claim_popup = Mock(return_value=False)
        task.box_of_screen = Mock()
        task.click = Mock()
        task.sleep = Mock()
        task.active_time = Mock(return_value=0)

        def find_one(feature, *, frame, **kwargs):
            if feature in (F.big_month_card_task_check, F.big_month_card_reward_check):
                return True
            if feature in (F.big_month_card_button_claim_all, F.active_daily_exclamation_mark):
                return "claim" if frame == "claim" else None
            if feature == F.confirm_button_2 and frame in ("before", "limit", "reward"):
                return "confirm"
            return None

        task.find_one = Mock(side_effect=find_one)
        task.claim_big_month_card()
        self.assertEqual(task.click.call_args_list, [call("claim"), call("confirm"), call("confirm")])
