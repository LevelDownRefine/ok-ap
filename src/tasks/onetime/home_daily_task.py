from __future__ import annotations

from ok import TaskDisabledException, WaitFailedException

from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList
from src.data.page import page_home, page_main
from src.home.harvest import claim_home
from src.icons import Icons
from src.image.seed_shop import storage_state
from src.tasks.daily.daily_feature import DailyFeature
from src.tasks.onetime.home_hatch_task import HomeHatchTask
from src.tasks.onetime.home_incubate_task import HomeIncubateTask
from src.tasks.onetime.seed_shop_task import SeedShopTask


class HomeDailyTask(BaseGameTask):
    """家园每日任务：收菜 → 领取奇波并按需孵蛋 → 回主界面 → 买种子 → 添加种子 → 闪亮奇珍。

    独立运行；也可由 ``DailyFeature`` 包装后接入一键日常（日常不继承本类）。
    """

    uses_home = True

    CHARACTER, CARDS, KIBO, TREASURE, GIFT = CATEGORIES = (222, 334, 446, 558, 670)
    PURCHASE = -1
    PURCHASE_MAX = -2
    MAX_PURCHASE_ATTEMPTS = 3

    # ── 子任务参数（供 DailyFeature 接入日常时复用） ──
    # 账号覆盖存储挂的任务名；参数配置文件即 configs/<sub_task_config_name>.json，
    # 由框架加载进本实例的 self.config。
    sub_task_config_name = "HomeDailyTask"
    # 参数声明：{配置键: 默认值}。声明后：
    #   1. 本任务面板可编辑（_init_home_daily_config 注册）
    #   2. 被日常执行时经 _sub_task_cfg 读取（多账号覆盖 → 自身配置 → 默认值）
    #   3. 「账号配置」页可按账号覆盖（account_config_tab 收集声明了参数的子任务）
    sub_task_default_config: dict = {
        "自动孵蛋": False,
        "自动买种子": False,
        "自动添加种子": False,
        "闪亮奇珍": False,
    }
    # 与 sub_task_default_config 同键的说明文案
    sub_task_config_description: dict = {
        "自动孵蛋": "领取奇波后消耗星结卡孵蛋。是否孵化带特殊标志的蛋可在「自动孵蛋」任务中设置。",
        "自动买种子": "在「自动买种子」任务中勾选种子。每种买到当日上限，未勾选时跳过。",
        "自动添加种子": "进入耕作小屋，在种子仓库点击一键添加。",
        "闪亮奇珍": "按最大数量购买角色养成和奇波养成的折扣商品，星结卡只买幻彩",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "家园每日"
        self.icon = Icons.Task
        self.description = "完成家园每日任务"
        # 注册子任务参数声明
        self._init_home_daily_config()

    def _init_home_daily_config(self):
        """把参数声明注册进本任务的 default_config / config_description。"""
        self.default_config.update(self.sub_task_default_config)
        self.config_description.update(self.sub_task_config_description)

    def _add_seeds(self) -> None:
        """家园中枢 → 耕作小屋 → 种子管理 → 种子仓库 → 一键添加。"""
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()

        stable_since = None
        for frame in self.loop(25, raise_if_time_out=WaitFailedException("Could not verify seed storage")):
            if frame is None or self.is_loading_screen(frame):
                stable_since = None
                continue
            if self.find_one(FeatureList.home_seed_storage, frame=frame):
                enabled, full, reserve = storage_state(frame)
                # 满仓仍可合并同种堆叠。只有确实占满十二格或没有背包种子，
                # 才允许在稳定后结束，绝不以连续丢失输入作为成功证据。
                if full or not reserve:
                    now = self.active_time()
                    if stable_since is None:
                        stable_since = now
                    elif now - stable_since >= (3 if enabled else 1):
                        return
                else:
                    stable_since = None
                if enabled:
                    self.click(0.884, 0.896, after_sleep=0.6)
                else:
                    self.sleep(0.1)
                continue
            stable_since = None
            if button := self.find_one(FeatureList.home_seed_manage, frame=frame) or self.find_one(
                FeatureList.home_farm_hut, frame=frame
            ):
                self.click_box(button, after_sleep=0.6)

    def _get_page(self, frame) -> int | None:
        """优先识别购买弹窗，再按左栏光圈位置识别分类。未识别时返回 None。"""
        track = self.box_of_screen(0.57, 0.54, 0.715, 0.60)
        if slider := self.find_one(FeatureList.shiny_slider, box=track, frame=frame):
            x = slider.center()[0] * 1920 / self.width
            return self.PURCHASE_MAX if abs(x - 1338) <= 3 else self.PURCHASE
        area = self.box_of_screen(0.049, 232 / 1080, 0.092, 716 / 1080)
        if selected := self.find_one(FeatureList.shiny_selected, box=area, frame=frame):
            # 光圈模板中心在分类点击位置下方 28 像素（1080p）。
            y = selected.center()[1] * 1080 / self.height - 28
            for page in self.CATEGORIES:
                if abs(y - page) <= 18:
                    return page
        return None

    def _wait_page(self, target: int) -> None:
        """进入闪亮奇珍并点击目标分类，直到对应光圈亮起。"""
        for frame in self.loop(10):
            if frame is None:
                continue
            current = self._get_page(frame)
            if current == target:
                return
            if current in self.CATEGORIES:
                self.click(0.07, target / 1080, after_sleep=1)
            elif current is None and (entry := self.find_one(FeatureList.shiny_entry, frame=frame)):
                self.click_box(entry, after_sleep=1)

    def _find_item(self, frame, features: list[FeatureList]):
        """以折扣标记定位商品，仅在同一张商品卡内检查其余模板。"""
        area = self.box_of_screen(0.13, 0.09, 0.94, 0.80)
        badge, *required = features
        if not required:
            return self.find_one(badge, box=area, frame=frame)
        for item in self.find_feature(badge, box=area, frame=frame):
            x, y = item.center()
            left, top = x / self.width, y / self.height
            card = self.box_of_screen(left, top, left + 210 / 1920, top + 200 / 1080)
            if all(self.find_one(key, box=card, frame=frame) for key in required):
                return item
        return None

    def _buy_page(self, page: int, features: list[FeatureList]) -> bool:
        """购买当前分类的可见商品，连续 2 秒未找到目标时结束。

        Args:
            page: 允许点击商品的分类。
            features: 首项为折扣标记，其余为该商品必须匹配的模板。

        Returns:
            当前分类完成时返回 True，购买重试耗尽时返回 False，停止后续采购。
        """
        attempts = 0
        idle_since = None
        for frame in self.loop(120):
            if frame is None or self.is_loading_screen(frame):
                idle_since = None
                continue
            current = self._get_page(frame)
            if current in (self.PURCHASE, self.PURCHASE_MAX) and attempts >= self.MAX_PURCHASE_ATTEMPTS:
                self.log_info(f"闪亮奇珍：点击购买 {attempts} 次后弹窗仍在，可能余额不足，结束采购")
                return False
            if current == self.PURCHASE_MAX:
                idle_since = None
                attempts += 1
                self.click(0.665, 0.628, after_sleep=1)
            elif current == self.PURCHASE:
                idle_since = None
                self.click(0.762, 0.57)
            elif current == page and (item := self._find_item(frame, features)):
                idle_since = None
                attempts = 0
                self.click_box(item)
            elif self.handle_claim_popup(frame):
                attempts = 0
                idle_since = None
            elif idle_since is None:
                idle_since = self.active_time()
            elif self.active_time() - idle_since >= 2:
                break
            self.sleep(0.2)
        return True

    def _buy_shiny_treasures(self) -> None:
        """家园中枢 → 闪亮奇珍 → 角色养成 → 幻彩星结卡 → 奇波养成。"""
        if not self.ui_ensure(page_home):
            raise TaskDisabledException()

        for page, features in (
            (self.CHARACTER, [FeatureList.shiny_discount]),
            (self.CARDS, [FeatureList.shiny_discount, FeatureList.shiny_rainbow]),
            (self.KIBO, [FeatureList.shiny_discount]),
        ):
            self._wait_page(page)
            if not self._buy_page(page, features):
                break
        for frame in self.loop(10):
            if frame is None:
                continue
            if self.find_one(FeatureList.shiny_entry, frame=frame):
                break
            if self._get_page(frame) is not None:
                self.send_key("esc", after_sleep=1)
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()

    def run_home_daily(self):
        """家园每日完整流程，独立运行与被日常执行共用。"""
        # 收菜
        claim_home(self)

        # 自动孵蛋在同一次遍历中先领取再补蛋，不重复打开建筑。
        if self._sub_task_cfg("自动孵蛋") is True:
            if DailyFeature(self, HomeIncubateTask, switch_key="自动孵蛋").run() is False:
                raise RuntimeError(self.tr("未找到自动孵蛋任务"))
        elif DailyFeature(self, HomeHatchTask, switch_key="自动孵化").run() is False:
            raise RuntimeError("未找到自动孵化任务")

        # 子任务不会执行独立启动时的归位检查，按 H 进家园前必须先回到主界面。
        if not self.ui_ensure(page_main):
            raise TaskDisabledException()
        if (
            self._sub_task_cfg("自动买种子") is True
            and DailyFeature(self, SeedShopTask, switch_key="自动买种子").run() is False
        ):
            raise RuntimeError(self.tr("未找到自动买种子任务"))

        if self._sub_task_cfg("自动添加种子") is True:
            self._add_seeds()

        if self._sub_task_cfg("闪亮奇珍") is True:
            self._buy_shiny_treasures()

    def run(self):
        self.run_home_daily()
