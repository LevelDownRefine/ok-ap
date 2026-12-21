import unittest
from unittest.mock import Mock

import cv2
from ok.feature.Box import Box
from ok.feature.FeatureSet import FeatureSet

from src.config import config
from src.tasks.onetime.shiny_treasure_task import F, ShinyTreasureTask


class TestShinyTreasure(unittest.TestCase):
    def setUp(self):
        self.task = ShinyTreasureTask(Mock(), Mock(tr=lambda text: text))

    def test_dialog_retries_only_on_source(self):
        task = self.task
        task.loop = Mock(return_value=iter([None, "unknown", "shop", "shop", "dialog"]))
        task._coin = Mock(side_effect=lambda frame, opened: frame == ("dialog" if opened else "shop"))
        click = Mock()
        task._wait_purchase_dialog(True, click)
        self.assertEqual(click.call_count, 2)
        task.loop.return_value = iter(["shop"])
        task._wait_purchase_dialog(False, click)
        self.assertEqual(click.call_count, 2)

    def test_submit_once_even_if_dialog_remains(self):
        task = self.task
        task.loop = Mock(
            side_effect=[
                iter(["shop", "dialog"]),
                iter(["min", "max"]),
                iter(["dialog", "dialog", "shop"]),
                iter(["sold"]),
            ]
        )
        task._coin = Mock(side_effect=lambda frame, opened: opened == (frame in ("dialog", "min", "max")))
        task.find_one = Mock(side_effect=lambda feature, frame: frame == "max")
        task._on_page = Mock(return_value=True)
        task._targets = Mock(side_effect=[[(0.2, 0.3)], []])
        task.click = Mock()
        task._buy(task.CHARACTER, 1)
        self.assertEqual(task.click.call_count, 3)
        task.click.assert_called_with(0.665, 0.628, after_sleep=1)

    def test_shop_frames(self):
        features = FeatureSet(
            debug=False, coco_json="ok_templates/coco_annotations.json", **config["template_matching"]
        )
        dialog = cv2.imread("ok_templates/shiny_48-26.png")
        sold = cv2.imread("ok_templates/shiny_19-17.png")
        assert dialog is not None and sold is not None
        self.assertTrue(features.find_feature(sold, F.shiny_selected.value, box=Box(95, 232, 80, 36)))
        self.assertTrue(features.find_feature(sold, F.shiny_logo.value))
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
        for page, name, count in [(task.CHARACTER, "character", 9), (task.CARDS, "cards", 1)]:
            frame = cv2.imread(f"ok_templates/shiny_{name}.png")
            self.assertTrue(task._on_page(frame, page), page)
            targets = task._targets(frame, page)
            self.assertEqual(len(targets), count, page)
            if page == task.CARDS:
                self.assertLess(targets[0][0], 0.27)
                self.assertFalse(task._on_page(frame, task.CHARACTER))

    def test_scroll_to_tail(self):
        task = self.task
        first = cv2.imread("ok_templates/shiny_character.png")
        second = cv2.imread("ok_templates/shiny_cards.png")
        task.loop = Mock(return_value=iter([None, first, first, second]))
        task._on_page = Mock(return_value=True)
        task.scroll = Mock()
        task._scroll_kibo()
        self.assertEqual(task.scroll.call_count, 2)
        task.scroll.assert_called_with(0.5, 0.5, -24, after_sleep=1)
