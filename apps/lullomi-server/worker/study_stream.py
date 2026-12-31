"""拆书只播报当前分片的接收量。未校验的模型内容不进入事件或报告。"""

from time import monotonic

from common.db import SYSTEM, actor, require

from . import engine


class StudyStream:
    def __init__(self, node):
        self.node = node
        self.characters = 0
        self.started = self.checked = self.renewed = monotonic()
        self.next_update = 0
        self.stage = getattr(node, "whole_book_stage", None)
        self.part = {"stage": self.stage} if self.stage else node.study_part

    def before_send(self):
        # 只有已经发出的请求可以在暂停后收尾，发送前必须持有运行中的有效租约。
        with actor(SYSTEM):
            engine.current(self.node)
        stop = getattr(self.node, "study_stop", None)
        require(stop is None or not stop.is_set(), 409, "study_stopped")

    def __call__(self, text):
        self.poll()
        if not text:
            return
        self.characters += len(text)
        require(self.characters <= 2_000_000, 502, "invalid_study_response")
        if monotonic() >= self.next_update:
            with actor(SYSTEM):
                task = self._task()
                if task.status == "running":
                    engine.validate(task)
                    engine.event(
                        task,
                        "whole_book_stage_receiving" if self.stage else "study_part_receiving",
                        self.part | {"characters": self.characters},
                    )
            self.checked = monotonic()
            self.next_update = self.checked + 2

    def _task(self):
        # 暂停只允许在途请求收尾，不授予新外发或结果写回权限。
        task = engine.find_locked_task(self.node.task_id)
        require(
            task and engine.owns_lease(task, self.node, draining_study=True), 409, "stale_lease"
        )
        return task

    def poll(self):
        # 在等待首字和后续数据时也能停止。超时无法判断服务方是否完成，不能自动重发。
        now = monotonic()
        if now - self.started > 300 or (not self.characters and now - self.started > 90):
            raise TimeoutError
        if now - self.renewed >= 25:
            with actor(SYSTEM):
                task = self._task()
                if task.status == "running":
                    engine.validate(task)
                engine.renew(self.node, task)
            self.checked = self.renewed = monotonic()
        elif now - self.checked >= 0.5:
            with actor(SYSTEM):
                self._task()
            self.checked = monotonic()
