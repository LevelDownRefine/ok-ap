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

    def test_retry_purchase_while_max_dialog_remains(self):
        task = self.task
        task.loop = Mock(
            return_value=iter([None, "unknown", "other", "shop", "min", "max", "max", "reward", "sold", "sold", "sold"])
        )
        task.box_of_screen = Mock()
        task.active_time = Mock(side_effect=[0, 0, 0, 1, 1, 3])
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
        task.sleep = Mock()
        task.find_one = Mock(
            side_effect=lambda feature, **kw: (
                feature
                in {
                    "shop": (F.shiny_rainbow,),
                    "sold": (F.shiny_rainbow, F.shiny_sold),
                }[kw["frame"]]
            )
        )
        task.click_box = Mock()
        task.click = Mock()
        task._buy_page(task.CARDS, F.shiny_rainbow)
        task.handle_claim_popup.assert_called_with("reward")
        task.sleep.assert_called_once_with(1)
        task.click_box.assert_called_once()
        self.assertEqual(
            task.click.call_args_list,
            [
                call(0.762, 0.57, after_sleep=1),
                call(0.665, 0.628, after_sleep=1),
                call(0.665, 0.628, after_sleep=1),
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
        task._buy_page(task.KIBO, F.shiny_discount)
        task.click_box.assert_called_once_with(badge, after_sleep=1)
        self.assertEqual(task._get_page.call_count, 4)

    def test_shop_frames(self):
        features = FeatureSet(
            debug=False, coco_json="ok_templates/coco_annotations.json", **config["template_matching"]
        )
        dialog = cv2.imread("ok_templates/shiny_48-26.png")
        sold = cv2.imread("ok_templates/shiny_19-17.png")
        assert dialog is not None and sold is not None
        self.assertTrue(features.find_feature(sold, F.shiny_selected.value, box=Box(95, 232, 80, 36)))
        self.assertFalse(features.find_feature(sold, F.shiny_selected.value, box=Box(95, 456, 80, 36)))
        self.assertTrue(features.find_feature(sold, F.shiny_sold.value))
        self.assertTrue(features.find_feature(dialog, F.shiny_maximum.value))
        self.assertFalse(features.find_feature(sold, F.shiny_maximum.value))
        for frame, opened in [(sold, False), (dialog, True)]:
            self.assertEqual(bool(features.find_feature(frame, F.shiny_coin.value, box=Box(1700, 10, 70, 70))), opened)
            self.assertEqual(
                bool(features.find_feature(frame, F.shiny_coin.value, box=Box(1620, 10, 70, 70))), not opened
            )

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
        for page, name, count in [(task.CHARACTER, "19-17", 0), (task.CARDS, "cards", 1)]:
            frame = cv2.imread(f"ok_templates/shiny_{name}.png")
            self.assertEqual(task._get_page(frame), page)
            feature = F.shiny_rainbow if page == task.CARDS else F.shiny_discount
            targets = task.find_feature(feature, frame=frame, box=task.box_of_screen(0.13, 0.09, 0.94, 0.80))
            self.assertEqual(len(targets), count, page)
            if page == task.CARDS:
                self.assertLess(targets[0].center()[0], 500)
        self.assertEqual(task._get_page(cv2.imread("ok_templates/shiny_48-26.png")), task.PURCHASE_MAX)

    def test_dialog_before_max(self):
        task = self.task
        task.box_of_screen = Mock()
        task.find_one = Mock(side_effect=lambda feature, **kw: feature == F.shiny_coin)
        self.assertEqual(task._get_page("dialog"), task.PURCHASE)

    def test_category_positions(self):
        task = self.task
        task.executor.method.height = 1440
        task.box_of_screen = Mock()
        for y, expected in zip((250, 362, 474, 586, 698, 300), (*task.CATEGORIES, None), strict=True):
            selected = Mock()
            selected.center.return_value = (180, round(y * 1440 / 1080))
            task.find_one = Mock(side_effect=[None, None, selected])
            self.assertEqual(task._get_page("frame"), expected)
