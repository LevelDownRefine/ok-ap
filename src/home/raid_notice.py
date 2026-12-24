"""家园操作共用的危机讨伐通知等待逻辑。"""

from collections.abc import Callable

from src.core.base_game_task import BaseGameTask
from src.image.raid_notice import raid_notice_visible

NOTICE_GRACE_SECONDS = 90


class RaidNoticeLoop:
    """通知遮挡时刷新阶段时限，整个操作仍受 task.loop 的总时限约束。"""

    def __init__(self, task: BaseGameTask, timeout: float, *, grace: float = NOTICE_GRACE_SECONDS):
        self.task = task
        self.timeout = timeout
        self.total = timeout + grace
        self.deadline = 0.0

    def reset(self, now: float) -> None:
        """开始下一阶段，保留原有总时限。"""
        self.deadline = now + self.timeout

    def frames(self, visible: Callable | None = None, *, include_deadline: bool = False):
        """逐帧检查遮挡，保留原帧供调用方优先确认操作结果。

        Args:
            visible: 仅指定页面上的通知需要等待，默认不限页面。
            include_deadline: 是否处理恰好位于阶段截止时间的帧。

        Yields:
            当前帧、活跃时间和通知是否遮挡当前操作。
        """
        self.reset(self.task.active_time())
        waiting = False
        for frame in self.task.loop(self.total, raise_if_time_out=False):
            now = self.task.active_time()
            if now > self.deadline or (not include_deadline and now == self.deadline):
                break
            if frame is not None and self.task.is_loading_screen(frame):
                frame = None
            blocked = frame is not None and raid_notice_visible(frame) and (visible is None or visible(frame))
            if blocked:
                if not waiting:
                    self.task.logger.info("危机讨伐通知遮挡操作，等待消失后重新定位")
                self.reset(now)
            waiting = blocked
            yield frame, now, blocked
            if blocked:
                self.task.sleep(0.2)
        if waiting:
            self.task.logger.warning("危机讨伐通知持续遮挡，等待超时")
