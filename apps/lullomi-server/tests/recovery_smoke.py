"""在同一测试 PostgreSQL 服务器创建两个随机库，仅回收本次新建的库。"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

MODEL_ENDPOINT = "http://127.0.0.1:18647/v1"


def command(*args, env=None):
    return subprocess.run(
        args, env=env, capture_output=True, text=True, check=True, timeout=120
    ).stdout.strip()


def setup():
    import django

    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    django.setup()


def seed():
    setup()
    from django.core.files.uploadedfile import SimpleUploadedFile
    from pytest import MonkeyPatch

    from adapters import provider
    from domains.maintenance import backup
    from tests.conftest import Author
    from tests.test_whole_book import answer, book, preview
    from worker.engine import claim, tick

    a = Author("restore_fixture").book()
    a.call(
        "POST",
        "/resources/upload",
        {"file": SimpleUploadedFile("fixture.txt", "合成附件".encode())},
        upload=True,
    )
    profile = a.call(
        "POST",
        "/connections",
        {"name": "模拟", "model_name": "fixture", "endpoint": MODEL_ENDPOINT},
        201,
    )["model_profile_id"]
    a.call("PATCH", a.p, {"external_allowed": True})
    d = a.call("GET", a.c + "/draft")
    d = a.call("PUT", a.c + "/draft", {"plain_text": "潮声入夜。"}, etag=d["etag"])
    final = a.call(
        "POST", a.c + "/finalizations", {"revision_id": d["revision_id"]}, etag=d["etag"]
    )
    assert final["extraction_task_id"] is None
    a.profile = profile
    with MonkeyPatch.context() as mock:
        path = book(a, mock) + "/whole-book"
        mock.setattr(
            provider,
            "complete",
            lambda conn, model, prompt, delta: (
                json.dumps(answer(json.loads(prompt.messages[1]["content"]))),
                {},
            ),
        )
        old = a.call("POST", path, {"preview_id": preview(a, path)["preview_id"]}, 202)
        assert tick()
        assert a.call("GET", path + "/" + old["task_id"])["report"]["overview_references"]
    for _ in range(2):
        a.call(
            "POST",
            a.b + "/tasks",
            {
                "chapter_id": a.ch,
                "instruction": "仅供恢复测试",
                "model_profile_id": profile,
                "base_revision_id": d["revision_id"],
                "kind": "generate_chapter",
            },
            202,
        )
    assert claim() is not None
    a.call("POST", path, {"preview_id": preview(a, path, new_version=True)["preview_id"]}, 202)
    key = backup(daily=True)
    assert key and not backup(daily=True)
    print(key)


def validate():
    setup()
    from django.contrib.sessions.models import Session
    from django.test import Client
    from pytest import MonkeyPatch

    from adapters import provider
    from domains import models as m
    from domains.files import read
    from tests.conftest import Author
    from tests.test_whole_book import answer, preview
    from worker.engine import tick

    assert not Session.objects.exists()
    assert not m.DataPolicy.objects.filter(external_allowed=True).exists()
    assert not m.ModelConnection.objects.exclude(authorized_version=None).exists()
    assert sorted(m.Task.objects.values_list("status", flat=True)) == [
        "completed",
        "completed",
        "paused",
        "paused",
        "uncertain",
    ]
    calls = m.ModelCall.objects.count()
    assert calls == 5 and not tick() and m.ModelCall.objects.count() == calls
    assert "合成附件".encode() in [read(file) for file in m.FileObject.objects.all()]
    a = Author.__new__(Author)
    a.client = Client(enforce_csrf_checks=True)
    a.call("GET", "/auth/csrf")
    a.call("POST", "/auth/login", {"username": "restore_fixture", "password": "Lullomi-demo-2026!"})
    task = m.Task.objects.get(input_refs__has_key="whole_book", status="paused")
    old = m.Task.objects.get(input_refs__has_key="whole_book", status="completed")
    path = f"/studies/{task.study_id}/runs/{task.input_refs['run_id']}/whole-book"
    job = path + f"/{task.id}"
    old_job = path + f"/{old.id}"
    assert a.call("GET", job)["allowed_actions"] == ["cancel"]
    assert a.call("GET", old_job, status=403)["code"] == "authorization_required"
    c = m.ModelConnection.objects.get()
    a.call(
        "POST",
        f"/connections/{c.id}/authorize",
        {
            "endpoint": c.endpoint,
            "endpoint_version": c.endpoint_version,
        },
    )
    assert a.call("GET", old_job, status=409)["code"] == "authorization_changed"
    assert a.call("GET", path.removesuffix("/whole-book") + "/report")["generation"] == 1
    a.profile = task.input_refs["model_profile_id"]
    assert preview(a, path, new_version=True)["reason"] == "analysis_in_progress"
    cancel = {"action": "cancel", "expected_generation": task.generation}
    assert a.call("POST", job + "/actions", cancel)["status"] == "cancelled"
    assert not tick() and m.ModelCall.objects.count() == calls
    plan = preview(a, path, new_version=True)
    new = a.call("POST", path, {"preview_id": plan["preview_id"]}, 202)
    assert new["source_report_id"] == task.input_refs["source_report_id"]
    assert new["version"] == 3 and new["status"] == "queued"
    assert m.ModelCall.objects.count() == calls
    with MonkeyPatch.context() as mock:
        mock.setattr(
            provider,
            "complete",
            lambda conn, model, prompt, delta: (
                json.dumps(answer(json.loads(prompt.messages[1]["content"]))),
                {},
            ),
        )
        assert tick()
    assert a.call("GET", path + "/" + new["task_id"])["report"]["overview_references"]
    assert a.call("GET", old_job, status=409)["code"] == "authorization_changed"
    assert m.ModelCall.objects.count() == calls + plan["planned_calls"]
    p = a.call("GET", "/projects")["items"][0]
    b = "/projects/" + p["id"] + "/branches/" + p["main_branch_id"]
    c = b + "/chapters/" + a.call("GET", b + "/chapters")["items"][0]["id"]
    d = a.call("GET", c + "/draft")
    assert d["plain_text"] == "潮声入夜。" and d["revision_id"] == d["final_id"]
    saved = a.call("PUT", c + "/draft", {"plain_text": "恢复后续写"}, etag=d["etag"])
    assert saved["final_id"] == d["final_id"] and saved["revision_id"] != d["revision_id"]


def exercise():
    if not os.environ.get("PGDATABASE", "").startswith("smoke_"):
        raise SystemExit("仅可在专用测试服务器上运行，请指定 smoke_ 开头的 PGDATABASE")
    databases = []
    python = sys.executable
    manage = [python, "manage.py"]
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        env = os.environ | {
            "LULLOMI_SECRET": secrets.token_hex(48),
            "LULLOMI_HOSTS": "testserver",
            "LULLOMI_SECURE": "0",
            "LULLOMI_BACKUPS": str(base / "backups"),
            "LULLOMI_PRIVATE_ENDPOINTS": MODEL_ENDPOINT,
        }
        try:
            for i in range(2):
                name = "smoke_restore_" + uuid4().hex
                command("createdb", name)
                databases.append(name)
                env.update(PGDATABASE=name, LULLOMI_FILES=str(base / name))
                if i == 0:
                    command(*manage, "migrate", "--noinput", env=env)
                    key = command(python, "-m", "tests.recovery_smoke", "seed", env=env)
                    folder = base / "backups" / key
                    assert (
                        command(*manage, "site_backup", "--verify", str(folder), env=env)
                        == "verified files=2"
                    )
                    continue

                def restore(folder=folder):
                    return command(*manage, "site_backup", "--restore", str(folder), env=env)

                def refuse(reason):
                    try:
                        restore()
                    except subprocess.CalledProcessError as exc:
                        assert reason in exc.stderr, exc.stderr
                    else:
                        raise AssertionError(reason)

                attachment = next((folder / "files").glob("*/*"))
                original = attachment.read_bytes()
                attachment.write_bytes(b"corrupt")
                refuse("file_changed")
                attachment.write_bytes(original)
                # 清单校验通过后让真实 pg_restore 拒绝无效转储，再在同一空库、空卷重试。
                dump = folder / "site.dump"
                manifest = folder / "manifest.json"
                valid_dump, valid_manifest = dump.read_bytes(), manifest.read_bytes()
                dump.write_bytes(b"invalid fixture")
                manifest.write_text(
                    json.dumps(
                        json.loads(valid_manifest)
                        | {"dump": hashlib.sha256(dump.read_bytes()).hexdigest()}
                    )
                )
                refuse("pg_restore")
                target = Path(env["LULLOMI_FILES"])
                assert not target.exists() or not any(target.iterdir())
                dump.write_bytes(valid_dump)
                manifest.write_bytes(valid_manifest)
                assert restore() == "restored files=2"
                refuse("files_not_empty")
                files = env["LULLOMI_FILES"]
                env["LULLOMI_FILES"] = str(base / "second-restore")
                refuse("database_not_empty")
                assert not Path(env["LULLOMI_FILES"]).exists()
                env["LULLOMI_FILES"] = files
                command(python, "-m", "tests.recovery_smoke", "validate", env=env)
                print(
                    "PASS daily backup, pg_restore failure and retry, corrupt and nonempty database/directory refusal, restored attachments, login and save, paused whole-book cancellation and reconfirmation, old result stays revoked, chapter report readable, no automatic model access"
                )
        finally:
            for db in databases:
                command("dropdb", db)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        exercise()
    else:
        assert os.environ["PGDATABASE"].startswith("smoke_restore_")
        {"seed": seed, "validate": validate}[sys.argv[1]]()
