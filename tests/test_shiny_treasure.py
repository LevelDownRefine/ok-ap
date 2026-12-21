import unittest
from unittest.mock import Mock, call

import cv2
from ok.feature.Box import Box
from ok.feature.FeatureSet import FeatureSet

from src.config import config
from src.data.feature_list import FeatureList as F
from src.tasks.onetime.home_daily_task import HomeDailyTask


class TestShinyTreasure(unittest.TestCase):
    def setUp(self):
        self.task = HomeDailyTask(Mock(), Mock(tr=lambda text: text))
        self.task.is_loading_screen = Mock(return_value=False)
        self.sleep = Mock()
        self.task.sleep = self.sleep

    def test_stop_shopping_after_three_failed_purchases(self):
        task = self.task
        task.ui_ensure = Mock(return_value=True)
        task._wait_page = Mock()
        task.loop = Mock(
            side_effect=[
                iter(["shop", "max", "reward", "shop", "max", "max", "max", "max"]),
                iter(["max", "shop", "home"]),
            ]
        )
        task._get_page = Mock(
            side_effect=lambda frame: {
                "shop": task.CHARACTER,
                "max": task.PURCHASE_MAX,
                "reward": None,
            }[frame]
        )
        task.handle_claim_popup = Mock(side_effect=lambda frame: frame == "reward")
        task._find_item = Mock(return_value="badge")
        task.find_one = Mock(side_effect=lambda feature, frame: frame == "home")
        task.log_info = Mock()
        task.click_box = Mock()
        task.click = Mock()
        task.send_key = Mock()
        task._buy_shiny_treasures()
        task._wait_page.assert_called_once_with(task.CHARACTER)
        self.assertEqual(task.click.call_args_list, [call(0.665, 0.628, after_sleep=1)] * 4)
        self.assertEqual(task.send_key.call_count, 2)

    def test_shop_targets(self):
        features = FeatureSet(
            debug=False, coco_json="ok_templates/coco_annotations.json", **config["template_matching"]
        )
        task = self.task
        task.executor.method.width = 1920
        task.executor.method.height = 1080
        task.box_of_screen = Mock(
            side_effect=lambda x, y, r, b: Box(
                round(x * 1920), round(y * 1080), round((r - x) * 1920), round((b - y) * 1080)
            )
        )
        task.find_feature = Mock(side_effect=lambda key, frame, **kw: features.find_feature(frame, key.value, **kw))
        task.find_one = lambda *args, **kw: next(iter(task.find_feature(*args, **kw)), None)
        sold = cv2.imread("ok_templates/shiny_19-17.png")
        cards = cv2.imread("ok_templates/shiny_cards.png")
        assert cards is not None and sold is not None
        self.assertEqual(task._get_page(sold), task.CHARACTER)
        self.assertIsNone(task._find_item(sold, [F.shiny_discount]))
        self.assertEqual(task._get_page(cards), task.CARDS)
        required = [F.shiny_discount, F.shiny_rainbow]
        badge = task._find_item(cards, required)
        self.assertLess(badge.center()[0], 350)
        # 移除幻彩卡的折扣标记，其他卡的折扣不能触发购买。
        cards[170:230, 270:328] = 0
        self.assertIsNone(task._find_item(cards, required))
        self.assertEqual(task._get_page(cv2.imread("ok_templates/shiny_48-26.png")), task.PURCHASE_MAX)

    def test_slider_positions(self):
        task = self.task
        task.executor.method.width = 2560
        task.box_of_screen = Mock()
        for x in (1125, 1230, 1338):
            slider = Mock()
            slider.center.return_value = (round(x * 2560 / 1920), 822)
            task.find_one = Mock(return_value=slider)
            self.assertEqual(task._get_page("dialog"), task.PURCHASE_MAX if x == 1338 else task.PURCHASE)
