"""全书分析只消费一份冻结逐章报告，模型使用合成响应。"""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections
from django.test import Client

from adapters import provider
from adapters.provider import complete as complete_request
from common.db import SYSTEM, Problem, actor, change, digest, encode
from domains import agents, archive, studies
from domains import models as m
from domains.studies import report_observations
from tests.conftest import Author
from tests.test_study_execution import submit
from tests.test_study_recovery import BOOK as RECOVERY_BOOK
from tests.test_study_recovery import decision, interrupt_second
from worker import engine, whole_book
from worker.whole_book import normalized

BOOK = """第一卷 海
第一章 潮
铜铃沉海。
第二卷 岸
第二章 夜
铜铃归岸。"""


def book(
    a,
    monkeypatch,
    *,
    selected=False,
    omit=False,
    evidence=True,
    clues=True,
    text=BOOK,
    reply=None,
    template=None,
):
    file = SimpleUploadedFile("合成潮声.txt", text.encode())
    study = "/studies/" + a.call("POST", "/studies", {"file": file}, upload=True)["study_id"]
    chapters = a.call("GET", study)["chapters"]
    opts = {"model_profile_id": a.profile}
    if template:
        opts["template_version_id"] = template
    if selected:
        opts |= {
            "scope": "selected",
            "chapter_ids": [c["chapter_key"] for c in chapters[1::2]][: 1 if omit else 2],
        }
    preview = a.call("POST", study + "/preview", opts)
    job = a.call("POST", study + "/runs", {"preview_id": preview["preview_id"]}, 202)

    def chapter(conn, profile, prompt, delta):
        data = json.loads(prompt.messages[1]["content"])
        setup = "沉海" in data["text"]
        return json.dumps(
            [
                {
                    "dimension": "伏笔与回收",
                    "claim": "铜铃线索",
                    "quote": "铜铃" if evidence else "无效引文",
                    "clue": "铜铃" if clues else None,
                    "role": "setup" if setup else "payoff",
                }
            ]
        ), {}

    monkeypatch.setattr(provider, "complete", reply or chapter)
    assert engine.tick()
    return study + "/runs/" + job["run_id"]


def preview(a, path, generation=1, **options):
    return a.call(
        "POST",
        path + "/preview",
        {"source_generation": generation, "model_profile_id": a.profile, **options},
    )


def answer(payload):
    refs = list(dict.fromkeys(ref for row in payload["entries"] for ref in row["references"]))
    ends = list(
        dict.fromkeys(
            ref
            for row in payload["entries"]
            if row.get("clue") == "paired"
            for ref in row["references"]
        )
    )
    return {
        "overview": "铜铃串起两卷。",
        "overview_references": (ends or refs)[:8],
        "findings": [
            {
                "dimension": "伏笔与回收",
                "change": "铜铃归岸。",
                "method": "以同一物件复现。",
                "references": (ends or refs)[:8],
            }
        ],
    }


def model_http(monkeypatch, respond):
    client = httpx.AsyncClient

    class EventStream(httpx.AsyncByteStream):
        def __init__(self, event):
            self.event = event

        async def __aiter__(self):
            yield f"data: {json.dumps(self.event)}\n\n".encode()

    async def serve(req):
        await req.extensions["trace"]("http11.send_request_headers.started", {})
        content = json.loads(req.content)["messages"][1]["content"]
        result = respond(content)
        event = {"choices": [{"delta": {"content": json.dumps(result)}, "finish_reason": "stop"}]}
        return httpx.Response(
            200,
            stream=EventStream(event),
            headers={"content-type": "text/event-stream"},
        )

    monkeypatch.setattr(
        provider.httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(serve), **kw),
    )


@pytest.mark.parametrize("origin", ["live", "legacy", "package", "legacy_package", "old_package"])
def test_model_http_body_excludes_registered_excerpts_and_open_clues(
    model, monkeypatch, django_capture_on_commit_callbacks, origin
):
    clue = "灰蓝陶铃"
    excerpt = "潮湿的渔网搭在桅杆旁。" * 11 + "他把灰蓝陶铃藏进木匣。"
    assert excerpt.index(clue) > 120
    other_excerpt = "潮水漫过石阶。"
    text = f"第一卷 海\n第一章 潮\n{excerpt}\n{other_excerpt}\n第二卷 岸\n第二章 夜\n岸灯复明。"

    custom = model.call("POST", "/study-dimensions", {"name": clue, "question": "观察叙事节奏"})
    template = model.call(
        "POST", "/study-templates", {"title": "合成维度", "dimension_ids": [custom["id"]]}
    )

    def chapter(conn, profile, prompt, delta):
        if excerpt not in json.loads(prompt.messages[1]["content"])["text"]:
            return json.dumps(
                [{"dimension": "文风", "claim": "镜头移向港口", "quote": "岸灯复明。"}]
            ), {}
        return json.dumps(
            [
                {
                    "dimension": "伏笔与回收",
                    "claim": "灰蓝陶铃暗示身世",
                    "exercise": "留意灰蓝陶铃首次出现时机",
                    "quote": excerpt,
                    "clue": "灰蓝陶铃",
                    "role": "setup",
                },
                {
                    "dimension": clue,
                    "claim": f"{excerpt}另有压低音量的动作。",
                    "exercise": other_excerpt,
                    "quote": other_excerpt,
                },
            ]
        ), {}

    with monkeypatch.context() as fixture:
        if origin.startswith("legacy"):
            add = studies.add

            def insert_legacy(record, **values):
                if record == m.StudyReport:
                    values["coverage"].pop("clue_terms")
                return add(record, **values)

            fixture.setattr(studies, "add", insert_legacy)
        source = book(model, fixture, text=text, reply=chapter, template=template["id"])

    local_quote = excerpt
    if origin.endswith("package"):
        with django_capture_on_commit_callbacks(execute=True):
            exported = model.call(
                "POST", "/me/exports", {"include_books": False, "include_study_source": True}
            )
        raw = model.client.get("/api/v1/files/" + exported["file_id"]).content
        if origin == "old_package":
            data = json.loads(raw)
            rows = data["studies"][0]["records"]
            coverage = rows["study_report"][0]["coverage"]
            coverage.pop("clue_terms", None)
            coverage.pop("full_evidence_quotes", None)
            for row in rows["study_evidence"]:
                row["quote"] = row["quote"][:120]
                row["range_end"] = row["range_start"] + len(row["quote"])
                row["checksum"] = digest(row["quote"])
            data.pop("checksum")
            raw = encode(data | {"checksum": digest(data)}).encode()
            local_quote = excerpt[:120]
        with django_capture_on_commit_callbacks(execute=True):
            restore = model.call(
                "POST",
                "/me/restores/preview",
                {"file": SimpleUploadedFile("data.json", raw)},
                upload=True,
            )
            copied = model.call("POST", "/me/restores/" + restore["restore_id"] + "/commit", {})
        study = "/studies/" + copied["studies"][0]
        source = study + "/runs/" + model.call("GET", study + "/runs")["items"][0]["id"]
        local = model.call("GET", source + "/report")
        opened = next(row for row in local["findings"] if row["dimension"] == "伏笔与回收")
        ref = model.call("GET", source + "/evidence/" + opened["evidence_ids"][0])
        assert ref["quote"] == local_quote

    # 继续走真实适配器的请求组装、发前校验和用量流程，只替换 HTTP 传输。
    monkeypatch.setattr(provider, "complete", complete_request)
    payloads = []

    def respond(content):
        payload = json.loads(content)
        payloads.append(payload)
        assert all(term not in content for term in (excerpt, other_excerpt, clue))
        result = answer(payload)
        # 即便下游模型自行返回了已登记片段，后续综合也不会再次发送。
        result["overview"] = excerpt
        result["findings"][0]["change"] = "灰蓝陶铃"
        result["findings"][0]["method"] = other_excerpt
        return result

    model_http(monkeypatch, respond)
    path = source + "/whole-book"
    before = m.ModelCall.objects.count()
    plan = preview(model, path)
    if origin == "old_package":
        assert plan["reason"] == "source_evidence_unverified" and not plan["eligible"]
        assert not plan["preview_id"] and plan["planned_calls"] == 0
        assert model.call("GET", path)["items"] == []
        assert not engine.tick() and m.ModelCall.objects.count() == before and not payloads
        with django_capture_on_commit_callbacks(execute=True):
            exported = model.call(
                "POST", "/me/exports", {"include_books": False, "include_study_source": True}
            )
        raw = model.client.get("/api/v1/files/" + exported["file_id"]).content
        reports = [
            row for st in json.loads(raw)["studies"] for row in st["records"]["study_report"]
        ]
        restored_run = source.split("/runs/")[1]
        coverage = next(row["coverage"] for row in reports if row["run_id"] == restored_run)
        assert "full_evidence_quotes" not in coverage
        return
    job = model.call("POST", path, {"preview_id": plan["preview_id"]}, 202)
    assert not payloads
    assert engine.tick()
    done = model.call("GET", path + "/" + job["task_id"])
    assert done["status"] == "completed" and len(payloads) == plan["planned_calls"] == 3
    assert any(
        entry.get("clue") == "open"
        and entry["clue_role"] == "setup"
        and entry["clue_id"]
        and entry["references"]
        for payload in payloads
        for entry in payload["entries"]
    )
    opened = done["report"]["clues"][0]
    assert opened["status"] == "open" and "灰蓝陶铃" in opened["description"]
    ref = opened["references"][0]
    chapter_report = model.call("GET", source + "/report?chapter_key=" + ref["chapter_key"])
    assert any(
        row["dimension"] == clue and excerpt in row["claim"] for row in chapter_report["findings"]
    )
    assert model.call("GET", source + "/evidence/" + ref["evidence_id"])["quote"] == excerpt


def test_full_analysis_and_explicit_retry(model, monkeypatch):
    a = model
    source = book(a, monkeypatch, selected=True)
    path = source + "/whole-book"
    calls = []

    def response(conn, profile, prompt, delta):
        payload = json.loads(prompt.messages[1]["content"])
        calls.append((payload["stage"], payload["index"]))
        assert not {"text", "quote"} & set(payload)
        assert "铜铃" not in prompt.messages[1]["content"]
        assert "沉海。" not in prompt.messages[1]["content"]
        if len(calls) == 2:
            raise TimeoutError
        return json.dumps(answer(payload), ensure_ascii=False).replace("铜铃", "信物"), {
            "prompt_tokens": 20,
            "completion_tokens": 6,
        }

    monkeypatch.setattr(provider, "complete", response)
    assert a.call("GET", path)["items"] == []
    plan = preview(a, path)
    assert plan["eligible"] and plan["coverage"]["total_chapters"] == 2
    assert plan["pricing"]["basis"] == "unknown" and calls == []
    data = {"preview_id": plan["preview_id"]}
    job = a.call("POST", path, data, 202)
    assert a.call("POST", path, data, 202)["task_id"] == job["task_id"]
    assert (
        a.call("POST", path, {"preview_id": preview(a, path)["preview_id"]}, 202)["task_id"]
        == job["task_id"]
    )
    detail = path + "/" + job["task_id"]
    assert a.call("GET", detail)["status"] == "queued" and calls == []
    other = Author("outside")
    other.call("GET", detail, status=404)
    assert engine.tick() and not engine.tick()
    failed = a.call("GET", detail)
    assert failed["status"] == "uncertain" and failed["progress"]["segments_completed"] == 1, (
        failed["queue_reason"],
        calls,
    )
    review = failed["recovery"]
    retry = {
        "expected_generation": failed["generation"],
        "review_id": review["review_id"],
        "action": "retry",
    }
    a.call("POST", detail + "/actions", retry, 422)
    assert len(calls) == 2
    a.call("POST", detail + "/actions", retry | {"confirmed_repeat_cost": True})
    assert engine.tick() and not engine.tick()
    result = a.call("GET", detail)
    assert result["status"] == "completed" and calls.count(calls[0]) == 1
    report = result["report"]
    inferred = next(x for x in report["findings"] if not x["insufficient"])
    assert len({ref["chapter_key"] for ref in inferred["references"]}) == 2
    clue = next(x for x in report["clues"] if x["status"] == "paired")
    assert "铜铃" in clue["description"]
    assert len({ref["chapter_key"] for ref in clue["references"]}) == 2
    assert result["source_generation"] == 1
    assert m.ModelCall.objects.filter(status="uncertain").count() == 1
    assert m.ModelCall.objects.filter(input_tokens=20).count() == len(calls) - 1
    usage = a.call("GET", "/me/usage?task_id=" + job["task_id"])
    assert usage["calls"] == usage["unknown_amounts"] == len(calls)
    assert usage["input_tokens"] == 20 * (len(calls) - 1)
    for ref in inferred["references"] + clue["references"]:
        chapter = a.call("GET", source + "/report?generation=1&chapter_key=" + ref["chapter_key"])
        assert any(ref["evidence_id"] in f["evidence_ids"] for f in chapter["findings"])
        link = source + "/report/locations/" + ref["evidence_id"] + "?generation="
        loc = a.call("GET", link + "1")
        page = a.call(
            "GET",
            source
            + "/report?generation=1&chapter_key="
            + loc["chapter_key"]
            + "&dimension="
            + loc["dimension"]
            + "&cursor="
            + str(loc["position"])
            + "&limit=1",
        )
        assert page["findings"][0]["id"] == ref["finding_id"]
        assert ref["evidence_id"] in page["findings"][0]["evidence_ids"]
        other.call("GET", link + "1", status=404)
        a.call("GET", link + "2", status=404)

    new = a.call(
        "POST", path, {"preview_id": preview(a, path, new_version=True)["preview_id"]}, 202
    )
    assert new["version"] == 2
    new_path = path + "/" + new["task_id"]
    monkeypatch.setattr(provider, "complete", lambda *args: ("invalid", {}))
    assert engine.tick() and a.call("GET", new_path)["status"] == "failed"
    p = m.ModelProfile.objects.get(pk=a.profile)
    a.call(
        "PATCH",
        f"/connections/{p.connection_id}/profiles/{p.id}",
        {"lock_version": p.lock_version, "settings": {"max_tokens": 3000}},
    )
    assert a.call("GET", detail)["report"] == report
    assert (
        a.call("POST", new_path + "/actions", {"action": "cancel", "expected_generation": 1})[
            "status"
        ]
        == "cancelled"
    )
    a.call("PATCH", "/me/preferences", {"external_allowed": False})
    a.call("GET", detail, status=403)
    a.call("GET", path, status=403)
    a.call("POST", path + "/preview", {"source_generation": 1, "model_profile_id": a.profile}, 403)
    a.call("PATCH", "/me/preferences", {"external_allowed": True})
    a.call("GET", detail, status=409)
    assert a.call("GET", source + "/report")["generation"] == 1
    a.call("DELETE", source.split("/runs/")[0])
    a.call("GET", detail, status=404)
    assert not m.NodeRun.objects.filter(task_id=job["task_id"], output_ref__isnull=False).exists()


@pytest.mark.django_db(transaction=True)
def test_preview_configuration_does_not_change_between_plan_and_signature(
    model, monkeypatch, settings
):
    path = book(model, monkeypatch) + "/whole-book"
    other = Author.__new__(Author)
    other.client = Client(enforce_csrf_checks=True)
    other.call("GET", "/auth/csrf")
    other.call("POST", "/auth/login", {"username": "writer", "password": "Lullomi-demo-2026!"})
    c = m.ModelConnection.objects.get(pk=m.ModelProfile.objects.get(pk=model.profile).connection_id)
    conn_path = f"/connections/{c.id}"
    endpoint = "http://127.0.0.2:8123/v1"
    settings.MODEL_ENDPOINTS += (endpoint,)
    make_plan = whole_book.make_plan
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_backend_pid()")
        preview_pid = cursor.fetchone()[0]

    def edit_in_other_session():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                assert cursor.fetchone()[0] != preview_pid
            other.call("PATCH", conn_path, {"endpoint": endpoint, "lock_version": c.lock_version})
            other.call(
                "POST", conn_path + "/authorize", {"endpoint": endpoint, "endpoint_version": 2}
            )
        finally:
            connections.close_all()

    def change_target(*args, **kwargs):
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(edit_in_other_session).result(timeout=10)
        return make_plan(*args, **kwargs)

    calls = []
    monkeypatch.setattr(provider, "complete", lambda *args: calls.append(args))
    monkeypatch.setattr(whole_book, "make_plan", change_target)
    stale = preview(model, path)
    assert stale["eligible"] and stale["service_host"] == "127.0.0.1"
    assert (
        model.call("POST", path, {"preview_id": stale["preview_id"]}, 409)["code"]
        == "invalid_preview"
    )
    assert not engine.tick() and calls == []
    assert model.call("GET", path)["items"] == []
    monkeypatch.setattr(whole_book, "make_plan", make_plan)
    assert preview(model, path)["service_host"] == "127.0.0.2"


@pytest.mark.parametrize("endpoint", ["http://127.0.0.2:8123/v1", "http://127.0.0.1:8123/v2"])
def test_restored_target_version_reuse_rejects_old_confirmation_and_queue(
    model, monkeypatch, settings, endpoint
):
    path = book(model, monkeypatch) + "/whole-book"
    conn = m.ModelConnection.objects.get(
        pk=m.ModelProfile.objects.get(pk=model.profile).connection_id
    )
    url = f"/connections/{conn.id}"
    # 运行、配置和签名密钥保持不变，仅合成旧备份恢复后重用目标代次的状态。
    stale = preview(model, path)
    settings.MODEL_ENDPOINTS += (endpoint,)
    with actor(SYSTEM):
        change(conn, endpoint=endpoint, authorized_version=None)
    updated = model.call(
        "POST",
        url + "/authorize",
        {"endpoint": endpoint, "endpoint_version": conn.endpoint_version},
    )
    assert updated["authorized_version"] == updated["endpoint_version"] == conn.endpoint_version
    baseline = m.ModelCall.objects.count()
    calls = []
    monkeypatch.setattr(provider, "complete", lambda *args: calls.append(args))
    assert (
        model.call("POST", path, {"preview_id": stale["preview_id"]}, 409)["code"]
        == "invalid_preview"
    )
    assert model.call("GET", path)["items"] == [] and not engine.tick()
    fresh = preview(model, path)
    assert fresh["eligible"] and fresh["planned_calls"] == stale["planned_calls"]
    if endpoint.endswith("/v2"):
        assert fresh["service_host"] == stale["service_host"]
    job = model.call("POST", path, {"preview_id": fresh["preview_id"]}, 202)
    # 派发前恢复到另一地址，即使连接和模型代次相同也不能领取旧任务。
    with actor(SYSTEM):
        conn.refresh_from_db()
        change(conn, endpoint=settings.MODEL_ENDPOINTS[0])
    assert not engine.tick()
    result = model.call("GET", path + "/" + job["task_id"])
    assert (result["status"], result["queue_reason"]) == ("stale", "authorization_changed")
    assert not calls and m.ModelCall.objects.count() == baseline


def test_worker_checks_the_connection_snapshot_used_for_the_actual_send(model, monkeypatch):
    path = book(model, monkeypatch) + "/whole-book"
    job = model.call("POST", path, {"preview_id": preview(model, path)["preview_id"]}, 202)
    root = engine.claim()
    assert root and str(root.task_id) == job["task_id"]
    initial_calls = m.ModelCall.objects.count()
    profile = engine.profile
    invoke = engine.invoke_once
    calls = []

    def with_an_old_connection(*args):
        with monkeypatch.context() as patch:
            # 模拟适配器快照与执行校验读取的当前配置不一致。
            def first_read_only(*key):
                patch.setattr(engine, "profile", profile)
                target, selected = profile(*key)
                target.endpoint += "/other"
                return target, selected

            patch.setattr(engine, "profile", first_read_only)
            return invoke(*args)

    monkeypatch.setattr(engine, "invoke_once", with_an_old_connection)
    monkeypatch.setattr(provider, "complete", lambda *args: calls.append(args))
    assert engine.run_claimed(root)
    result = model.call("GET", path + "/" + job["task_id"])
    assert (result["status"], result["queue_reason"]) == ("stale", "authorization_changed")
    assert not calls and m.ModelCall.objects.count() == initial_calls


def test_complete_coverage_without_citable_evidence_has_no_billable_job(model, monkeypatch):
    path = book(model, monkeypatch, evidence=False) + "/whole-book"
    baseline = m.ModelCall.objects.count()
    plan = preview(model, path)
    assert plan["coverage"]["covered_chapters"] == plan["coverage"]["total_chapters"] == 2
    assert not plan["eligible"] and plan["reason"] == "no_citable_evidence"
    assert plan["preview_id"] is None and plan["planned_calls"] == plan["segment_count"] == 0
    model.call("POST", path, {"preview_id": "invalid"}, 409)
    assert not engine.tick() and m.ModelCall.objects.count() == baseline
    assert model.call("GET", path)["items"] == []


def test_empty_synthesis_is_local_and_running_summary_checks_source(model, monkeypatch):
    path = book(model, monkeypatch, clues=False) + "/whole-book"
    plan = preview(model, path)
    job = model.call("POST", path, {"preview_id": plan["preview_id"]}, 202)
    summary = f"/me/running-tasks?expected_author_id={model.id}"
    assert model.call("GET", summary) == {"items": []}
    node = engine.claim()
    assert node and str(node.task_id) == job["task_id"]
    assert model.call("GET", summary)["items"] == [
        {
            "id": job["task_id"],
            "kind": "study",
            "source_title": "合成潮声",
            "chapter_title": None,
        }
    ]
    other = Author("outside")
    assert other.call("GET", f"/me/running-tasks?expected_author_id={other.id}")["items"] == []
    calls = []

    def empty(conn, profile, prompt, delta):
        calls.append(json.loads(prompt.messages[1]["content"])["stage"])
        return json.dumps({"findings": []}), {}

    monkeypatch.setattr(provider, "complete", empty)
    engine.run_claimed(node)
    detail = model.call("GET", path + "/" + job["task_id"])
    assert detail["status"] == "completed" and all(
        f["insufficient"] for f in detail["report"]["findings"]
    )
    assert calls == ["segment"] * plan["segment_count"]
    assert model.call("GET", "/me/usage?task_id=" + job["task_id"])["calls"] == len(calls)
    assert model.call("GET", summary) == {"items": []}
    with actor(SYSTEM):
        change(m.Task.objects.get(pk=node.task_id), status="running")
        change(m.StudyRun.objects.get(pk=path.split("/")[-2]), is_enabled=False)
    assert model.call("GET", summary) == {"items": []}


def test_partial_selection_cannot_be_called_whole(model, monkeypatch):
    source = book(model, monkeypatch, selected=True, omit=True)
    assert not model.call("GET", source + "/report")["partial"]
    path = source + "/whole-book"
    plan = preview(model, path)
    assert not plan["eligible"] and plan["preview_id"] is None
    assert [g["status"] for g in plan["coverage"]["gaps"]] == ["not_selected"]
    assert model.call("GET", path)["items"] == []


def test_uncertain_and_skipped_parts_block_both_frozen_generations(model, monkeypatch):
    source = interrupt_second(model, monkeypatch)
    path = source + "/whole-book"
    state = model.call("GET", source)
    first = preview(model, path)
    assert not first["eligible"]
    assert [(x["part_no"], x["status"]) for x in first["coverage"]["gaps"]] == [
        (1, "uncertain"),
        (1, "queued"),
    ]
    model.call("POST", source + "/reconcile", decision(state, "skip"))
    assert engine.tick()
    second = preview(model, path, 2)
    assert not second["eligible"] and second["coverage"]["gaps"][0]["status"] == "cancelled"
    assert not preview(model, path, 1)["eligible"]


def test_worker_rechecks_revocation(model, monkeypatch):
    source = book(model, monkeypatch)
    path = source + "/whole-book"
    plan = preview(model, path)
    model.call("PATCH", "/me/preferences", {"external_allowed": False})
    model.call("POST", path, {"preview_id": plan["preview_id"]}, 403)
    model.call("PATCH", "/me/preferences", {"external_allowed": True})
    model.call("POST", path, {"preview_id": plan["preview_id"]}, 409)
    job = model.call("POST", path, {"preview_id": preview(model, path)["preview_id"]}, 202)
    calls = []
    monkeypatch.setattr(provider, "complete", lambda *args: calls.append(args))
    model.call("PATCH", "/me/preferences", {"external_allowed": False})
    assert not engine.tick() and calls == []
    assert m.Task.objects.get(id=job["task_id"]).status == "stale"
    model.call("PATCH", "/me/preferences", {"external_allowed": True})
    assert model.call("GET", path + "/" + job["task_id"])["report"] is None
    assert model.call("GET", source)["status"] == "completed"


def test_source_generation_is_pinned_across_continuation_and_redirectory(model, monkeypatch):
    from domains.studies import snapshot

    source = submit(model, RECOVERY_BOOK)
    reply = '[{"dimension":"文风","claim":"停顿","quote":"潮退"}]'
    monkeypatch.setattr(provider, "complete", lambda *args: (reply, {}))
    assert engine.tick()
    path = source + "/whole-book"
    plan = preview(model, path)
    job = model.call("POST", path, {"preview_id": plan["preview_id"]}, 202)
    # 逐章已经全覆盖，公开操作不允许多跑一轮。直接构造较新代次快照，检查输入锚定。
    with actor(SYSTEM):
        run = m.StudyRun.objects.get(id=source.split("/")[-1])
        task = m.Task.objects.get(id=run.task_id)
        change(task, generation=2)
        newer = snapshot(task)
    study = source.split("/runs/")[0]
    version_id = model.call("GET", study)["version_id"]
    manifest = model.call("GET", study + "/manifest")["chapters"]
    model.call("PUT", study + "/manifest", {"chapters": manifest}, etag='"' + version_id + '"')
    monkeypatch.setattr(
        provider,
        "complete",
        lambda _a, _b, prompt, _c: (
            json.dumps(answer(json.loads(prompt.messages[1]["content"]))),
            {},
        ),
    )
    assert engine.tick()
    result = model.call("GET", path + "/" + job["task_id"])
    assert result["status"] == "completed" and result["source_version_id"] == version_id
    assert result["source_report_id"] == plan["source_report_id"] != str(newer.id)
    ref = result["report"]["overview_references"][0]
    location = source + "/report/locations/" + ref["evidence_id"] + "?generation="
    assert model.call("GET", location + "1")["chapter_key"] == ref["chapter_key"]
    model.call("GET", location + "2", status=404)


def test_thousand_chapters_budget_resume_and_preserve_clues(model, monkeypatch):
    text = "\n".join(f"第{i}章 潮声\n铜铃与木笛。" for i in range(1, 1001))
    file = SimpleUploadedFile("合成千章.txt", text.encode())
    source = "/studies/" + model.call("POST", "/studies", {"file": file}, upload=True)["study_id"]
    plan = model.call("POST", source + "/preview", {"model_profile_id": model.profile})
    job = model.call(
        "POST", source + "/runs", {"preview_id": plan["preview_id"], "confirmed_calls": 1000}, 202
    )
    source += "/runs/" + job["run_id"]

    def chapter(conn, profile, prompt, delta):
        number = json.loads(prompt.messages[1]["content"])["chapter"]
        if number in (1, 1000):
            rows = [
                {
                    "dimension": "伏笔与回收",
                    "claim": "铜铃线索",
                    "quote": "铜铃",
                    "clue": "铜铃",
                    "role": "setup" if number == 1 else "payoff",
                }
            ]
        elif number == 501:
            rows = [
                {
                    "dimension": "伏笔与回收",
                    "claim": "木笛待解",
                    "quote": "木笛",
                    "clue": "木笛",
                    "role": "setup",
                }
            ]
        else:
            rows = [{"dimension": "文风", "claim": "景物描写" * 130, "quote": "铜铃"}]
        return json.dumps(rows), {}

    monkeypatch.setattr(provider, "complete", chapter)
    assert engine.tick()
    profile = m.ModelProfile.objects.get(id=model.profile)
    model.call(
        "PATCH",
        f"/connections/{profile.connection_id}/profiles/{profile.id}",
        {
            "lock_version": profile.lock_version,
            "settings": {"context_window": 18000, "max_tokens": 3000},
        },
    )
    path = source + "/whole-book"
    plan = preview(model, path)
    assert plan["eligible"] and plan["coverage"]["total_chapters"] == 1000
    assert plan["segment_count"] >= 20 and plan["planned_calls"] > plan["segment_count"] + 1
    calls = Counter()

    def synthesis(conn, profile, prompt, delta):
        payload = json.loads(prompt.messages[1]["content"])
        key = payload["stage"], payload["index"]
        calls[key] += 1
        assert provider.context_size(conn.protocol, profile, prompt) <= 15_000
        assert not prompt.tools and not prompt.allow_native_search
        assert all("text" not in entry and "quote" not in entry for entry in payload["entries"])
        if key == ("synthesis", "1/2") and calls[key] == 1:
            raise TimeoutError
        return json.dumps(answer(payload)), {}

    monkeypatch.setattr(provider, "complete", synthesis)
    job = model.call("POST", path, {"preview_id": plan["preview_id"]}, 202)
    path += "/" + job["task_id"]
    assert engine.tick() and not engine.tick()
    broken = model.call("GET", path)
    assert broken["status"] == "uncertain" and broken["progress"]["phase"] == "synthesis"
    assert broken["progress"]["segments_completed"] == plan["segment_count"]
    assert broken["progress"]["synthesis_completed"] == 1
    model.call(
        "POST",
        path + "/actions",
        {
            "expected_generation": 1,
            "action": "retry",
            "review_id": broken["recovery"]["review_id"],
            "confirmed_repeat_cost": True,
        },
    )
    wall_clock = engine.now
    started = simulated = wall_clock() + timedelta(seconds=1)
    checkpoint = whole_book.checkpoint

    def slow_checkpoint(root, cache, heartbeat, stage, index, entries, limit, redact):
        nonlocal simulated
        if f"study/whole/{stage}" in cache:
            simulated += timedelta(seconds=10)
        return checkpoint(root, cache, heartbeat, stage, index, entries, limit, redact)

    monkeypatch.setattr(engine, "now", lambda: simulated)
    monkeypatch.setattr(whole_book, "checkpoint", slow_checkpoint)
    assert engine.tick()
    assert simulated - started > timedelta(minutes=3)
    done = model.call("GET", path)
    assert done["status"] == "completed" and len(calls) == plan["planned_calls"]
    assert calls.pop(("synthesis", "1/2")) == 2 and set(calls.values()) == {1}
    paired, opened = done["report"]["clues"]
    assert paired["status"] == "paired" and [ref["ordinal"] for ref in paired["references"]] == [
        1,
        1000,
    ]
    assert opened["status"] == "open" and opened["references"][0]["ordinal"] == 501
    assert {1, 1000} <= {ref["ordinal"] for ref in done["report"]["overview_references"]}


def test_mixed_valid_and_foreign_references_do_not_publish_a_claim():
    payload = {"entries": [{"references": ["valid"]}]}
    output = answer(payload)
    output["findings"][0]["references"].append("foreign")
    output["overview_references"].append("foreign")
    result = normalized(json.dumps(output), payload["entries"])
    assert result == {"overview": None, "overview_references": [], "findings": []}


def test_redaction_removes_overlapping_terms_and_rechecks_the_placeholder():
    redact = whole_book.Redactor({"灰蓝陶铃", "陶铃在木匣", "潮水漫过石阶。", "匣边"})
    assert redact("找到灰蓝陶铃在木匣边线索，潮水漫过石阶。") == "找到[引文省略]线索，[引文省略]"
    assert whole_book.Redactor({"引"})("在此引用") is None


@pytest.mark.parametrize(
    "target",
    [
        {"endpoint": "http://127.0.0.2:8123/v1"},
        {"endpoint": "http://127.0.0.1:8123/v2"},
        {"protocol": "opencode_go"},
    ],
)
def test_execution_authorization_binds_the_full_model_target(monkeypatch, target):
    class PreferenceQuery:
        def first(self):
            return SimpleNamespace(lock_version=6)

    monkeypatch.setattr(engine, "active", lambda *args, **kw: PreferenceQuery())
    uid = uuid4()
    conn = {
        "id": uuid4(),
        "protocol": "openai_compatible",
        "endpoint": "http://127.0.0.1:8123/v1",
        "endpoint_version": 2,
        "authorized_version": 2,
    }
    original = SimpleNamespace(**conn)
    restored = SimpleNamespace(**(conn | target))
    profile = SimpleNamespace(id=uuid4(), lock_version=3)
    refs = {"whole_book": "whole-book-v1"}
    assert engine.profile_access(uid, None, refs, original, profile) != engine.profile_access(
        uid, None, refs, restored, profile
    )


@pytest.mark.parametrize("source", ["live", "legacy", "package", "old_package"])
def test_outbound_model_inputs_redact_using_the_complete_source(monkeypatch, settings, source):
    clue = "灰蓝陶铃"
    excerpt = "潮湿的渔网搭在桅杆旁。" * 11 + "他把灰蓝陶铃藏进木匣。"
    other_excerpt = "潮水漫过石阶。"
    chapter = {"chapter_key": str(uuid4()), "ordinal": 1, "title": clue, "volume": {"title": clue}}
    rows = [
        {"id": uuid4(), "dimension": "伏笔与回收", "claim": clue + whole_book.OPEN_LABEL},
        {"id": uuid4(), "dimension": clue, "claim": excerpt + "这里交代伏笔。"},
    ]
    evidence = [
        {
            "id": uuid4(),
            "finding_id": row["id"],
            "chapter_key": chapter["chapter_key"],
            "quote": quote[:120] if source == "old_package" else quote,
        }
        for row, quote in zip(rows, (excerpt, other_excerpt), strict=True)
    ]

    class Rows:
        def __init__(self, values):
            self.rows = values

        def order_by(self, *args):
            return self

        def filter(self, **kw):
            return Rows([row for row in self.rows if all(row[k] == v for k, v in kw.items())])

        def values(self, *keys):
            return Rows([{key: row[key] for key in keys} for row in self.rows])

        def iterator(self, **kw):
            return iter(self.rows)

        def exists(self):
            return bool(self.rows)

    records = {
        m.StudyFinding: Rows(
            [row | {"exercise": other_excerpt, "kind": "inference"} for row in rows]
        ),
        m.StudyEvidence: Rows(evidence),
        m.Task: Rows([{}] if source.endswith("package") else []),
    }
    monkeypatch.setattr(whole_book, "active", lambda record, **kw: records[record])
    run = SimpleNamespace(
        owner_id=uuid4(), study_id=uuid4(), version_id=uuid4(), id=uuid4(), task_id=uuid4()
    )
    coverage = {"clue_terms": [clue]} if source in ("live", "package") else {}
    if source == "package":
        coverage["full_evidence_quotes"] = True
    frozen = SimpleNamespace(id=uuid4(), coverage=coverage)
    endpoint = "http://127.0.0.1:18647/v1"
    settings.MODEL_ENDPOINTS = (endpoint,)
    conn = SimpleNamespace(protocol="openai_compatible", endpoint=endpoint, secret_ref=None)
    profile = SimpleNamespace(model_name="fixture")

    def plan():
        return whole_book.make_plan(
            run, frozen, {chapter["chapter_key"]: chapter}, conn.protocol, profile
        )

    if source == "old_package":
        with pytest.raises(Problem, match="source_evidence_unverified"):
            plan()
        return
    segments, budget, count, (_, clues, redact) = plan()
    assert count == 2 and clues[0]["description"].startswith(clue)
    stages = []

    def respond(content):
        assert all(term not in content for term in (clue, excerpt, other_excerpt))
        payload = json.loads(content)
        stages.append(payload["stage"])
        result = answer(payload)
        result["overview"] = excerpt
        result["findings"][0]["change"] = clue
        return result

    model_http(monkeypatch, respond)

    def delta(_):
        pass

    send_checks = []
    delta.before_send = lambda: send_checks.append(True)
    entries = segments[0]
    raw, _ = complete_request(conn, profile, whole_book.request("segment", "1", entries), delta)
    result = normalized(raw, entries)
    entries = whole_book.compact(result, entries, budget // 4, redact)
    complete_request(conn, profile, whole_book.request("synthesis", "1/1", entries), delta)
    assert stages == ["segment", "synthesis"] and send_checks == [True, True]


@pytest.mark.parametrize("mode", ["default", "with_source", "archived_full", "archived_truncated"])
def test_personal_package_preserves_study_evidence_only_with_source(monkeypatch, mode):
    clue = "灰蓝陶铃"
    text = "潮湿的渔网搭在桅杆旁。" * 11 + "他把灰蓝陶铃藏进木匣。"
    archived = mode.startswith("archived")
    truncated = mode == "archived_truncated"
    include = mode != "default"
    quote = text[:120] if truncated else text
    uid, study, chapter, version, run, task, report, finding, file = (uuid4() for _ in range(9))
    coverage = {"chapters": [str(chapter)], "completed_parts": 1, "gaps": []}
    if not truncated:
        coverage["clue_terms"] = [clue]
    if mode == "archived_full":
        coverage["full_evidence_quotes"] = True
    rows = {
        m.Study: [{"id": study, "title": "合成潮声"}],
        m.Task: [{"id": task}] if archived else [],
        m.StudyVersion: [
            {
                "id": version,
                "version": 1,
                "file_id": file,
                "manifest_hash": digest(text),
                "source_status": "available",
            }
        ],
        m.StudyChapter: [
            {
                "id": uuid4(),
                "version_id": version,
                "chapter_key": chapter,
                "ordinal": 1,
                "title": "潮",
                "text_ref": text,
                "checksum": digest(text),
            }
        ],
        m.StudyRun: [
            {
                "id": run,
                "task_id": task,
                "version_id": version,
                "scope": "all",
                "dimensions": ["伏笔与回收"],
                "config_hash": digest("synthetic"),
            }
        ],
        m.StudyReport: [
            {
                "id": report,
                "version_id": version,
                "run_id": run,
                "generation": 1,
                "coverage": coverage,
                "summary": "合成报告",
            }
        ],
        m.StudyFinding: [
            {
                "id": finding,
                "version_id": version,
                "run_id": run,
                "report_id": report,
                "dimension": "伏笔与回收",
                "kind": "inference",
                "claim": clue,
                "exercise": None,
            }
        ],
        m.StudyEvidence: [
            {
                "id": uuid4(),
                "version_id": version,
                "run_id": run,
                "finding_id": finding,
                "chapter_key": chapter,
                "part_no": 1,
                "paragraph_id": uuid4(),
                "range_start": 0,
                "range_end": len(quote),
                "quote": quote,
                "checksum": digest(quote),
            }
        ],
    }

    class Rows(list):
        def __iter__(self):
            return (SimpleNamespace(**row) for row in super().__iter__())

        def order_by(self, *args, **kw):
            return self

        exclude = filter = none = order_by

        def values(self, *keys):
            return [{key: getattr(row, key) for key in keys} for row in self]

        def values_list(self, key, *, flat):
            assert flat
            return [getattr(row, key) for row in self]

    def active(record, **where):
        if record == m.StudyRun and "task_id__in" in where and not where["task_id__in"]:
            return Rows()
        return Rows(rows.get(record, []))

    attachment = text.encode()
    monkeypatch.setattr(archive, "active", active)
    monkeypatch.setattr(agents, "available_versions", lambda _: Rows())
    monkeypatch.setattr(archive, "read", lambda _: attachment)
    monkeypatch.setattr(
        archive,
        "one",
        lambda *args, **kwargs: SimpleNamespace(
            checksum=sha256(attachment).hexdigest(), media_type="text/plain; charset=utf-8"
        ),
    )
    monkeypatch.setattr(archive, "policy", lambda: SimpleNamespace(upload_bytes=100_000))
    package = archive.verify(archive.pack(uid, include=include, include_books=False))
    inserted = {}

    def insert(record, **values):
        inserted[record] = values
        return SimpleNamespace(id=values.get("id", uuid4()))

    monkeypatch.setattr(archive, "add", insert)
    monkeypatch.setattr(archive, "store", lambda *args: SimpleNamespace(id=uuid4()))
    archive.install(uid, package)
    restored = inserted[m.StudyEvidence]
    expected = quote if include else quote[:120]
    assert (restored["quote"], restored["range_end"], restored["checksum"]) == (
        expected,
        len(expected),
        digest(expected),
    )
    restored_coverage = inserted[m.StudyReport]["coverage"]
    assert restored_coverage["chapters"] == [str(inserted[m.StudyChapter]["chapter_key"])]
    assert restored["chapter_key"] == inserted[m.StudyChapter]["chapter_key"]
    full = include and not truncated
    assert restored_coverage.get("full_evidence_quotes") is (True if full else None)
    assert restored_coverage.get("clue_terms") == ([clue] if full else None)
    assert bool(package.files) == include


def test_unpaired_setup_is_frozen_without_rewriting_the_local_claim():
    rows = [
        {
            "dimension": "伏笔与回收",
            "claim": "灰蓝陶铃暗示身世",
            "exercise": "留意灰蓝陶铃首次出现时机",
            "quote": "他把灰蓝陶铃藏进木匣。",
            "clue": "灰蓝陶铃",
            "role": "setup",
        },
        {
            "dimension": "文风",
            "claim": "他把灰蓝陶铃藏进木匣。这里放慢节奏。",
            "quote": "潮水漫过石阶。",
        },
    ]
    chapter = SimpleNamespace(ordinal=1, text_ref="\n".join(row["quote"] for row in rows))
    item = SimpleNamespace(
        status="completed",
        chapter_key=uuid4(),
        part_no=1,
        result_ref=json.dumps(rows),
    )
    observations, terms = report_observations([(item, chapter, 0, chapter.text_ref)])
    assert terms == ["灰蓝陶铃"]
    setup, style = observations
    assert setup[0]["claim"] == rows[0]["claim"] + whole_book.OPEN_LABEL
    assert setup[1][0]["quote"] == rows[0]["quote"]
    redact = whole_book.Redactor(terms + [ref["quote"] for _, refs in observations for ref in refs])
    assert redact(setup[0]["exercise"]) == "留意[引文省略]首次出现时机"
    assert redact(style[0]["claim"]) == "[引文省略]这里放慢节奏。"


def test_synthesis_redacts_echoed_excerpts_without_losing_clue_references(monkeypatch, settings):
    redact = whole_book.Redactor({"灰蓝陶铃", "潮水漫过石阶。"})
    entry = {
        "dimension": "伏笔与回收",
        "clue": "open",
        "clue_id": "clue-1",
        "clue_role": "setup",
        "references": ["setup-1"],
    }
    output = {
        "overview": "潮水漫过石阶。作者延迟交代原因。",
        "overview_references": ["setup-1"],
        "findings": [
            {
                "dimension": "伏笔与回收",
                "change": "灰蓝陶铃留下悬念",
                "method": "潮水漫过石阶。",
                "references": ["setup-1"],
            }
        ],
    }
    entries = whole_book.compact(output, [entry], 4000, redact)

    def respond(content):
        assert "灰蓝陶铃" not in content and "潮水漫过石阶。" not in content
        assert "留下悬念" in content and "作者延迟交代原因" in content
        assert entry in json.loads(content)["entries"]
        return output

    endpoint = "http://127.0.0.1:18647/v1"
    settings.MODEL_ENDPOINTS = (endpoint,)
    model_http(monkeypatch, respond)
    conn = SimpleNamespace(protocol="openai_compatible", endpoint=endpoint, secret_ref=None)
    profile = SimpleNamespace(model_name="fixture")
    checks = []

    def delta(_):
        pass

    delta.before_send = lambda: checks.append(True)
    raw, _ = complete_request(conn, profile, whole_book.request("synthesis", "1/1", entries), delta)
    assert checks == [True] and json.loads(raw) == output


def test_budget_truncation_does_not_create_a_registered_excerpt():
    entry = {"change": "天气" * 60 + "转晴", "references": ["weather-1"]}
    redact = whole_book.Redactor({"天气…"})
    entry["change"] = redact(entry["change"])
    short, _ = whole_book.shrink(
        entry, whole_book.entry_size(entry | {"change": "天气" * 12 + "…"})
    )
    assert short["change"] == "天气" * 12
