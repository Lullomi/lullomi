"""合成样书。核对不会触发调用，续跑只处理作者选择的缺口和剩余片段。"""

import json
from datetime import timedelta
from threading import Barrier

import pytest

from adapters import provider
from common.db import SYSTEM, actor, change
from domains import models as m
from tests.conftest import Author
from tests.test_study_execution import submit
from worker import engine

BOOK = "第一章 雨\n潮退。\n第二章 海\n潮退。\n第三章 夜\n潮退。"
RESULT = '[{"dimension":"文风","claim":"停顿","quote":"潮退"}]'


def decision(state, choice="retry"):
    args = {
        "expected_generation": state["generation"],
        "review_id": state["recovery"]["review_id"],
        "decision": choice,
    }
    if (choice == "retry" and state["recovery"]["parts"]) or state["recovery"].get("repeat_parts"):
        args["confirmed_repeat_cost"] = True
    return args


def interrupt_second(a, monkeypatch):
    path = submit(a, BOOK)

    def reply(conn, profile, prompt, delta):
        a.calls.append(json.loads(prompt.messages[1]["content"])["chapter"])
        if len(a.calls) == 2:
            delta("未校验内容")
            raise TimeoutError
        return RESULT, {}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick()
    return path


@pytest.mark.parametrize("choice", ["skip", "retry"])
def test_review_uses_current_generation_and_keeps_evidence(model, monkeypatch, choice):
    a = model
    path = interrupt_second(a, monkeypatch)
    state = a.call("GET", path)
    assert state["status"] == "uncertain" and "reconcile" in state["allowed_actions"]
    second = state["chapters"][1]["chapter_key"]
    (part,) = state["recovery"]["parts"]
    assert (part["chapter_key"], part["part_no"]) == (second, 1)
    call = m.ModelCall.objects.get(status="uncertain")
    assert part["call"]["model_name"] == "demo" and part["call"]["created_at"]
    assert state["recovery"]["service_host"] == "127.0.0.1"
    assert part["call"]["call_id"] == str(call.call_id)
    assert "未校验内容" not in str(state) and "潮退" not in str(state)
    assert state["recovery"]["can_skip"]
    assert a.call("GET", path) == state and not engine.tick() and a.calls == [1, 2]
    original = a.call("GET", path + "/report")
    url = path + "/reconcile"
    args = decision(state, choice)
    other = Author("other")
    other.call("GET", path, status=404)
    other.call("POST", url, args, 404)
    a.call("POST", url, args | {"review_id": "0" * 64}, 409)
    a.call("POST", url, args | {"expected_generation": 0}, 409)
    a.call("POST", url, {"expected_generation": 1}, 422)
    a.call("POST", path + "/retry", {"expected_generation": 1}, 409)
    queued = a.call("POST", url, args, key="once")
    assert queued["status"] == "queued" and queued["generation"] == 2
    assert a.call("POST", url, args, key="once") == queued
    a.call("POST", url, args, 409)
    assert a.calls == [1, 2]
    assert m.TaskEvent.objects.filter(kind="study_reconciled", generation=1).count() == 1
    assert engine.tick() and not engine.tick()
    assert a.call("GET", path)["status"] == "completed"
    assert a.call("GET", path + "/report?generation=1") == original
    final = a.call("GET", path + "/report")
    assert final["generation"] == 2
    if choice == "skip":
        assert a.calls == [1, 2, 3] and final["completed_parts"] == 2
        assert final["partial"] and second not in final["coverage"]
        assert final["gaps"] == [{"chapter_key": second, "part_no": 1, "status": "cancelled"}]
    else:
        assert a.calls == [1, 2, 2, 3] and final["completed_parts"] == 3
        assert not final["partial"]
    assert m.ModelCall.objects.filter(status="uncertain").get().id == call.id
    assert m.ModelCall.objects.count() == len(a.calls)


def test_skip_also_confirms_other_previously_sent_parts(model, monkeypatch):
    path = submit(model, BOOK)

    def reply(conn, profile, prompt, delta):
        chapter = json.loads(prompt.messages[1]["content"])["chapter"]
        model.calls.append(chapter)
        if len(model.calls) == 1:
            return "[]", {"prompt_tokens": 10, "completion_tokens": 2}
        if chapter == 2:
            raise TimeoutError
        return RESULT, {}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick()
    snapshot = model.call("GET", path)
    first_key, second_key, _ = [ch["chapter_key"] for ch in snapshot["chapters"]]
    (repeat,) = snapshot["recovery"]["repeat_parts"]
    assert (repeat["chapter_key"], repeat["part_no"]) == (first_key, 1)
    assert repeat["call"]["call_id"] == str(m.ModelCall.objects.get(input_tokens=10).call_id)
    assert [p["chapter_key"] for p in snapshot["recovery"]["parts"]] == [second_key]
    args = decision(snapshot, "skip")
    model.call("POST", path + "/reconcile", args | {"confirmed_repeat_cost": False}, 422)
    args.pop("confirmed_repeat_cost")
    model.call("POST", path + "/reconcile", args, 422)
    args["confirmed_repeat_cost"] = True
    model.call("POST", path + "/reconcile", args | {"review_id": "0" * 64}, 409)
    assert not engine.tick()
    model.call("POST", path + "/reconcile", args)
    before = model.calls[:]
    assert engine.tick() and model.calls == [*before, 1, 3]
    assert model.call("GET", path + "/report")["gaps"] == [
        {"chapter_key": second_key, "part_no": 1, "status": "cancelled"}
    ]


def test_review_rechecks_authorization(model, monkeypatch):
    path = interrupt_second(model, monkeypatch)
    args = decision(model.call("GET", path))
    model.call("PATCH", "/me/preferences", {"external_allowed": False})
    model.call("POST", path + "/reconcile", args, 403)
    model.call("PATCH", "/me/preferences", {"external_allowed": True})
    model.call("POST", path + "/reconcile", args, 409)
    assert not engine.tick() and model.calls == [1, 2]


def test_repeat_cost_survives_lease_expiry_before_sending_next_generation(model, monkeypatch):
    path = submit(model, BOOK)

    def reply(_conn, _profile, prompt, _delta):
        chapter = json.loads(prompt.messages[1]["content"])["chapter"]
        model.calls.append(chapter)
        if chapter == 2:
            raise TimeoutError
        return "[]", {"prompt_tokens": 10}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick()
    first = model.call("GET", path)
    assert len(first["recovery"]["repeat_parts"]) == 1
    model.call("POST", path + "/reconcile", decision(first, "skip"))
    node = engine.claim()
    with actor(SYSTEM):
        change(node, lease_until=engine.now() - timedelta(seconds=1))
    assert not engine.tick()
    later = model.call("GET", path)
    assert later["generation"] == 2 and later["recovery"]["parts"] == []
    assert later["recovery"]["repeat_parts"] == first["recovery"]["repeat_parts"]
    args = decision(later)
    model.call("POST", path + "/reconcile", args | {"confirmed_repeat_cost": False}, 422)
    assert model.calls == [1, 2]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("was_sent", [True, False])
def test_parallel_repeat_cost_uses_part_path_and_excludes_unsent_calls(
    model, monkeypatch, was_sent
):
    path = submit(model, BOOK, parallelism=2)
    barrier = Barrier(2, timeout=5)

    def reply(_conn, _profile, prompt, _delta):
        chapter = json.loads(prompt.messages[1]["content"])["chapter"]
        model.calls.append(chapter)
        barrier.wait()
        if chapter == 2:
            raise TimeoutError
        if not was_sent:
            exc = TimeoutError()
            exc.request_not_sent = True
            raise exc
        return "[]", {"prompt_tokens": 10}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick()
    state = model.call("GET", path)
    first_key, second_key, _ = [ch["chapter_key"] for ch in state["chapters"]]
    assert [p["chapter_key"] for p in state["recovery"]["parts"]] == [second_key]
    assert [p["chapter_key"] for p in state["recovery"]["repeat_parts"]] == (
        [first_key] if was_sent else []
    )
    assert m.ModelCall.objects.filter(is_enabled=False).count() == int(not was_sent)
    args = decision(state, "skip") | {"confirmed_repeat_cost": False}
    model.call("POST", path + "/reconcile", args, 422 if was_sent else 200)
    assert sorted(model.calls) == [1, 2]


def test_reconcile_paused_interruption_then_pause_and_retry(model, monkeypatch):
    path = submit(model, BOOK)
    attempts = []

    def reply(conn, profile, prompt, delta):
        model.calls.append(json.loads(prompt.messages[1]["content"])["chapter"])
        if len(model.calls) == 1:
            model.call("POST", path + "/pause", {"expected_generation": 1})
            paused = model.call("GET", path)
            assert paused["awaiting_response"] and not paused.get("recovery")
            model.call(
                "POST",
                path + "/reconcile",
                {
                    "expected_generation": 1,
                    "decision": "skip",
                    "review_id": "0" * 64,
                },
                409,
            )
            attempts.append("blocked")
            raise TimeoutError
        return ("[]" if len(model.calls) == 2 else RESULT), {}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick()
    state = model.call("GET", path)
    assert attempts == ["blocked"]
    assert not state["awaiting_response"] and state["status"] == "paused"
    model.call("POST", path + "/resume", {"expected_generation": 1}, 409)
    model.call("POST", path + "/reconcile", decision(state, "skip"))
    model.call("POST", path + "/pause", {"expected_generation": 2})
    assert "resume" in model.call("GET", path)["allowed_actions"]
    model.call("POST", path + "/resume", {"expected_generation": 2})
    assert engine.tick() and model.call("GET", path)["status"] == "failed"
    model.call("POST", path + "/retry", {"expected_generation": 3})
    assert engine.tick() and model.calls == [1, 2, 3, 2]
    assert model.call("GET", path + "/report")["completed_parts"] == 2


@pytest.mark.django_db(transaction=True)
def test_parallel_review_scopes_all_unresolved_calls(model, monkeypatch):
    path = submit(model, BOOK, parallelism=2)
    barrier = Barrier(2, timeout=5)

    def reply(conn, profile, prompt, delta):
        i = json.loads(prompt.messages[1]["content"])["chapter"]
        model.calls.append(i)
        if i <= 2:
            barrier.wait()
            raise TimeoutError
        return RESULT, {}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick()
    state = model.call("GET", path)
    parts = state["recovery"]["parts"]
    assert len(parts) == 2
    for row in parts:
        call = m.ModelCall.objects.get(call_id=row["call"]["call_id"])
        assert (
            m.NodeRun.objects.get(pk=call.node_run_id).node_path == f"study/{row['chapter_key']}/1"
        )
    model.call("POST", path + "/reconcile", decision(state, "skip"))
    assert engine.tick() and sorted(model.calls) == [1, 2, 3]
    assert model.call("GET", path + "/report")["completed_parts"] == 1


def test_expired_lease_without_model_call_can_resume(model, monkeypatch):
    path = submit(model)
    node = engine.claim()
    with actor(SYSTEM):
        change(node, lease_until=engine.now() - timedelta(seconds=1))
    assert not engine.tick()
    state = model.call("GET", path)
    assert state["recovery"]["parts"] == [] and not state["recovery"]["can_skip"]
    model.call("POST", path + "/reconcile", decision(state, "skip"), 409)
    model.call("POST", path + "/reconcile", decision(state))
    monkeypatch.setattr(provider, "complete", lambda *args: (RESULT, {}))
    assert engine.tick() and model.call("GET", path)["status"] == "completed"
    assert m.ModelCall.objects.count() == 1


def test_repeat_interruption_needs_fresh_review_and_queue_space(model, monkeypatch):
    path = interrupt_second(model, monkeypatch)
    old = decision(model.call("GET", path))
    url = path + "/reconcile"
    with monkeypatch.context() as limits:
        limits.setattr(engine, "AUTHOR_QUEUE_LIMIT", 0)
        model.call("POST", url, old, 429)
    assert not m.TaskEvent.objects.filter(kind="study_reconciled").exists()
    assert not engine.tick() and decision(model.call("GET", path)) == old
    model.call("POST", url, old)

    def interrupt(*args):
        raise TimeoutError

    monkeypatch.setattr(provider, "complete", interrupt)
    assert engine.tick() and not engine.tick()
    current = model.call("GET", path)
    assert len(current["recovery"]["parts"]) == 1 and current["generation"] == 2
    model.call("POST", url, old | {"expected_generation": 2}, 409)
    model.call("POST", url, decision(current, "skip"))
    monkeypatch.setattr(provider, "complete", lambda *args: (RESULT, {}))
    assert engine.tick() and model.call("GET", path + "/report")["completed_parts"] == 2
    assert m.ModelCall.objects.filter(status="uncertain").count() == 2
    assert m.ModelCall.objects.count() == 4


def test_late_reply_after_lease_recovery_never_fills_skipped_part(model, monkeypatch):
    path = submit(model, BOOK)
    decisions = []

    def reply(conn, profile, prompt, delta):
        model.calls.append(json.loads(prompt.messages[1]["content"])["chapter"])
        if len(model.calls) == 1:
            with actor(SYSTEM):
                change(m.NodeRun.objects.get(), lease_until=engine.now() - timedelta(seconds=1))
            assert not engine.tick()
            state = model.call("GET", path)
            assert state["recovery"]["parts"][0]["call"]["status"] == "running"
            decisions.append(model.call("POST", path + "/reconcile", decision(state, "skip")))
            return '[{"dimension":"文风","claim":"迟到"}]', {"prompt_tokens": 5}
        return RESULT, {}

    monkeypatch.setattr(provider, "complete", reply)
    assert engine.tick() and decisions[0]["generation"] == 2
    assert engine.tick() and model.calls == [1, 2, 3]
    report = model.call("GET", path + "/report")
    assert "迟到" not in str(report) and report["gaps"][0]["status"] == "cancelled"
    assert m.ModelCall.objects.filter(input_tokens=5).count() == 1


def test_old_worker_cannot_dispatch_skipped_parts(model, monkeypatch):
    path = interrupt_second(model, monkeypatch)
    state = model.call("GET", path)
    model.call("POST", path + "/reconcile", decision(state, "skip"))
    # 升级前的进程只核对原有授权字段。
    monkeypatch.setattr(engine, "study_recovery_access", lambda access: access)
    assert not engine.tick() and model.calls == [1, 2]
    assert model.call("GET", path)["status"] == "stale"
