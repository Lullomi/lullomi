"""拆书只播报当前分片的接收量。未校验的模型内容不进入事件或报告。"""

import json
from time import monotonic

from common.db import SYSTEM, active, actor, require
from domains import models as m

from . import engine


class StudyStream:
    def __init__(self, node):
        self.node = node
        self.characters = 0
        self.started = self.checked = self.renewed = monotonic()
        self.next_update = 0
        self.part = None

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
                    if self.part is None:
                        started = active(
                            m.TaskEvent,
                            task_id=task.id,
                            generation=task.generation,
                            kind="study_part_started",
                        ).latest("seq")
                        self.part = json.loads(started.payload_ref)
                    engine.event(
                        task, "study_part_receiving", self.part | {"characters": self.characters}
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
