import unittest
from unittest.mock import Mock, call

import cv2
from ok.feature.Box import Box
from ok.feature.FeatureSet import FeatureSet

from src.config import config
from src.tasks.onetime.shiny_treasure_task import F, ShinyTreasureTask


class TestShinyTreasure(unittest.TestCase):
    def setUp(self):
        self.task = ShinyTreasureTask(Mock(), Mock(tr=lambda text: text))
        self.task.is_loading_screen = Mock(return_value=False)
        self.sleep = Mock()
        self.task.sleep = self.sleep

    def test_retry_purchase_while_max_dialog_remains(self):
        task = self.task
        task.loop = Mock(
            return_value=iter([None, "unknown", "other", "shop", "min", "max", "max", "reward", "sold", "sold", "sold"])
        )
        task.box_of_screen = Mock()
        task.active_time = Mock(side_effect=[0, 0, 1, 1, 3])
        pages = {
            "unknown": None,
            "reward": None,
            "other": task.GIFT,
            "shop": task.CARDS,
            "min": task.PURCHASE,
            "max": task.PURCHASE_MAX,
            "sold": task.CARDS,
        }
        task._get_page = Mock(side_effect=pages.__getitem__)
        task.handle_claim_popup = Mock(side_effect=lambda frame: frame == "reward")
        task._find_item = Mock(side_effect=lambda frame, features: frame == "shop")
        task.click_box = Mock()
        task.click = Mock()
        task._buy_page(task.CARDS, [F.shiny_discount, F.shiny_rainbow])
        task.handle_claim_popup.assert_any_call("reward")
        self.sleep.assert_called_with(0.2)
        task.click_box.assert_called_once()
        self.assertEqual(
            task.click.call_args_list,
            [
                call(0.762, 0.57),
                call(0.665, 0.628),
                call(0.665, 0.628),
            ],
        )

    def test_discount_resets_idle_timeout(self):
        task = self.task
        task.box_of_screen = Mock()
        task.loop = Mock(return_value=iter(range(5)))
        task.handle_claim_popup = Mock(return_value=False)
        task._get_page = Mock(side_effect=[task.KIBO, task.KIBO, None, None])
        badge = Box(273, 175, 50, 50)
        task.find_one = Mock(side_effect=[None, badge])
        task.active_time = Mock(side_effect=[0, 3, 5])
        task.click_box = Mock()
        task._buy_page(task.KIBO, [F.shiny_discount])
        task.click_box.assert_called_once_with(badge)
        self.assertEqual(task._get_page.call_count, 4)

    def test_missing_and_loading_frames_reset_idle(self):
        task = self.task
        task.loop = Mock(return_value=iter(["empty", None, "empty", "loading", "empty", "empty"]))
        task.is_loading_screen = Mock(side_effect=lambda frame: frame == "loading")
        task._get_page = Mock(return_value=None)
        task.handle_claim_popup = Mock(return_value=False)
        task.active_time = Mock(side_effect=[0, 3, 6, 8])
        task._buy_page(task.KIBO, [F.shiny_discount])
        self.assertEqual(task.handle_claim_popup.call_args_list, [call("empty")] * 4)
        self.assertEqual(self.sleep.call_args_list, [call(0.2)] * 3)

    def test_wait_page(self):
        task = self.task
        task.loop = Mock(return_value=iter(["home", "shop", "cards"]))
        task._get_page = Mock(side_effect=[None, task.CHARACTER, task.CARDS])
        task.find_one = Mock(return_value="entry")
        task.click_box = Mock()
        task.click = Mock()
        task._wait_page(task.CARDS)
        task.click_box.assert_called_once_with("entry", after_sleep=1)
        task.click.assert_called_once_with(0.07, task.CARDS / 1080, after_sleep=1)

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

    def test_category_positions(self):
        task = self.task
        task.executor.method.height = 1440
        task.box_of_screen = Mock()
        for y, expected in zip((250, 362, 474, 586, 698, 300), (*task.CATEGORIES, None), strict=True):
            selected = Mock()
            selected.center.return_value = (180, round(y * 1440 / 1080))
            task.find_one = Mock(side_effect=[None, selected])
            self.assertEqual(task._get_page("frame"), expected)
