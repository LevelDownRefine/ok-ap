import unittest
from unittest.mock import Mock

import cv2
from ok.feature.Box import Box
from ok.feature.FeatureSet import FeatureSet

from src.config import config
from src.tasks.onetime.shiny_treasure_task import ITEMS, F, ShinyTreasureTask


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
                iter(["shop"]),
                iter(["dialog"]),
                iter(["min", "max"]),
                iter(["dialog", "dialog", "shop"]),
                iter(["sold"]),
            ]
        )
        task._coin = Mock(side_effect=lambda frame, opened: opened == (frame in ("dialog", "min", "max")))
        task.find_one = Mock(side_effect=lambda feature, frame: feature == F.shiny_stone or frame == "max")
        task._sold_out = Mock(side_effect=lambda frame, feature: frame == "sold")
        task.click = Mock()
        task._buy(F.shiny_stone)
        self.assertEqual(task.click.call_count, 2)
        task.click.assert_called_with(0.665, 0.628, after_sleep=1)

    def test_shop_frames(self):
        features = FeatureSet(debug=False, coco_json=None, **config["template_matching"])
        shop = cv2.imread("ok_templates/shiny_19-23.png")
        dialog = cv2.imread("ok_templates/shiny_48-26.png")
        sold = cv2.imread("ok_templates/shiny_19-17.png")
        for item in ITEMS.values():
            self.assertTrue(features.find_feature(shop, item.value))
            self.assertFalse(features.find_feature(sold, item.value))
        self.assertTrue(features.find_feature(shop, F.shiny_selected.value, box=Box(95, 456, 80, 36)))
        self.assertFalse(features.find_feature(sold, F.shiny_selected.value, box=Box(95, 456, 80, 36)))
        self.assertTrue(features.find_feature(sold, F.shiny_sold.value))
        self.assertTrue(features.find_feature(dialog, F.shiny_maximum.value))
        self.assertFalse(features.find_feature(shop, F.shiny_maximum.value))
        for frame, opened in [(shop, False), (dialog, True)]:
            self.assertEqual(bool(features.find_feature(frame, F.shiny_coin.value, box=Box(1700, 10, 70, 70))), opened)
            self.assertEqual(
                bool(features.find_feature(frame, F.shiny_coin.value, box=Box(1620, 10, 70, 70))), not opened
            )
