import logging
import unittest
from pathlib import Path
from unittest.mock import Mock, call

import cv2
import numpy as np
from ok import Box, TaskDisabledException
from ok.feature.FeatureSet import FeatureSet
from onnxocr.onnx_paddleocr import ONNXPaddleOcr

from src.config import config
from src.data.feature_list import FeatureList
from src.data.lang import get_lang_accessor
from src.data.page import (
    page_home,
    page_home_building,
    page_home_building_crafting_table,
    page_home_building_pot,
    page_main,
)
from src.tasks.onetime import home_mill_task as mill
from src.tasks.onetime.home_building_task import HomeBuildingTask
from src.tasks.onetime.home_mill_task import HomeMillTask

ROOT = Path(__file__).resolve().parents[1]
ALL_IDLE = 4


def fixture(filename, x, y):
    frame = np.zeros((1080, 1920, 3), np.uint8)
    section = cv2.imread(str(ROOT / "tests/fixtures" / filename))
    assert section is not None
    h, w = section.shape[:2]
    frame[y : y + h, x : x + w] = section
    return frame


def task_for_test():
    executor = Mock(config=config, locale="en_US", pause_start=None, text_fix={}, ocr_po_translation=None)
    executor.method.width, executor.method.height = 1920, 1080
    executor.device_manager.supported_ratio = 16 / 9
    executor.blocked_by_pause.return_value = False
    task = HomeMillTask(executor, Mock())
    task.lang = get_lang_accessor("en_US")
    task.config = dict(task.default_config)
    task.tr = lambda message: message
    task.click = Mock()
    task.send_key = Mock()
    task.sleep = Mock()
    task.info_set = Mock()
    return task


class MillScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ocr = ONNXPaddleOcr(
            logger=logging.getLogger(__name__), use_angle_cls=False, use_npu=False, use_openvino=True
        )
        # ty: ignore[invalid-argument-type]  ok-script 3.0.23 允许拆分模板不传 COCO。
        cls.templates = FeatureSet(debug=False, coco_json=None, **config["template_matching"])

    def setUp(self):
        self.task = task_for_test()
        self.task.executor.ocr_lib.return_value = self.ocr
        self.task.executor.feature_set = self.templates

    def test_shared_two_row_scan_finds_mill_without_scrolling_and_returns_to_main(self):
        task = self.task
        self.assertIsInstance(task, HomeBuildingTask)
        task.config["先执行家园每日收菜"] = False
        grid = cv2.imread(str(ROOT / "ok_templates/home_buildings_idle.png"))
        assert grid is not None
        task.next_frame = Mock(return_value=grid)
        task.executor.frame = grid
        task.loop = Mock(return_value=[None, grid])
        task.scroll_relative = Mock()
        task.ui_ensure = Mock()
        task.wait_click_feature = Mock()
        task.click_box = Mock()
        task.wait_until = Mock(side_effect=lambda condition, **kw: kw["pre_action"]())
        task._collect = Mock(return_value=ALL_IDLE)
        task._produce = Mock(return_value=0)
        task.run()
        task.scroll_relative.assert_not_called()
        self.assertEqual(task.wait_click_feature.call_args.args[0], FeatureList.home_building_manage)
        tile = task.click_box.call_args.args[0]
        self.assertEqual(tile.name, FeatureList.home_building_mill)
        self.assertEqual(tile.center(), (292, 525))
        task._produce.assert_called_once()
        task.send_key.assert_called_once_with("esc", after_sleep=1)
        self.assertEqual(
            task.ui_ensure.call_args_list,
            [
                call(page_home),
                call(page_home_building),
                call(page_home_building),
                call(page_main),
            ],
        )

    def test_scrolled_grid_icon_cannot_be_mistaken_for_open_mill(self):
        grid = cv2.imread(str(ROOT / "ok_templates/home_buildings_idle.png"))
        assert grid is not None
        # 模拟第一列图标滚进详情判定区，右侧建筑管理标识仍在。
        grid[:, :1500] = np.roll(grid[:, :1500], -105, axis=0)
        self.assertTrue(self.task._ui_page_appear_in_frame(page_home_building, grid))
        self.assertFalse(self.task._in_mill(grid))
        grid[:, 1500:] = 0
        self.task.executor.frame = grid
        self.assertTrue(self.task._in_mill(grid))
        self.assertFalse(self.task._in_mill(None))

    def test_open_waits_for_book_animation_before_allowing_another_click(self):
        frame = fixture("home_mill/ja_mill.jpg", 176, 144)
        task = self.task
        task.executor.frame = cv2.imread(str(ROOT / "ok_templates/home_buildings_idle.png"))
        frames = iter([np.zeros_like(frame), frame])

        def next_frame():
            task.executor.frame = next(frames)
            return task.executor.frame

        task.next_frame = next_frame
        task.executor.exit_event.is_set.return_value = False
        task.executor.wait_until_settle_time = 0
        task.click_box = Mock()
        task.process_building = Mock()
        task.ui_ensure = Mock()
        station = Box(270, 410, 60, 60)
        task._visit_building(station)
        task.click_box.assert_called_once_with(station, after_sleep=1)
        task.process_building.assert_called_once_with()

    def test_other_building_pages_still_match_and_are_not_the_mill(self):
        for name, page in (
            ("20260920_201332", page_home_building_pot),
            ("20261127_222930", page_home_building_crafting_table),
        ):
            frame = cv2.imread(str(ROOT / f"ok_templates/screenshot_{name}.png"))
            self.assertTrue(self.task._ui_page_appear_in_frame(page, frame))
            self.assertFalse(self.task._in_mill(frame))

    def test_queue_edge_distinguishes_building_details_from_overlays(self):
        task = self.task
        for name, visible in (
            ("home_hatch_claim", True),
            ("home_buildings_idle", False),
            ("home_hatch_result", False),
            ("screenshot_20261127_222930", True),
        ):
            with self.subTest(name=name):
                frame = cv2.imread(str(ROOT / f"ok_templates/{name}.png"))
                assert frame is not None
                task.executor.method.height, task.executor.method.width = frame.shape[:2]
                task.executor.frame = frame
                task.wait_until = Mock(side_effect=lambda condition, **kw: self.assertEqual(bool(condition()), visible))
                task.wait_building_open()

    def test_mill_cleanup_does_not_leave_mail(self):
        task = self.task
        mail = cv2.imread(str(ROOT / "ok_templates/screenshot_20260925_123443.png"))
        assert mail is not None
        task.executor.frame = mail
        task.next_frame = Mock(return_value=mail)
        task.loop = Mock(return_value=[mail, mail])
        task._leave_interrupted_mill()
        task.send_key.assert_not_called()

    def test_ocr_isolates_title_from_category_and_stock(self):
        source = fixture("home_orders/ja_furnace.jpg", 60, 149)
        for size in ((1280, 720), (1920, 1080), (2560, 1440)):
            with self.subTest(size=size):
                frame = cv2.resize(source, size)
                self.assertEqual(
                    [word.name for word in self.task.ocr(*mill._DETAIL_TITLE, frame=frame)], ["風銅インゴット"]
                )
                self.assertEqual(self.task._quantity(frame), 1)

    def test_japanese_mill_cards_detail_and_mixed_queue(self):
        frame = fixture("home_mill/ja_mill.jpg", 176, 144)
        task = self.task
        self.assertTrue(task._in_mill(frame))
        cards = task.ocr(*mill._RECIPE_GRID, frame=frame)
        for _, key in mill.PRODUCTS:
            with self.subTest(key=key):
                matches = [word for word in cards if task._matches(key, word.name)]
                self.assertEqual(len(matches), 1)
                self.assertFalse(task._card_dimmed(frame, matches[0]))
        self.assertTrue(task._detail_matches(frame, "product_tomato_sauce"))
        self.assertEqual(task._count_idle_slots(frame), 1)
        self.assertEqual(task._quantity(frame), 1)

    def _show_picker_after_retry(self, frame):
        task = self.task
        mill_frame = fixture("home_mill/ja_mill.jpg", 176, 144)
        frames = iter([mill_frame, mill_frame, frame])

        def next_frame():
            task.executor.frame = next(frames)
            return task.executor.frame

        task.next_frame = next_frame
        task.executor.exit_event.is_set.return_value = False
        task.executor.wait_until_settle_time = 0

    def test_mill_picker_reads_plain_stock_and_skips_insufficient_quality(self):
        frame = fixture("home_mill/ja_picker.jpg", 300, 246)
        task = self.task
        self.assertTrue(task._in_picker(frame))
        closed = fixture("home_mill/ja_mill.jpg", 176, 144)
        self._show_picker_after_retry(frame)
        task.loop = Mock(side_effect=[[frame], [frame], [closed]])
        self.assertTrue(task._pick_material("product_wheat_flour", 3))
        self.assertEqual(task.click.call_args_list[:2], [call(*mill._INGREDIENT, after_sleep=1)] * 2)
        self.assertAlmostEqual(task.click.call_args_list[2].args[0], 658, delta=4)
        self.assertEqual(task.click.call_args_list[-1], call(*mill._PICKER_CONFIRM))
        task.click.reset_mock()
        task.config["优先高品质食材"] = True
        task.loop.side_effect = [[frame], [frame]]
        task.next_frame = Mock(return_value=frame)
        # 最右侧仅有 16 个。需要 20 个时应选择倒数第二格，未高亮则不能确认。
        self.assertFalse(task._pick_material("product_wheat_flour", 20))
        self.assertAlmostEqual(task.click.call_args_list[0].args[0], 1100, delta=4)
        self.assertNotIn(call(*mill._PICKER_CONFIRM), task.click.call_args_list)

    def test_mill_picker_does_not_confirm_an_unselected_quality(self):
        frame = fixture("home_mill/ja_picker.jpg", 300, 246)
        task = self.task
        task.config["优先高品质食材"] = True
        task.loop = Mock(return_value=[frame])
        self._show_picker_after_retry(frame)
        # 最高品质库存为 16，足够两份，但截图仍选中最左侧的普通品质。
        self.assertFalse(task._pick_material("product_wheat_flour", task.UNIT_COST))
        self.assertAlmostEqual(task.click.call_args_list[2].args[0], 1248, delta=4)
        self.assertNotIn(call(*mill._PICKER_CONFIRM), task.click.call_args_list)


class MillProductionTests(unittest.TestCase):
    def setUp(self):
        self.task = task_for_test()
        self.frame = np.full((1080, 1920, 3), 230, np.uint8)
        self.task.next_frame = Mock(return_value=self.frame)
        self.task.loop = Mock(return_value=[self.frame])
        self.task._in_mill = Mock(return_value=True)
        self.task._in_picker = Mock(return_value=False)
        self.task.ocr = Mock(return_value=[])
        self.task._product_offset = 0
        self.task.total_started = 0

    def test_normalize_ocr_text(self):
        self.assertEqual(mill.normalize(" Ｇｏｌｄ Wheat Ｆｌｏｕｒ "), "goldwheatflour")
        self.assertEqual(mill.normalize(None), "")

    def test_recipe_and_quality_title_match_across_locales(self):
        task = self.task
        task.ocr.return_value = [
            Box(504, 249, 87, 20, name="金麥面粉"),
            Box(900, 250, 20, 20, name="盐"),
        ]
        self.assertEqual(task._find_recipe("product_wheat_flour").name, "金麥面粉")
        self.assertEqual(task._find_recipe("product_salt").name, "盐")
        task.ocr.return_value = [Box(1270, 214, 55, 23, name="优质"), Box(1325, 215, 55, 22, name="紅茄醬")]
        self.assertTrue(task._detail_matches(self.frame, "product_tomato_sauce"))
        self.assertFalse(task._matches("product_salt", "石盐"))
        self.assertFalse(task._matches("product_salt", "Salsa de tomate", suffix=True))
        self.assertTrue(task._matches("product_wheat_flour", "Ｇｏｌｄ Wheat Flour"))

    def test_gray_card_skips_but_missing_card_retries_then_skips(self):
        task = self.task
        self.frame[:] = 195
        task.ocr.return_value = [Box(510, 250, 22, 22, name="盐")]
        self.assertIsNone(task._find_recipe("product_salt"))
        task.ocr.return_value = []
        task.loop.return_value = [None, self.frame, self.frame]
        task._in_mill.side_effect = lambda f: f is not None
        self.assertIsNone(task._find_recipe("product_salt"))
        self.assertEqual(task.ocr.call_count, 3)
        task.click.assert_not_called()

    def test_recipe_retries_split_text_using_default_ocr_and_original_coordinates(self):
        task = self.task
        card = Box(504, 249, 87, 20, name="金麦面粉")
        task.ocr.side_effect = [[Box(504, 249, 44, 20, name="金麦"), Box(551, 250, 40, 20, name="面粉")], [card]]
        task.loop.return_value = [self.frame, self.frame]
        self.assertIs(task._find_recipe("product_wheat_flour"), card)
        self.assertEqual(task.ocr.call_args_list, [call(*mill._RECIPE_GRID, frame=self.frame)] * 2)

    def test_counts_idle_templates_in_queue_column(self):
        task = self.task
        task.find_feature = Mock(return_value=[Box(230, 560, 54, 55), Box(234, 869, 54, 55)])
        self.assertEqual(task._count_idle_slots(self.frame), 2)
        task.find_feature.assert_called_once_with(
            FeatureList.home_production_idle, box=task.box_of_screen(*task.IDLE_SLOT_BOX), frame=self.frame, limit=4
        )
        task.ocr.assert_not_called()
        self.assertIsNone(task._count_idle_slots(None))

    def test_collect_waits_for_idle_count_to_increase_only_after_click(self):
        task = self.task
        task._wait_idle_count = Mock(side_effect=[1, 3])
        task._wait_click_claim = Mock(return_value=True)
        self.assertEqual(task._collect(), 3)
        task._wait_click_claim.assert_called_once()
        first, second = task._wait_idle_count.call_args_list
        self.assertEqual(first, call())
        self.assertEqual(second.kwargs, {"settle_time": 1, "raise_on_timeout": False})
        accept_idle = second.args[0]
        self.assertFalse(accept_idle(0))
        self.assertFalse(accept_idle(1))
        self.assertTrue(accept_idle(2))

        task._wait_idle_count.reset_mock(side_effect=True)
        task._wait_idle_count.return_value = 0
        task._wait_click_claim.return_value = False
        self.assertEqual(task._collect(), 0)
        task._wait_idle_count.assert_called_once_with()

    def test_collect_retries_once_when_idle_count_does_not_increase(self):
        task = self.task
        task._wait_idle_count = Mock(side_effect=[1, None, 3])
        task._wait_click_claim = Mock(return_value=True)
        self.assertEqual(task._collect(), 3)
        self.assertEqual(task._wait_click_claim.call_count, 2)
        self.assertEqual(task._wait_idle_count.call_args.kwargs, {"settle_time": 1, "raise_on_timeout": False})

    def test_material_stock_threshold(self):
        for text in ("6", "１２，３４５", "1.5萬", "3万", "0.006K", "2M"):
            with self.subTest(text=text):
                self.assertIs(mill._has_enough_stock(text, 6), True)
        for text in ("0", "5", "0.0059K", "", "2/5", "1,2", "3/", "1.5", "万"):
            with self.subTest(text=text):
                self.assertIs(mill._has_enough_stock(text, 6), False)

    def test_picker_requires_stock_for_two_batches(self):
        task = self.task
        task.wait_feature = Mock()
        task._in_picker = Mock(side_effect=[True, True, True, False])
        task._slot_selected = Mock(return_value=True)
        task.ocr.return_value = [Box(640, 480, 40, 20, name="5")]
        self.assertFalse(task._pick_material("product_pie_flour", task.UNIT_COST))
        task.ocr.return_value = [Box(640, 480, 40, 20, name="6")]
        self.assertTrue(task._pick_material("product_pie_flour", task.UNIT_COST))
        task._slot_selected.assert_called_once()

    def test_pie_flour_selects_material_without_reading_ingredient_fraction(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task.wait_building_open = Mock()
        task._pick_material = Mock(return_value=False)
        self.assertFalse(task._produce_one("product_pie_flour", 4))
        task._pick_material.assert_called_once_with("product_pie_flour", 3)
        task.click.assert_not_called()
        task.ocr.assert_not_called()

    def test_wait_idle_count_accepts_a_full_queue(self):
        task = self.task
        task.executor.frame = self.frame
        task._count_idle_slots = Mock(return_value=0)
        task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
        self.assertEqual(task._wait_idle_count(), 0)

    def test_unconfirmed_start_is_not_repeated_or_counted(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task._pick_material = Mock(return_value=True)
        task._detail_matches = Mock(return_value=True)
        task._quantity = Mock(return_value=20)
        task._count_idle_slots = Mock(return_value=ALL_IDLE)
        task.wait_until = Mock(return_value=None)
        with self.assertRaises(RuntimeError):
            task._produce(["product_salt"], 4)
        self.assertEqual(task.click.call_args_list.count(call(*mill._START_BUTTON)), 1)
        self.assertEqual(task.total_started, 0)

    def test_max_start_requires_stable_drop_in_idle_count(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task._pick_material = Mock(return_value=True)
        task._detail_matches = Mock(return_value=True)
        task._count_idle_slots = Mock(side_effect=[ALL_IDLE, 3])
        task.ocr.return_value = [Box(1450, 820, 20, 22, name="2")]
        task._count_idle_slots.side_effect = [ALL_IDLE, 3]
        task.executor.frame = self.frame
        task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
        self.assertTrue(task._produce_one("product_salt", 4))
        task._pick_material.assert_not_called()
        self.assertIn(call(*mill._QUANTITY_MAX, after_sleep=0.3), task.click.call_args_list)
        self.assertEqual(task.click.call_args_list[-1], call(*mill._START_BUTTON))
        self.assertEqual(task.wait_until.call_args.kwargs, {"time_out": 5, "settle_time": 1})

    def test_max_preview_requires_two_units(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task._pick_material = Mock(return_value=True)
        task._detail_matches = Mock(return_value=True)
        task._count_idle_slots = Mock(return_value=4)
        task.wait_until = Mock(return_value=(3,))
        for quantity, expected in ((100, True), (5, True), (2, True), (1, False), (0, False), (None, False)):
            with self.subTest(quantity=quantity):
                task._quantity = Mock(return_value=quantity)
                task.click.reset_mock()
                self.assertEqual(task._produce_one("product_pie_flour", 4), expected)
                self.assertEqual(call(*mill._START_BUTTON) in task.click.call_args_list, expected)
                task._quantity.assert_called_once_with(self.frame)

    def test_salt_skips_picker_and_tries_next_recipe_if_max_is_one(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task.wait_building_open = Mock()
        task._pick_material = Mock(return_value=False)
        task._detail_matches = Mock(return_value=True)
        task._count_idle_slots = Mock(return_value=4)
        task._quantity = Mock(return_value=1)
        self.assertEqual(task._produce(["product_salt", "product_corn_flour"], 4), 0)
        task._pick_material.assert_called_once_with("product_corn_flour", task.UNIT_COST)
        task.click.assert_called_once_with(*mill._QUANTITY_MAX, after_sleep=0.3)

    def test_unrecognized_material_popup_does_not_confirm_the_default_quality(self):
        task = self.task
        task.executor.exit_event.is_set.return_value = False
        task.active_time = Mock(side_effect=[0, 4, 8, 11])
        task.find_one = Mock(return_value=None)
        self.assertFalse(task._pick_material("product_corn_flour", 3))
        task.send_key.assert_not_called()
        self.assertEqual(task.click.call_args_list, [call(*mill._INGREDIENT, after_sleep=1)] * 3)

    def test_rotation_advances_only_after_confirmed_starts_and_can_refill(self):
        task = self.task
        task._produce_one = Mock(return_value=True)
        keys = ["a", "b", "c"]
        self.assertEqual(task._produce(keys, 2), 2)
        self.assertEqual(task._produce(keys, 0), 0)
        self.assertEqual(task._produce(keys, 4), 4)
        self.assertEqual([c.args[0] for c in task._produce_one.call_args_list], list("abcabc"))
        self.assertEqual(task.total_started, 6)

    def test_failed_selection_and_picker_do_not_block_next_recipe(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(side_effect=[False, True, True])
        task.wait_feature = Mock(return_value=True)
        task._in_picker = Mock(side_effect=[True, True, False])
        task.wait_building_open = Mock()
        task._detail_matches = Mock(return_value=True)
        task._count_idle_slots = Mock(return_value=1)
        task._quantity = Mock(return_value=20)
        task._wait_idle_count = Mock(return_value=0)
        self.assertEqual(task._produce(["product_pie_flour", "product_corn_flour", "product_salt"], 1), 1)
        task.wait_building_open.assert_called_once()
        self.assertEqual(
            task.click.call_args_list,
            [call(*mill._PICKER_CLOSE), call(*mill._QUANTITY_MAX, after_sleep=0.3), call(*mill._START_BUTTON)],
        )

    def test_loop_stops_after_failed_pass_with_partial_queue(self):
        task = self.task
        task.config["循环执行"] = True
        task._collect = Mock(side_effect=[2, 2])
        task._produce_one = Mock(return_value=False)
        task._wait_next_round = Mock()
        task.process_building()
        self.assertEqual(
            task._produce_one.call_args_list,
            [call(key, 2) for label, key in mill.PRODUCTS if task.config.get(label, True)],
        )
        task._wait_next_round.assert_not_called()

    def test_full_queue_waits_before_trying_recipes(self):
        task = self.task
        task.config["循环执行"] = True
        task._collect = Mock(side_effect=[0, 0, 2, 1])
        task._produce_one = Mock(side_effect=[True] + [False] * (2 * len(mill.PRODUCTS)))
        task._wait_next_round = Mock()
        task.process_building()
        task._wait_next_round.assert_called_once_with(0)
        self.assertEqual(task.total_started, 1)

    def test_loop_stays_inside_mill_and_does_not_wait_on_newly_emptied_queue(self):
        task = self.task
        task.config.update({"先执行家园每日收菜": False, "循环执行": True})
        task.ui_ensure = Mock(return_value=True)
        task._collect = Mock(side_effect=[0, ALL_IDLE, ALL_IDLE, ALL_IDLE])
        task._produce = Mock(return_value=0)
        task.process_building()
        self.assertEqual(task._produce.call_count, 2)
        self.assertEqual(task._collect.call_count, 4)
        task.ui_ensure.assert_not_called()
        task.send_key.assert_not_called()
        task.loop.assert_not_called()

    def test_missing_mill_returns_to_main_without_production(self):
        task = self.task
        task.config["先执行家园每日收菜"] = False
        task._in_mill.return_value = False
        task.ui_ensure = Mock()
        task.wait_click_feature = Mock()
        task._find_row_buildings = Mock(return_value={})
        task._scroll_to_next_row_at_end = Mock(return_value=True)
        task.process_building = Mock()
        task.run()
        task.process_building.assert_not_called()
        self.assertEqual(task.ui_ensure.call_args_list[-1], call(page_main))

    def test_stop_propagates_without_cleanup_clicks(self):
        task = self.task
        task._in_mill.return_value = False
        task.get_task_by_class = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            task.run()
        task.click.assert_not_called()
        task.send_key.assert_not_called()

    def test_interrupted_picker_closes_before_daily_claim_and_navigation(self):
        task = self.task
        task._in_picker.side_effect = [True, False]
        task.ui_ensure = Mock(return_value=True)
        task.get_task_by_class = Mock()
        task.wait_click_feature = Mock()
        task._find_row_buildings = Mock(return_value={(1, 0): Box(249, 484, 87, 82)})
        task.wait_until = Mock()
        task._collect = Mock(return_value=ALL_IDLE)
        task._produce = Mock(return_value=0)
        events = Mock()
        events.attach_mock(task.click, "click")
        events.attach_mock(task.send_key, "send_key")
        events.attach_mock(task.get_task_by_class.return_value.claim, "claim")
        events.attach_mock(task.ui_ensure, "navigate")
        task.run()
        self.assertEqual(
            events.mock_calls,
            [
                call.click(*mill._PICKER_CLOSE),
                call.send_key("esc", after_sleep=1),
                call.navigate(page_home_building),
                call.claim(),
                call.navigate(page_home),
                call.navigate(page_home_building),
                call.send_key("esc", after_sleep=1),
                call.navigate(page_home_building),
                call.navigate(page_main),
            ],
        )
