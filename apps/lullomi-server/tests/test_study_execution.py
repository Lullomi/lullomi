import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from adapters import provider
from domains import models as m
from worker.engine import tick


def submit(a, text="第一章 潮声\n潮退。", **options):
    file = SimpleUploadedFile("潮声.txt", text.encode())
    path = "/studies/" + a.call("POST", "/studies", {"file": file}, upload=True)["study_id"]
    preview = a.call("POST", path + "/preview", {"model_profile_id": a.profile, **options})
    job = a.call("POST", path + "/runs", {"preview_id": preview["preview_id"]}, 202)
    assert not a.calls and not m.ModelCall.objects.exists()
    return path + "/runs/" + job["run_id"]


def test_empty_part_is_a_retryable_gap_not_a_stop(model, monkeypatch):
    a = model
    path = submit(a, "第一章 题记\n卷一。\n第二章 潮声\n潮退。")
    answers = iter(
        [
            "[]",
            '```json\n[{"dimension":"文风","claim":"停顿","quote":"潮退"}]\n```',
            '[{"dimension":"文风","claim":"题记","quote":"卷一"}]',
        ]
    )

    def reply(conn, profile, prompt, delta):
        a.calls.append(prompt)
        return next(answers), {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    state = a.call("GET", path)
    assert state["status"] == "failed" and state["queue_reason"] == "study_no_findings"
    assert len(a.calls) == 2
    partial = a.call("GET", path + "/report")
    assert partial["partial"] and partial["coverage"] == [state["chapters"][1]["chapter_key"]]
    assert partial["gaps"][0]["chapter_key"] == state["chapters"][0]["chapter_key"]
    assert partial["statistics"]["characters"] == 3
    a.call("POST", path + "/retry", {"expected_generation": 1})
    assert tick() and a.call("GET", path)["status"] == "completed"
    assert len(a.calls) == 3 and a.calls[0] == a.calls[2]
    assert a.call("GET", path + "/report?generation=1") == partial
    first = state["chapters"][0]["chapter_key"]
    assert not a.call("GET", path + f"/report?generation=1&chapter_key={first}")["findings"]


def test_read_chapter_filters_before_paging_and_keeps_report_scope(model, monkeypatch):
    from uuid import uuid4

    from tests.conftest import Author

    path = submit(model, "第一章 同名\n潮退。\n第二章 同名\n灯亮。")
    answers = iter(
        [
            '[{"dimension":"文风","claim":"海","quote":"潮退"}]',
            '[{"dimension":"文风","claim":"岸","quote":"灯亮"}]',
        ]
    )
    monkeypatch.setattr(provider, "complete", lambda *args: (next(answers), {}))
    assert tick()
    second = model.call("GET", path)["chapters"][1]["chapter_key"]
    for query in ("overview=true", "dimension=文风&limit=1"):
        report = model.call("GET", path + f"/report?{query}&chapter_key={second}")
        assert report["completed_parts"] == len(report["coverage"]) == 2
        assert report["dimension_counts"] == {"文风": 1}
        assert [f["claim"] for f in report["findings"]] == ["岸"]
    progress = model.call("GET", path + f"/progress?chapter_key={second}&limit=1")
    assert [part["chapter_key"] for part in progress["items"]] == [second]
    assert progress["next_cursor"] is None
    other = Author("another-reader")
    for endpoint in ("report", "progress"):
        base = path + f"/{endpoint}?chapter_key="
        model.call("GET", base + str(uuid4()), status=404)
        other.call("GET", base + second, status=404)


@pytest.mark.parametrize(
    "answer",
    [
        "其他回答",
        '[{"dimension":"人物关系","claim":"越界"}]',
        '[{"dimension":"文风","claim":" "}]',
        '{"findings":[]}',
        r'[{"dimension":"文风","claim":"短\u0000句"}]',
    ],
)
def test_invalid_result_stays_unpublished(model, monkeypatch, answer):
    path = submit(model, dimensions=["文风"])
    monkeypatch.setattr(provider, "complete", lambda *args: (answer, {}))
    assert tick()
    state = model.call("GET", path)
    assert state["status"] == "failed" and state["queue_reason"] == "invalid_study_response"
    assert state["items"][0]["status"] == "failed"
    assert not m.StudyReport.objects.exists() and m.ModelCall.objects.count() == 1


def test_live_response_has_bounded_events_and_no_raw_text(model, monkeypatch):
    path = submit(model)
    snapshots = []

    def reply(conn, profile, prompt, delta):
        snapshots.append(model.call("GET", path))
        delta("模拟响应")
        for _ in range(200):
            delta("续")
        snapshots.append(model.call("GET", path))
        return '[{"dimension":"文风","claim":"短句","quote":"潮退"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    assert [s["received_characters"] for s in snapshots] == [0, 4]
    assert all(s["items"][0]["status"] == "running" for s in snapshots)
    assert model.call("GET", path)["received_characters"] == 0
    events = m.TaskEvent.objects.order_by("seq")
    assert list(events.values_list("kind", flat=True)) == [
        "queued",
        "started",
        "study_part_started",
        "study_part_receiving",
        "usage",
        "study_part_completed",
        "completed",
    ]
    assert not events.filter(payload_ref__contains="模拟响应").exists()


def test_unknown_stops_other_chapters_and_cannot_retry(model, monkeypatch):
    path = submit(model, "第一章 潮声\n潮退。\n第二章 夜\n无声。")

    def interrupted(conn, profile, prompt, delta):
        delta("部分结果")
        raise TimeoutError

    monkeypatch.setattr(provider, "complete", interrupted)
    assert tick()
    state = model.call("GET", path)
    assert state["status"] == "uncertain" and state["allowed_actions"] == ["reconcile", "cancel"]
    model.call("POST", path + "/retry", {"expected_generation": 1}, 409)
    assert not tick() and m.ModelCall.objects.get().status == "uncertain"


def test_many_fast_parts_renew_one_worker_lease(model, monkeypatch):
    from datetime import timedelta

    from worker import engine

    # 每次调用都短于流式续租间隔，但整本书超过一次租约。
    path = submit(model, "\n".join(f"第{i}章 潮声\n潮退。" for i in range(1, 12)))
    start = engine.now()
    monkeypatch.setattr(engine, "now", lambda: start + timedelta(seconds=20 * len(model.calls)))

    def reply(conn, profile, prompt, delta):
        model.calls.append(prompt)
        delta("潮")
        return '[{"dimension":"文风","claim":"短句","quote":"潮退"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    assert model.call("GET", path)["status"] == "completed"
    assert len(model.calls) == 11
    assert model.call("GET", path + "/report")["completed_parts"] == 11


def test_study_receiving_events_reset_each_part(model, monkeypatch):
    from worker import study_stream

    path = submit(model, "第一章 潮声\n潮退。\n第二章 夜\n潮退。")
    current = 0
    monkeypatch.setattr(study_stream, "monotonic", lambda: current)
    counts = []

    def reply(conn, profile, prompt, delta):
        nonlocal current
        counts.append(model.call("GET", path)["received_characters"])
        delta("潮")
        current += 3
        delta("退。")
        counts.append(model.call("GET", path)["received_characters"])
        return '[{"dimension":"文风","claim":"短句","quote":"潮退"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    assert counts == [0, 3, 0, 3]
    assert model.call("GET", path)["status"] == "completed"


@pytest.mark.parametrize("delay", [0.6, 26])
def test_pause_drains_inflight_response_without_reusing_late_result(model, monkeypatch, delay):
    from worker import study_stream

    path = submit(model, "第一章 雨\n雨声。\n第二章 海\n海浪。")
    current = 0
    monkeypatch.setattr(study_stream, "monotonic", lambda: current)

    def reply(conn, profile, prompt, delta):
        nonlocal current
        model.calls.append(prompt)
        if len(model.calls) == 1:
            delta("[")
            model.call("POST", path + "/pause", {"expected_generation": 1})
            assert model.call("GET", path)["awaiting_response"]
            current += delay
            delta.poll()
            delta("]")
            current += 26
            delta.poll()
        return '[{"dimension":"文风","claim":"短句","quote":"雨声"}]', {"prompt_tokens": 20}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    paused = model.call("GET", path)
    assert paused["status"] == "paused" and "resume" in paused["allowed_actions"]
    assert not paused["awaiting_response"] and len(model.calls) == 1
    call = m.ModelCall.objects.get()
    assert call.status == "completed" and call.input_tokens == 20
    assert m.TaskEvent.objects.filter(kind="study_part_receiving").count() == 1
    assert not m.StudyReport.objects.exists()
    assert not m.StudyItem.objects.filter(result_ref__isnull=False).exists()
    model.call("POST", path + "/resume", {"expected_generation": 1})
    assert tick() and model.call("GET", path)["status"] == "completed"
    assert len(model.calls) == 3


def test_pause_does_not_mask_real_stream_interruption(model, monkeypatch):
    path = submit(model)

    def reply(conn, profile, prompt, delta):
        model.call("POST", path + "/pause", {"expected_generation": 1})
        raise TimeoutError

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    state = model.call("GET", path)
    assert not state["awaiting_response"] and state["allowed_actions"] == ["reconcile", "cancel"]
    assert m.ModelCall.objects.get().status == "uncertain"
    model.call("POST", path + "/resume", {"expected_generation": 1}, 409)


def test_progress_event_must_match_current_part(model, monkeypatch):
    import json

    from common.db import SYSTEM, actor
    from worker import engine

    path = submit(model, "第一章 潮声\n" + "潮" * 6010)

    def reply(conn, profile, prompt, delta):
        model.calls.append(prompt)
        if len(model.calls) == 1:
            delta("潮" * 99)
        else:
            first = m.TaskEvent.objects.get(kind="study_part_receiving")
            data = json.loads(first.payload_ref)
            assert data == {
                "chapter_key": model.call("GET", path)["chapters"][0]["chapter_key"],
                "part_no": 1,
                "characters": 99,
            }
            with actor(SYSTEM):
                engine.event(m.Task.objects.get(), "study_part_receiving", data)
            assert model.call("GET", path)["received_characters"] == 0
        return '[{"dimension":"文风","claim":"短句","quote":"潮"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick() and model.call("GET", path)["status"] == "completed"


def test_queue_reason_sends_one_event_per_change(model, monkeypatch):
    from worker import engine

    path = submit(model)
    monkeypatch.setattr(engine, "AUTHOR_WORKER_LIMIT", 1)
    # 一名作者先占用一个槽位，第二本排队。
    assert engine.claim()
    waiting = submit(model)
    assert not engine.claim() and not engine.claim()
    state = model.call("GET", waiting)
    assert state["queue_reason"] == "author_worker_limit" and state["last_seq"] == 2
    assert (
        m.TaskEvent.objects.filter(task_id=state["task_id"], kind="queue_reason_changed").count()
        == 1
    )
    model.call("POST", path + "/cancel", {"expected_generation": 1})
    assert not engine.claim(can_start=False)
    assert model.call("GET", waiting)["last_seq"] == 3


@pytest.mark.parametrize("stop", ["cancel", "expire"])
def test_paused_poll_rejects_cancellation_or_lost_lease(model, monkeypatch, stop):
    from datetime import timedelta

    from worker import engine, study_stream

    path = submit(model, "第一章 雨\n雨声。\n第二章 海\n海浪。")
    current = 0
    monkeypatch.setattr(study_stream, "monotonic", lambda: current)

    def reply(conn, profile, prompt, delta):
        nonlocal current
        model.calls.append(prompt)
        delta("[")
        model.call("POST", path + "/pause", {"expected_generation": 1})
        if stop == "cancel":
            model.call("POST", path + "/cancel", {"expected_generation": 1})
        else:
            expired = engine.now() + timedelta(minutes=4)
            monkeypatch.setattr(engine, "now", lambda: expired)
        current += 0.6
        delta.poll()
        return '[{"dimension":"文风","claim":"迟到","quote":"雨声"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    state = model.call("GET", path)
    assert state["status"] == ("cancelled" if stop == "cancel" else "paused")
    assert not state["awaiting_response"] and "resume" not in state["allowed_actions"]
    assert m.ModelCall.objects.get().status == "uncertain" and len(model.calls) == 1
    assert not m.StudyReport.objects.exists()
    assert not m.StudyItem.objects.filter(result_ref__isnull=False).exists()


@pytest.mark.django_db(transaction=True)
def test_queue_snapshot_can_replay_concurrent_reason_change(model, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import connections

    from domains import studies
    from worker import engine

    monkeypatch.setattr(engine, "AUTHOR_WORKER_LIMIT", 1)
    submit(model)
    assert engine.claim()
    waiting = submit(model)
    before = model.call("GET", waiting)
    original = studies.summary

    def change_reason():
        try:
            assert not engine.claim()
        finally:
            connections.close_all()

    def after_task_read(task, *args, **kwargs):
        # 第一条连接已读任务，第二条连接提交排队事件后再序列化快照。
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(change_reason).result(timeout=5)
        return original(task, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(studies, "summary", after_task_read)
        snapshot = model.call("GET", waiting)
    after = model.call("GET", waiting)
    assert after["queue_reason"] == "author_worker_limit" and after["last_seq"] == 2
    assert snapshot["queue_reason"] == before["queue_reason"] != after["queue_reason"]
    assert snapshot["last_seq"] == before["last_seq"] == 1
    from asgiref.sync import async_to_sync

    # 结束队列等待，让真实 SSE 读取在发完变更事件后正常结束。
    model.call("POST", waiting + "/cancel", {"expected_generation": 1})
    response = model.client.get(
        "/api/v1" + waiting + "/events", HTTP_LAST_EVENT_ID=str(snapshot["last_seq"])
    )

    async def read():
        return [chunk.decode() async for chunk in response.streaming_content]

    frames = async_to_sync(read)()
    assert frames[0].startswith("id: 2\nevent: queue_reason_changed\n")
    assert "author_worker_limit" in frames[0]
    assert frames[1].startswith("id: 3\nevent: cancelled\n")
