"""拆书长稿回归。只用合成正文和本机模拟模型。"""

from time import perf_counter

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection

from adapters.provider import complete as original_provider_complete
from domains import models as m


def measure(label, call):
    statements = []

    def capture(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture):
        start = perf_counter()
        value = call()
    print(label, len(statements), "SQL", round((perf_counter() - start) * 1000), "ms")
    return value, statements


def test_long_study_pipeline(model):
    a = model
    line = ("海边有一座灯塔。“灯亮了。”" * 8)[:99]
    body = "\n".join([line] * 30)
    text = "\n".join(f"第{i + 1}章 同名\n{body}" for i in range(1369))
    file = SimpleUploadedFile("合成.txt", text.encode())
    doc, upload = measure("upload", lambda: a.call("POST", "/studies", {"file": file}, upload=True))
    path = "/studies/" + doc["study_id"]
    directory, detail = measure("detail", lambda: a.call("GET", path))
    preview, _ = measure(
        "preview", lambda: a.call("POST", path + "/preview", {"model_profile_id": a.profile})
    )
    args = {"preview_id": preview["preview_id"], "confirmed_calls": 1369}
    started, start = measure(
        "enqueue", lambda: a.call("POST", path + "/runs", args, 202, key="perf")
    )
    assert len(directory["chapters"]) == preview["part_count"] == preview["estimated_calls"] == 1369
    assert a.call("POST", path + "/runs", args, 202, key="perf") == started
    assert m.StudyItem.objects.filter(created_by=a.id).count() == 1369
    assert not a.calls and len(upload) < 60 and len(start) < 90
    assert all("text_ref" not in sql.partition(" FROM ")[0] for sql in detail + start)


def test_order_and_export(model, monkeypatch):
    from adapters import provider
    from common.db import encode
    from tests.test_study_execution import submit
    from worker.engine import tick

    path = submit(model, "第一章 海\n潮退。\n第二章 夜\n潮退。")
    claims = [{"dimension": "文风", "claim": f"第{i}项", "quote": "潮退"} for i in range(75)]
    monkeypatch.setattr(provider, "complete", lambda *args: (encode(claims), {}))
    assert tick()
    report = model.call("GET", path + "/report")
    assert [x["claim"] for x in report["findings"]] == [x["claim"] for x in claims] * 2
    exported, queries = measure("export", lambda: model.call("POST", path + "/exports", {}))
    assert (
        model.client.get("/api/v1/files/" + exported["file_id"]).content.decode().count("> 潮退")
        == 150
    )
    assert len(queries) < 55


def test_background_import_ownership_and_replay(author):
    from tests.conftest import Author
    from worker.engine import tick

    def send(text, status=202):
        file = SimpleUploadedFile("潮.txt", text.encode("gb18030"))
        return author.call(
            "POST",
            "/study-imports?encoding=gb18030",
            {"file": file},
            status,
            key="stage",
            upload=True,
        )

    source = "序章\r\n潮水。\n第一章 同名\n海浪。"
    job = send(source)
    assert send(source) == job
    send("其他", 409)
    path = "/studies/" + job["study_id"]
    assert author.call("GET", path + "/import")["status"] == "queued"
    Author("other").call("GET", path + "/import", status=404)
    author.call("GET", path, status=409)
    assert tick()
    assert author.call("GET", path + "/import")["status"] == "completed"
    detail = author.call("GET", path)
    assert len(detail["chapters"]) == 2
    assert not m.Notification.objects.filter(task_id=job["task_id"]).exists()
    url = path + "/manifest?version_id=" + detail["version_id"]
    assert author.call("GET", url + "&start=1&limit=2") == {
        "version_id": detail["version_id"],
        "chapters": [],
        "lines": ["潮水。", "第一章 同名"],
    }
    author.call("GET", path + "/manifest?limit=0&version_id=" + job["study_id"], status=412)
    assert not m.ModelCall.objects.exists() and not tick()
    assert author.call("GET", path + "/manifest?start=1&limit=1")["lines"] == ["潮水。"]
    author.call("DELETE", path)
    author.call("GET", path + "/import", status=404)
    assert not m.FileObject.objects.filter(is_deleted=False).exists()


def test_background_failure_and_cancellation(author):
    from worker.engine import tick

    for cancel in (True, False):
        job = author.call(
            "POST",
            "/study-imports",
            {"file": SimpleUploadedFile("潮.txt", b"\xff")},
            202,
            upload=True,
        )
        path = "/studies/" + job["study_id"]
        if cancel:
            author.call("DELETE", path)
            assert not tick()
        else:
            assert tick()
            result = author.call("GET", path + "/import")
            assert result["status"] == "failed" and result["reason"] == "invalid_encoding"
        assert not m.FileObject.objects.filter(is_deleted=False).exists()
        assert not m.StudyChapter.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("requested", "lanes"), [(2, 2), (3, 3), (5, 4), (5, 5)])
def test_parallel_study_refills_while_first_part_is_running(
    model, monkeypatch, settings, requested, lanes
):
    import json
    from threading import Barrier, Event, Lock

    from adapters import provider
    from common.db import SYSTEM, actor, change, encode, one
    from tests.test_study_execution import submit
    from worker.engine import tick

    settings.STUDY_PARALLELISM = 5
    with actor(SYSTEM):
        change(one(m.SitePolicy), worker_limit=lanes)
    count = lanes + 2
    path = submit(
        model, "\n".join(f"第{i}章 潮\n潮退。" for i in range(1, count + 1)), parallelism=requested
    )
    first_wave = Barrier(lanes, timeout=5)
    last_started = Event()
    lock = Lock()
    calls = []
    current = peak = 0
    refilled = False

    def reply(conn, p, prompt, delta):
        nonlocal current, peak, refilled
        chapter = json.loads(prompt.messages[1]["content"])["chapter"]
        with lock:
            calls.append(chapter)
            current += 1
            peak = max(peak, current)
        try:
            if chapter <= lanes:
                first_wave.wait()
            if chapter == 1:
                refilled = last_started.wait(timeout=5)
            if chapter == count:
                last_started.set()
            return encode([{"dimension": "文风", "claim": str(chapter), "quote": "潮退"}]), {}
        finally:
            with lock:
                current -= 1

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    assert refilled, "首片仍在运行时，其他路应继续领取待处理分片"
    assert peak == lanes and sorted(calls) == list(range(1, count + 1))
    assert m.ModelCall.objects.filter(status="completed").count() == count
    assert model.call("GET", path)["status"] == "completed"
    assert [row["claim"] for row in model.call("GET", path + "/report")["findings"]] == [
        str(i) for i in range(1, count + 1)
    ]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("outcome", ["success", "pause", "cancel", "timeout", "revoke", "gap"])
def test_parallel_study(model, monkeypatch, outcome):
    import json
    from threading import Barrier

    from adapters import provider
    from common.db import encode
    from tests.test_study_execution import submit
    from worker.engine import tick

    path = submit(model, "\n".join(f"第{i}章 潮\n潮退。" for i in range(1, 5)), parallelism=2)
    barrier = Barrier(2, timeout=5)
    first_finished = signal_part_exit(monkeypatch, 1)
    calls = []

    def reply(conn, p, prompt, delta):
        i = json.loads(prompt.messages[1]["content"])["chapter"]
        calls.append(i)
        delta("灯" * i)
        if i in (1, 2):
            barrier.wait()
            if i == 1:
                if outcome == "timeout":
                    raise TimeoutError
                if outcome in ("pause", "cancel"):
                    model.call("POST", path + "/" + outcome, {"expected_generation": 1})
                if outcome == "revoke":
                    model.call("PATCH", "/me/preferences", {"external_allowed": False})
                if outcome == "gap":
                    return "[]", {}
            else:
                assert first_finished.wait(timeout=5)
        return encode([{"dimension": "文风", "claim": str(i), "quote": "潮退"}]), {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    state = model.call("GET", path)
    assert (
        state["status"]
        == {
            "success": "completed",
            "pause": "paused",
            "cancel": "cancelled",
            "timeout": "uncertain",
            "revoke": "stale",
            "gap": "failed",
        }[outcome]
    )
    assert sorted(calls) == ([1, 2, 3, 4] if outcome in ("success", "gap") else [1, 2])
    assert m.ModelCall.objects.count() == len(calls)
    frames = [
        json.loads(x)
        for x in m.TaskEvent.objects.filter(kind="study_part_receiving").values_list(
            "payload_ref", flat=True
        )
    ]
    assert len(frames) == len(calls)
    for event in frames:
        assert state["chapters"][event["characters"] - 1]["chapter_key"] == event["chapter_key"]
    if outcome == "success":
        assert [f["claim"] for f in model.call("GET", path + "/report")["findings"]] == [
            "1",
            "2",
            "3",
            "4",
        ]
    elif outcome == "timeout":
        assert state["allowed_actions"] == ["reconcile", "cancel"] and not tick()
    elif outcome == "gap":
        report = model.call("GET", path + "/report")
        assert report["completed_parts"] == 3 and state["queue_reason"] == "study_no_findings"
    else:
        assert not m.StudyReport.objects.exists()


def test_report_pages_and_excerpt(model, monkeypatch):
    from adapters import provider
    from common.db import encode
    from tests.test_study_execution import submit
    from worker.engine import tick

    path = submit(model, "第一章 海\n" + "🌊" * 1600 + "潮退。" + "雨" * 1600)
    claims = [{"dimension": "文风", "claim": str(i), "quote": "潮退"} for i in range(7)]
    monkeypatch.setattr(provider, "complete", lambda *args: (encode(claims), {}))
    assert tick()
    overview = model.call("GET", path + "/report?overview=true")
    assert len(overview["findings"]) == 1 and overview["dimension_counts"] == {"文风": 7}
    page = model.call("GET", path + "/report?dimension=文风&cursor=3&limit=3")
    assert [r["claim"] for r in page["findings"]] == ["3", "4", "5"]
    hit = path + "/evidence/" + page["findings"][0]["evidence_ids"][0]
    short = model.call("GET", hit + "?context=30")
    assert short["text_offset"] == 1570 and short["range_start"] == 1600
    assert len(short["text"]) == 62 and short["text"][30:32] == "潮退"
    assert len(model.call("GET", hit)["text"]) == 3203
    model.call("GET", path + "/report?dimension=未知", status=422)


def test_disable_author_discards_pending_study(author):
    from common.db import SYSTEM, actor, change, one
    from tests.conftest import Author

    admin = Author("manager")
    with actor(SYSTEM):
        change(one(m.Account, pk=admin.id), is_staff=True)
    job = author.call(
        "POST",
        "/study-imports",
        {"file": SimpleUploadedFile("test.txt", b"study")},
        202,
        upload=True,
    )
    admin.call("PATCH", "/admin/authors/" + author.id, {"enabled": False})
    assert one(m.Study, id=job["study_id"]).status == "import_failed"
    assert not m.FileObject.objects.filter(is_deleted=False, owner_id=author.id).exists()


@pytest.mark.django_db(transaction=True)
def test_disable_author_during_import_progress(author, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import DatabaseError, connections

    from common.db import SYSTEM, actor, change, one
    from tests.conftest import Author
    from worker import engine

    admin = Author("manager")
    with actor(SYSTEM):
        change(one(m.Account, pk=admin.id), is_staff=True)
    job = author.call(
        "POST",
        "/study-imports",
        {"file": SimpleUploadedFile("合成.txt", b"test")},
        202,
        upload=True,
    )
    task_locked = Event()
    author_locked = Event()
    original_event = engine.event
    errors = []

    def event(task, kind, body=None):
        if kind == "study_import_progress" and body["stage"] == "extract":
            task_locked.set()
            assert author_locked.wait(timeout=5)
        try:
            return original_event(task, kind, body)
        except DatabaseError as exc:
            errors.append(exc.__cause__.sqlstate)
            raise

    def disable():
        def capture(execute, sql, params, many, context):
            if 'UPDATE "task" SET' in sql:
                author_locked.set()
            return execute(sql, params, many, context)

        assert task_locked.wait(timeout=5)
        with connection.execute_wrapper(capture):
            return admin.call("PATCH", "/admin/authors/" + author.id, {"enabled": False})

    def in_thread(fn):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '8s'")
            return fn()
        finally:
            connections.close_all()

    monkeypatch.setattr(engine, "event", event)
    with ThreadPoolExecutor(2) as pool:
        importing = pool.submit(in_thread, engine.tick)
        disabling = pool.submit(in_thread, disable)
        assert importing.result(timeout=12)
        assert disabling.result(timeout=12)["is_enabled"] is False
    assert not errors
    assert one(m.Study, id=job["study_id"]).status == "import_failed"
    assert one(m.Task, id=job["task_id"]).status == "cancelled"
    assert not m.FileObject.objects.filter(is_deleted=False, owner_id=author.id).exists()
    assert not m.StudyChapter.objects.exists() and not m.ModelCall.objects.exists()


@pytest.fixture
def study_http(monkeypatch):
    """复用真实模型适配器，只把目标改到记录请求章序的本机服务。"""
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    import httpx

    from adapters import provider

    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            chapter = json.loads(data["messages"][-1]["content"])["chapter"]
            received.append(chapter)
            status, content = server.reply(chapter)
            if status is None:
                return  # 已收到完整请求，直接断开，不返回响应头。
            body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.received = received
        server.reply = lambda chapter: (200, '[{"dimension":"文风","claim":"短句","quote":"潮退"}]')
        url = httpx.URL(f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
        monkeypatch.setattr(
            provider, "address", lambda *a, **k: (url, url.netloc.decode(), url.host)
        )
        monkeypatch.setattr(provider, "complete", original_provider_complete)
        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def check_study_usage(model, path, count):
    task_id = model.call("GET", path)["task_id"]
    for query in ("", "?group_by=task&task_id=" + task_id):
        usage = model.call("GET", "/me/usage" + query)
        assert usage["calls"] == usage["unknown_amounts"] == count
        if query:
            assert [group["calls"] for group in usage["groups"]] == ([count] if count else [])


@pytest.mark.django_db(transaction=True)
def test_parallel_stop_blocks_registered_request_before_wire(model, monkeypatch, study_http):
    import json
    from threading import Event

    from adapters import provider
    from tests.test_study_execution import submit
    from worker.engine import tick

    registered = Event()
    failed = signal_part_exit(monkeypatch, 1)
    request = provider._request

    def build(protocol, profile, prompt):
        if json.loads(prompt.messages[-1]["content"])["chapter"] == 2:
            registered.set()
            assert failed.wait(timeout=5)
        return request(protocol, profile, prompt)

    def reply(chapter):
        if chapter == 1 and not registered.wait(timeout=5):
            return 500, ""
        return 200, "错误格式"

    study_http.reply = reply
    path = submit(model, "第一章 海\n潮退。\n第二章 岸\n潮退。\n第三章 晨\n潮退。", parallelism=2)
    monkeypatch.setattr(provider, "_request", build)
    assert tick()
    assert registered.is_set() and study_http.received == [1]
    state = model.call("GET", path)
    assert state["status"] == "failed" and state["queue_reason"] == "invalid_study_response"
    check_study_usage(model, path, 1)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("lanes", [1, 2])
@pytest.mark.parametrize("action", ["pause", "cancel", "revoke", "reauthorize", "lease", "normal"])
def test_study_rechecks_access_after_connect(model, monkeypatch, study_http, action, lanes):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from threading import Barrier, Event

    import httpx
    from django.db import connections

    from common.db import SYSTEM, actor
    from tests.test_study_execution import submit
    from worker import engine

    chapters = list(range(1, lanes + 1))
    path = submit(model, "\n".join(f"第{i}章 海\n潮退。" for i in chapters), parallelism=lanes)
    connected, release = Barrier(lanes + 1, timeout=8), Event()
    send = httpx.AsyncHTTPTransport.handle_async_request

    async def intercept(transport, request):
        trace = request.extensions["trace"]

        async def hold(name, info):
            if name == "connection.connect_tcp.complete" and not release.is_set():
                connected.wait()
                assert release.wait(timeout=8)
            await trace(name, info)

        request.extensions["trace"] = hold
        return await send(transport, request)

    def run():
        try:
            return engine.tick()
        finally:
            connections.close_all()

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", intercept)
    with ThreadPoolExecutor(1) as pool:
        worker = pool.submit(run)
        try:
            connected.wait()
            assert m.ModelCall.objects.filter(status="running").count() == lanes
            if action in ("pause", "cancel"):
                model.call("POST", path + "/" + action, {"expected_generation": 1})
            elif action in ("revoke", "reauthorize"):
                model.call("PATCH", "/me/preferences", {"external_allowed": False})
                if action == "reauthorize":
                    model.call("PATCH", "/me/preferences", {"external_allowed": True})
            elif action == "lease":
                with actor(SYSTEM):
                    m.NodeRun.objects.filter(node_path="study").update(
                        lease_until=engine.now() - timedelta(seconds=1)
                    )
        finally:
            release.set()
        assert worker.result(timeout=10)
    assert sorted(study_http.received) == (chapters if action == "normal" else [])
    check_study_usage(model, path, lanes if action == "normal" else 0)
    if action != "normal":
        assert m.ModelCall.objects.filter(is_enabled=False, status="failed").count() == lanes
        assert not m.TaskEvent.objects.filter(kind="usage").exists()
        assert not m.StudyReport.objects.exists()
    if action == "lease":
        return
    state = model.call("GET", path)
    assert (
        state["status"]
        == {
            "pause": "paused",
            "cancel": "cancelled",
            "revoke": "stale",
            "reauthorize": "stale",
            "normal": "completed",
        }[action]
    )
    if action == "pause":
        assert not state["awaiting_response"] and "resume" in state["allowed_actions"]
        model.call("POST", path + "/resume", {"expected_generation": 1})
        assert engine.tick() and sorted(study_http.received) == chapters
        check_study_usage(model, path, lanes)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("status", "expected"), [(429, "failed"), (503, "uncertain"), (None, "uncertain")]
)
def test_study_counts_sent_errors(model, study_http, status, expected):
    from tests.test_study_execution import submit
    from worker.engine import tick

    study_http.reply = lambda chapter: (status, "")
    path = submit(model, parallelism=2)
    assert tick() and study_http.received == [1]
    assert model.call("GET", path)["status"] == expected
    assert m.ModelCall.objects.get(is_enabled=True).status == expected
    assert not tick() and study_http.received == [1]
    check_study_usage(model, path, 1)


@pytest.mark.django_db(transaction=True)
def test_progress_pages_follow_completion_order(model, monkeypatch):
    import json
    from threading import Event

    from adapters import provider
    from tests.test_study_execution import submit
    from worker.engine import tick

    path = submit(model, "第一章 海\n潮退。\n第二章 岸\n潮退。\n第三章 晨\n潮退。", parallelism=2)
    first_done = signal_part_exit(monkeypatch, 1)
    first_page_read = Event()
    pages = []

    def reply(conn, profile, prompt, delta):
        chapter = json.loads(prompt.messages[-1]["content"])["chapter"]
        if chapter == 1:
            assert first_page_read.wait(timeout=5)
        elif chapter == 3:
            pages.append(model.call("GET", path + "/progress?limit=1"))
            first_page_read.set()
            assert first_done.wait(timeout=5)
            pages.append(model.call("GET", path + "/progress?limit=1&cursor=1"))
        return json.dumps([{"dimension": "文风", "claim": str(chapter), "quote": "潮退"}]), {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick() and model.call("GET", path)["status"] == "completed"
    pages.append(model.call("GET", path + "/progress?limit=1&cursor=2"))
    assert [p["items"][0]["findings"][0]["claim"] for p in pages] == ["2", "1", "3"]
    assert pages[1]["next_cursor"] is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("lanes", [1, 3])
def test_delayed_model_throughput(model, monkeypatch, lanes):
    from threading import Lock
    from time import sleep

    from adapters import provider
    from common.db import SYSTEM, actor, change, one
    from tests.test_study_execution import submit
    from worker.engine import tick

    with actor(SYSTEM):
        change(one(m.SitePolicy), worker_limit=3)
    path = submit(model, "\n".join(f"第{i}章 海\n潮退。" for i in range(1, 10)), parallelism=lanes)
    lock = Lock()
    current = peak = 0

    def reply(*args):
        nonlocal current, peak
        with lock:
            current += 1
            peak = max(peak, current)
        sleep(0.15)
        with lock:
            current -= 1
        return '[{"dimension":"情节结构","claim":"退潮","quote":"潮退"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    start = perf_counter()
    assert tick()
    print("analysis", lanes, "lanes", round((perf_counter() - start) * 1000), "ms", "peak", peak)
    state = model.call("GET", path)
    assert state["status"] == "completed" and m.ModelCall.objects.count() == 9
    assert peak == lanes
    overview = model.call("GET", path + "/report?overview=true")
    assert overview["story_chapters"] == [c["chapter_key"] for c in state["chapters"]]


@pytest.mark.django_db(transaction=True)
def test_parallel_retry_reuses_successful_parts(model, monkeypatch):
    import json
    from threading import Barrier

    from adapters import provider
    from tests.test_study_execution import submit
    from worker.engine import tick

    path = submit(model, "第一章 海\n潮退。\n第二章 见\n潮退。\n第三章 晨\n潮退。", parallelism=5)
    barrier = Barrier(2, timeout=5)
    failed_part_finished = signal_part_exit(monkeypatch, 2)
    calls = []

    def reply(conn, p, prompt, delta):
        chapter = json.loads(prompt.messages[1]["content"])["chapter"]
        calls.append(chapter)
        if len(calls) <= 2:
            barrier.wait()
            if chapter == 2:
                return "错误格式", {}
            assert failed_part_finished.wait(timeout=5)
        return '[{"dimension":"文风","claim":"观察","quote":"潮退"}]', {}

    monkeypatch.setattr(provider, "complete", reply)
    assert tick()
    result = model.call("GET", path)
    assert result["status"] == "failed" and result["queue_reason"] == "invalid_study_response"
    assert sorted(calls) == [1, 2]
    partial = model.call("GET", path + "/report")
    assert partial["completed_parts"] == 1
    model.call("POST", path + "/retry", {"expected_generation": 1})
    assert tick() and model.call("GET", path)["status"] == "completed"
    assert sorted(calls) == [1, 2, 2, 3]
    assert model.call("GET", path + "/report?generation=1") == partial
    progress = model.call("GET", path + "/progress")
    keys = [item["chapter_key"] for item in progress["items"]]
    assert progress["generation"] == 2 and len(set(keys)) == len(keys) == 3
    assert keys[0] == result["chapters"][0]["chapter_key"]


def signal_part_exit(monkeypatch, ordinal):
    from threading import Event

    from domains import studies

    exited = Event()
    execute_part = studies.execute_part

    def execute(root, task, run, entry, stop=None):
        try:
            return execute_part(root, task, run, entry, stop)
        finally:
            if entry[1].ordinal == ordinal:
                exited.set()

    monkeypatch.setattr(studies, "execute_part", execute)
    return exited


def test_preview_rejects_changed_chapters_and_lane_limit(model, settings):
    from common.db import SYSTEM, actor, change, one

    raw = SimpleUploadedFile("海.txt", "第一章 海\n潮退。".encode())
    path = "/studies/" + model.call("POST", "/studies", {"file": raw}, upload=True)["study_id"]
    values = {"model_profile_id": model.profile, "parallelism": 5}
    result = model.call("POST", path + "/preview", values)
    assert result["parallelism"] == 2
    settings.STUDY_PARALLELISM = 1
    model.call("POST", path + "/runs", {"preview_id": result["preview_id"]}, 409)
    result = model.call("POST", path + "/preview", values)
    assert result["parallelism"] == 1
    with actor(SYSTEM):
        change(one(m.StudyChapter), checksum="1" * 64)
    model.call("POST", path + "/runs", {"preview_id": result["preview_id"]}, 409)
    assert not m.Task.objects.exists()


def test_legacy_signed_preview_still_accepted(model):
    from django.core import signing

    raw = SimpleUploadedFile("海.txt", "第一章 海\n潮退。".encode())
    path = "/studies/" + model.call("POST", "/studies", {"file": raw}, upload=True)["study_id"]
    result = model.call("POST", path + "/preview", {"model_profile_id": model.profile})
    params, signature, _ = signing.loads(result["preview_id"], salt="study")
    params.pop("parallelism")
    old = signing.dumps([params, signature], salt="study", compress=True)
    model.call("POST", path + "/runs", {"preview_id": old}, 202)
    assert m.StudyItem.objects.count() == 1 and not m.ModelCall.objects.exists()
