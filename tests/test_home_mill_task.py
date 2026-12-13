import logging
import unittest
from pathlib import Path
from unittest.mock import Mock, call

import cv2
import numpy as np
from ok import Box, TaskDisabledException, WaitFailedException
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


def cached_frames(task, *frames):
    """模拟 loop 每次迭代更新任务的当前画面。"""
    for frame in frames:
        task.executor.frame = frame
        yield frame


def task_for_test():
    executor = Mock(config=config, locale="en_US", pause_start=None, text_fix={}, ocr_po_translation=None)
    executor.wait_until_settle_time = 0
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
        task.loop = Mock(return_value=[None, grid, grid])
        task.scroll_relative = Mock()
        task.ui_ensure = Mock()
        task.wait_click_feature = Mock()
        task.click_box = Mock()
        task.wait_building_open = Mock(wraps=task.wait_building_open)
        task.wait_until = Mock(side_effect=lambda condition, **kw: kw["pre_action"]())
        task._process_round = Mock(return_value=False)
        task.run()
        task.scroll_relative.assert_not_called()
        self.assertEqual(task.wait_click_feature.call_args.args[0], FeatureList.home_building_manage)
        task.wait_building_open.assert_called_once()
        tile = task.click_box.call_args.args[0]
        self.assertEqual(tile.name, FeatureList.home_building_mill)
        self.assertEqual(tile.center(), (292, 525))
        task._process_round.assert_called_once()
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
        self.task.executor.frame = grid
        self.assertFalse(self.task._in_mill())
        grid[:, 1500:] = 0
        self.task.executor.frame = grid
        self.assertTrue(self.task._in_mill())
        self.task.executor.frame = None
        self.assertFalse(self.task._in_mill())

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
            self.task.executor.frame = frame
            self.assertFalse(self.task._in_mill())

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

    def test_close_retries_while_picker_remains_visible(self):
        task = self.task
        picker = fixture("home_mill/ja_picker.jpg", 300, 246)
        mill_frame = fixture("home_mill/ja_mill.jpg", 176, 144)
        task.loop = Mock(return_value=cached_frames(task, picker, picker, mill_frame, mill_frame))
        task.click_box = Mock()
        task.picker.ensure_close(require_picker=True)
        self.assertEqual(task.click_box.call_count, 2)
        self.assertEqual(task.click_box.call_args.args[0].name, FeatureList.home_claim_cross)

    def test_only_selected_material_matches_in_five_slot_picker(self):
        frame = cv2.imread(str(ROOT / "ok_templates/home_mill_material.png"))
        assert frame is not None
        task = self.task
        task.executor.method.width, task.executor.method.height = frame.shape[1], frame.shape[0]
        task.executor.frame = frame
        self.assertTrue(task.picker.is_open())
        selected = [task.picker._slot_selected(x, 490) for x in (660, 807, 954, 1102, 1249)]
        self.assertEqual(selected, [True, False, False, False, False])

    def test_japanese_mill_icons_selection_and_mixed_queue(self):
        frame = fixture("home_mill/ja_mill.jpg", 176, 144)
        task = self.task
        task.loop = Mock(return_value=[frame])
        task.executor.frame = frame
        self.assertTrue(task.is_building_open())
        self.assertFalse(task.picker.is_open())
        for _, recipe in mill.PRODUCTS:
            with self.subTest(recipe=recipe):
                card = task._find_recipe(recipe)
                self.assertIsNotNone(card)
                self.assertEqual(task._recipe_selected(card), recipe == FeatureList.home_mill_tomato_sauce)
        task.executor.exit_event.is_set.return_value = False
        task.next_frame = Mock(return_value=frame)
        self.assertEqual(task.get_available_num(), 1)
        self.assertEqual(task._quantity(), 1)

    def test_mill_picker_reads_plain_stock_and_requires_highlight(self):
        frame = fixture("home_mill/ja_picker.jpg", 300, 246)
        task = self.task
        task.executor.frame = frame
        self.assertTrue(task.picker.is_open())
        closed = fixture("home_mill/ja_mill.jpg", 176, 144)
        task.executor.exit_event.is_set.return_value = False
        task.next_frame = Mock(return_value=frame)
        task.loop = Mock(side_effect=[[frame], [frame], cached_frames(task, frame, closed)])
        self.assertTrue(task._pick_material(FeatureList.home_mill_wheat_flour))
        self.assertEqual(task.click.call_count, 1)
        self.assertEqual(task.click.call_args_list[-1], call(*task.picker.CONFIRM, after_sleep=0.5))
        task.click.reset_mock()
        task.config["优先高品质食材"] = True
        task.executor.frame = frame
        task.loop.side_effect = [[frame], [frame]]
        # 高品质原料足够，但画面仍选中左侧，不能确认错误品质。
        task.picker.ensure_close = Mock()
        self.assertFalse(task._pick_material(FeatureList.home_mill_wheat_flour))
        task.picker.ensure_close.assert_called_once()
        self.assertNotIn(call(*task.picker.CONFIRM, after_sleep=0.5), task.click.call_args_list)

    def test_picker_uses_real_stock_positions_and_confirms_only_the_highlighted_slot(self):
        frame = fixture("home_orders/ja_material_choice.jpg", 300, 246)
        task = self.task
        task.executor.frame = frame
        self.assertTrue(task.picker.is_open())
        closed = cv2.imread(str(ROOT / "ok_templates/screenshot_20261127_222930.png"))
        task.is_building_open = Mock(side_effect=lambda: task.frame is closed)
        task.executor.exit_event.is_set.return_value = False
        task.next_frame = Mock(return_value=frame)
        task.loop = Mock(side_effect=[[frame], [frame], cached_frames(task, frame, closed)])
        self.assertTrue(task._pick_material(FeatureList.home_mill_wheat_flour))
        self.assertEqual(task.click.call_count, 1)
        self.assertEqual(task.click.call_args_list[-1], call(*task.picker.CONFIRM, after_sleep=0.5))
        task.click.reset_mock()
        task.config["优先高品质食材"] = True
        # 右侧品质只有 3 个原料，不足两份，仍应选择左侧。
        task.executor.exit_event.is_set.return_value = False
        task.executor.frame = frame
        task.next_frame = Mock(return_value=frame)
        task.loop = Mock(side_effect=[[frame], [frame], cached_frames(task, frame, closed)])
        self.assertTrue(task._pick_material(FeatureList.home_mill_wheat_flour))
        self.assertEqual(task.click.call_count, 1)


class MillProductionTests(unittest.TestCase):
    def setUp(self):
        self.task = task_for_test()
        self.frame = np.full((1080, 1920, 3), 230, np.uint8)
        self.task.next_frame = Mock(return_value=self.frame)
        self.task.loop = Mock(return_value=[self.frame])
        self.task._in_mill = Mock(return_value=True)
        self.task.picker.is_open = Mock(return_value=False)
        self.task.ocr = Mock(return_value=[])
        self.task._recipe_offset = 0
        self.task.total_started = 0

    def test_changed_selection_prevents_confirmation(self):
        picker = self.task.picker
        picker.is_open.return_value = True
        picker._slot_selected = Mock(side_effect=[True, False])
        self.assertTrue(picker.ensure_select(Box(650, 480, 30, 20)))
        self.assertFalse(picker.ensure_confirm())
        self.task.click.assert_not_called()

    def test_missing_recipe_retries_without_clicking(self):
        task = self.task
        task.find_one = Mock(return_value=None)
        task.loop.return_value = [self.frame, self.frame]
        self.assertIsNone(task._find_recipe(FeatureList.home_mill_salt))
        self.assertEqual(task.find_one.call_count, 2)
        task.click.assert_not_called()

    def test_counts_idle_templates_in_queue_column(self):
        task = self.task
        task.find_feature = Mock(return_value=[Box(230, 560, 54, 55), Box(234, 869, 54, 55)])
        task.wait_building_open = Mock()
        self.assertEqual(task.get_available_num(), 2)
        task.wait_building_open.assert_called_once_with()
        task.find_feature.assert_called_once_with(
            FeatureList.home_production_idle,
            box=task.box_of_screen(*task.IDLE_SLOT_BOX),
            limit=4,
        )
        task.ocr.assert_not_called()

    def test_claim_retries_only_while_queue_is_unchanged(self):
        task = self.task
        task.get_available_num = Mock(side_effect=[1, 1, 3, 3, 3])
        task.wait_click_claim = Mock(return_value=True)
        task.executor.frame = self.frame
        task.executor.exit_event.is_set.return_value = False
        task.active_time = Mock(side_effect=[0, 0.1, 0.3, 1.5])
        self.assertFalse(task._process_round([]))
        self.assertEqual(task.wait_click_claim.call_args_list, [call(), call(time_out=1, after_sleep=0)])

    def test_material_counts_and_unreadable_stock(self):
        self.assertEqual(mill._amounts("１２，３４５ ／ １，０００"), (12345, 1000))
        self.assertEqual(mill._amounts("1.5萬/2"), (15000, 2))
        self.assertEqual(mill._amounts("1.5K", unit_cost=3), (1500, 3))
        self.assertEqual(mill._amounts("2/5", unit_cost=3), (2, 5))
        for invalid in ("", "23", "0/0", "1,2/3", "3/"):
            self.assertIsNone(mill._amounts(invalid))

    def test_missing_building_does_not_confirm_last_slot_filled(self):
        task = self.task
        task.find_one = Mock(return_value=None)
        task.executor.exit_event.is_set.return_value = False
        task.active_time = Mock(side_effect=[0, 0, 11])
        retry = Mock()
        with self.assertRaises(WaitFailedException):
            task.wait_update(1, expected=0, post_action=retry)
        retry.assert_not_called()

    def test_unexpected_queue_change_does_not_repeat_production(self):
        task = self.task
        task.get_available_num = Mock(return_value=1)
        task.executor.exit_event.is_set.return_value = False
        task.active_time = Mock(side_effect=[0, 11])
        retry = Mock()
        self.assertFalse(task.wait_update(3, expected=2, post_action=retry))
        retry.assert_not_called()

    def test_full_queue_is_valid(self):
        task = self.task
        task.executor.exit_event.is_set.return_value = False
        task.find_one = Mock(side_effect=[None, Box(340, 710, 40, 50)])
        task.find_feature = Mock(return_value=[])
        self.assertEqual(task.get_available_num(), 0)
        self.assertEqual(task.find_one.call_count, 2)
        task.find_feature.assert_called_once()

    def test_salt_retries_start_until_one_slot_stays_occupied(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task._pick_material = Mock()
        task._recipe_selected = Mock(return_value=True)
        task._quantity = Mock(return_value=20)
        task.get_available_num = Mock(side_effect=[4, 4, 4, 3, 3])
        task.executor.frame = self.frame
        task.executor.exit_event.is_set.return_value = False
        task.active_time = Mock(side_effect=[0, 1, 2, 2.1, 3.2])
        self.assertTrue(task._produce_one(FeatureList.home_mill_salt, 4))
        task._pick_material.assert_not_called()
        self.assertEqual(
            task.click.call_args_list,
            [
                call(*mill._QUANTITY_MAX, after_sleep=0.3),
                call(*mill._START_BUTTON, after_sleep=1),
                call(*mill._START_BUTTON, after_sleep=1),
            ],
        )

    def test_max_preview_requires_two_units(self):
        task = self.task
        task._find_recipe = Mock(return_value=Box(510, 250, 22, 22))
        task._select_recipe = Mock(return_value=True)
        task._pick_material = Mock(return_value=True)
        task._recipe_selected = Mock(return_value=True)
        task.get_available_num = Mock(return_value=4)
        task.wait_update = Mock(return_value=True)
        for quantity, expected in ((100, True), (5, True), (2, True), (1, False), (0, False), (None, False)):
            with self.subTest(quantity=quantity):
                task._quantity = Mock(return_value=quantity)
                task.click.reset_mock()
                task._pick_material.reset_mock()
                self.assertEqual(task._produce_one(FeatureList.home_mill_pie_flour, 4), expected)
                task._pick_material.assert_called_once_with(FeatureList.home_mill_pie_flour)
                self.assertEqual(task.wait_update.called, expected)
                task.wait_update.reset_mock()
                task._quantity.assert_called_once_with()

    def test_missing_popup_retries_until_timeout_without_confirming(self):
        task = self.task
        task.executor.frame = self.frame
        task.executor.exit_event.is_set.return_value = False
        task.active_time = Mock(side_effect=[0, 4, 8, 11])
        task.picker.ensure_close = Mock()
        self.assertFalse(task._pick_material(FeatureList.home_mill_wheat_flour))
        self.assertEqual(task.click.call_args_list, [call(*task.picker.INGREDIENT, after_sleep=1)] * 3)
        task.send_key.assert_not_called()

    def test_round_rotates_across_refills_and_stops_after_all_recipes_fail(self):
        task = self.task
        task.wait_click_claim = Mock(return_value=False)
        task.get_available_num = Mock(side_effect=[2, 2, 1, 0, 1, 1])
        task._produce_one = Mock(side_effect=[False, True, True, False, False, False])
        recipes = ["a", "b", "c"]
        self.assertTrue(task._process_round(recipes))
        self.assertFalse(task._process_round(recipes))
        self.assertEqual([c.args[0] for c in task._produce_one.call_args_list], list("abcabc"))
        self.assertEqual(task.total_started, 2)
        self.assertEqual(task.wait_click_claim.call_count, 2)

    def test_loop_waits_only_after_filling_queue(self):
        task = self.task
        task.config["循环执行"] = True
        task._process_round = Mock(side_effect=[True, False])
        task._wait_next_round = Mock()
        task.process_building()
        task._wait_next_round.assert_called_once_with()
        self.assertEqual(task._process_round.call_count, 2)

    def test_missing_mill_does_not_silently_succeed(self):
        task = self.task
        task.config["先执行家园每日收菜"] = False
        task.loop.return_value = [self.frame] * 2
        task._in_mill.return_value = False
        task.ui_ensure = Mock()
        task.wait_click_feature = Mock()
        task._find_row_buildings = Mock(return_value={})
        task._scroll_to_next_row_at_end = Mock(return_value=True)
        task._mill_found = True
        with self.assertRaisesRegex(RuntimeError, "未在建筑管理中找到磨坊"):
            task.run()
        self.assertEqual(task.ui_ensure.call_args_list[-1], call(page_main))

    def test_stop_propagates_without_cleanup_clicks(self):
        task = self.task
        task._in_mill.return_value = False
        task.loop.return_value = [self.frame] * 2
        task.get_task_by_class = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            task.run()
        task.click.assert_not_called()
        task.send_key.assert_not_called()

    def test_close_picker_retries_after_transient_miss(self):
        task = self.task
        close = Box(1565, 271, 25, 26)
        task.find_one = Mock(side_effect=[close, None, close, None, None])
        task.click_box = Mock()
        task.loop.return_value = [self.frame] * 5
        task.picker.ensure_close()
        task.loop.assert_called_once_with(10, raise_if_time_out=False)
        self.assertEqual(task.click_box.call_args_list, [call(close, after_sleep=0.5)] * 2)

    def test_visible_picker_times_out_without_repeating_cleanup(self):
        task = self.task
        task._process_round = Mock(side_effect=lambda _: task.picker.ensure_close())
        task.find_one = Mock(return_value=Box(1565, 271, 25, 26))
        task.click_box = Mock()
        task._leave_interrupted_mill = Mock()
        with self.assertRaises(RuntimeError):
            task.process_building()
        task._leave_interrupted_mill.assert_not_called()

    def test_interrupted_picker_closes_before_daily_claim_and_navigation(self):
        task = self.task
        task.picker.is_open.side_effect = [True, False, False]
        close = Box(1565, 271, 25, 26)
        task.find_one = Mock(side_effect=[close, None, None])
        task.click_box = Mock()
        task.loop.return_value = [self.frame] * 3
        task.ui_ensure = Mock(return_value=True)
        task.get_task_by_class = Mock()
        task.wait_click_feature = Mock()
        task._find_row_buildings = Mock(return_value={(1, 0): Box(249, 484, 87, 82)})
        task.wait_until = Mock()
        task._process_round = Mock(return_value=False)
        events = Mock()
        events.attach_mock(task.click_box, "click_box")
        events.attach_mock(task.send_key, "send_key")
        events.attach_mock(task.get_task_by_class.return_value.claim, "claim")
        events.attach_mock(task.ui_ensure, "navigate")
        task.run()
        self.assertEqual(
            events.mock_calls,
            [
                call.click_box(close, after_sleep=0.5),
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
