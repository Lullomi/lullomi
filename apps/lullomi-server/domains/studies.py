import json
import re
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import timedelta
from itertools import batched
from threading import Event
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4, uuid5

from django.conf import settings
from django.core import signing
from django.db import connections
from django.db.models import Count, IntegerField, JSONField, OuterRef, Subquery, Value
from django.db.models.functions import Cast, Coalesce
from ninja import File, Schema, Status, UploadedFile
from pydantic import Field

from common.db import (
    SYSTEM,
    Problem,
    active,
    actor,
    add,
    change,
    digest,
    encode,
    ensure,
    fields,
    one,
    page,
    replay,
    require,
)
from common.web import Input, api
from worker import engine, study_agent

from . import models as m
from .connections import permission, profile
from .documents import extract
from .edit import unpack
from .files import (
    attach_file,
    parse_lines,
    policy,
    read,
    source_lines,
    split_lines,
    stage_file,
    store,
)
from .maintenance import retire_file
from .tasks import Action, control_task, stream, summary

DIMS = list(study_agent.DIRECTIONS)
S = "/studies/{study_id}"
R = S + "/runs/{run_id}"


class RunPreview(Input):
    scope: str = "all"
    parallelism: Literal[1, 2, 3, 5] = 1
    chapter_ids: list[UUID] = Field(default_factory=list)
    dimensions: list[str] = DIMS
    model_profile_id: UUID
    template_version_id: UUID | None = None


class RunStart(Input):
    preview_id: str
    confirmed_calls: int | None = Field(None, ge=0, strict=True, exclude_if=lambda v: v is None)


class StudyReconcile(Input):
    expected_generation: int = Field(strict=True)
    review_id: str = Field(pattern="^[0-9a-f]{64}$")
    decision: Literal["skip", "retry"]
    confirmed_repeat_cost: bool | None = Field(
        None, strict=True, exclude_if=lambda value: value is None
    )


class Note(Input):
    finding_id: UUID
    title: str
    body: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list, max_length=50)


class Dimension(Input):
    name: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=10000)
    output_schema: dict = Field(default_factory=dict)
    example: str | None = Field(None, max_length=10000)


class Template(Input):
    title: str
    dimension_ids: list[UUID] = Field(min_length=1, max_length=50)


class Manifest(Input):
    chapters: list[dict]


def study(uid, pk):
    return one(m.Study, owner_id=uid, id=pk)


def latest(st):
    require(st.status not in ("importing", "import_failed"), 409, "study_not_ready", "请先完成分章")
    return ensure(
        active(m.StudyVersion, owner_id=st.owner_id, study_id=st.id).order_by("-version").first()
    )


def run(uid, pk, rid):
    study(uid, pk)
    return one(m.StudyRun, owner_id=uid, study_id=pk, id=rid)


BATCH_SIZE = 400


def chapter_data(lines, rows):
    return [(title, body, digest(body)) for title, body in split_lines(lines, rows)]


def insert_chapters(ver, chapters, start=1):
    for batch in batched(enumerate(chapters, start), BATCH_SIZE):
        m.StudyChapter.objects.bulk_create(
            [
                m.StudyChapter(
                    owner_id=ver.owner_id,
                    study_id=ver.study_id,
                    version_id=ver.id,
                    chapter_key=uuid4(),
                    ordinal=i,
                    title=title,
                    text_ref=body,
                    checksum=checksum,
                )
                for i, (title, body, checksum) in batch
            ]
        )


def version(st, f, chapters, rows, number):
    ver = add(
        m.StudyVersion,
        owner_id=st.owner_id,
        study_id=st.id,
        version=number,
        file_id=f.id,
        manifest_hash=digest(rows),
        source_status="available",
    )
    insert_chapters(ver, chapters)
    return ver


Encoding = Literal["utf-8", "gb18030", "big5", "utf-16"]


def source_text(raw, name, encoding, progress=None):
    if encoding != "utf-8":
        require(name.lower().endswith((".txt", ".md", ".markdown")))
        require(0 < len(raw) <= policy().upload_bytes, 413, "upload_limit")
        try:
            raw = raw.decode(encoding).encode("utf-8")
        except UnicodeError:
            raise Problem(422, "invalid_encoding", "请检查所选文本编码") from None
    return extract(raw, name, progress=progress).replace("\f", "\n")


@api.post("/studies")
def upload(request, file: File[UploadedFile], encoding: Encoding = "utf-8"):
    raw = file.read(policy().upload_bytes + 1)
    text = source_text(raw, file.name, encoding)
    lines = source_lines(text)
    rows = parse_lines(lines)
    chapters = chapter_data(lines, rows)
    uid = request.user.id
    with stage_file(uid, raw) as staged, actor(uid):
        st = add(m.Study, owner_id=uid, title=file.name.rsplit(".", 1)[0], status="ready")
        v = version(
            st, attach_file(uid, staged, media_type(file.name, encoding)), chapters, rows, 1
        )
        return {"study_id": st.id, "version_id": v.id, "manifest": rows, "title": st.title}


def media_type(name, encoding):
    if name.lower().endswith((".txt", ".md", ".markdown")):
        return "text/plain; charset=" + encoding
    return "application/octet-stream"


@api.post("/study-imports", response={202: dict})
def queue_import(request, file: File[UploadedFile], encoding: Encoding = "utf-8"):
    uid = request.user.id
    limit = policy().upload_bytes
    raw = file.read(limit + 1)
    require(0 < len(raw) <= limit, 413, "upload_limit")
    suffix = file.name.lower().rsplit(".", 1)[-1]
    require("." in file.name and suffix in ("txt", "md", "markdown", "docx", "pdf"))
    if suffix in ("pdf", "docx"):
        require(
            encoding == "utf-8" and raw.startswith(b"%PDF-" if suffix == "pdf" else b"PK\x03\x04")
        )
    with stage_file(uid, raw) as staged, actor(uid):

        def submit():
            engine.lock_author(uid)
            engine.check_queue_capacity(uid)
            f = attach_file(uid, staged, media_type(file.name, encoding))
            st = add(m.Study, owner_id=uid, title=file.name.rsplit(".", 1)[0], status="importing")
            refs = {
                "local_import": True,
                "file_id": str(f.id),
                "suffix": suffix,
                "encoding": encoding,
            }
            task = add(
                m.Task,
                owner_id=uid,
                scope="study",
                study_id=st.id,
                kind="study",
                idempotency_key=digest([request.path, request.headers["Idempotency-Key"]]),
                request_hash=digest(refs),
                input_refs=refs,
                status="queued",
                queue_reason="waiting_for_worker",
                available_at=engine.now(),
            )
            engine.enqueue(task)
            return {"study_id": st.id, "task_id": task.id}

        return Status(202, replay(request, [file.name, staged[1], encoding], submit))


@api.get(S + "/import")
def import_state(request, study_id: UUID):
    st = study(request.user.id, study_id)
    task = one(
        m.Task, owner_id=st.owner_id, study_id=st.id, kind="study", input_refs__local_import=True
    )
    last = (
        active(m.TaskEvent, owner_id=st.owner_id, task_id=task.id, kind="study_import_progress")
        .order_by("-seq")
        .first()
    )
    progress = json.loads(last.payload_ref) if last else {"stage": "queued", "done": 0, "total": 0}
    return {"status": task.status, "reason": task.queue_reason, **progress}


def import_failed(task):
    # 正文尚未发布，仅清理该次暂存。不影响曾经成功导入的参考书。
    base = {"owner_id": task.owner_id, "study_id": task.study_id}
    if active(m.Study, owner_id=task.owner_id, id=task.study_id, status="importing").update(
        status="import_failed"
    ):
        active(m.StudyChapter, **base).update(text_ref=None, is_deleted=True)
        active(m.StudyVersion, **base).update(is_deleted=True)
        f = active(m.FileObject, owner_id=task.owner_id, id=task.input_refs["file_id"]).first()
        if f:
            retire_file(f)


def discard_incomplete_imports(owner_id=None):
    # 账号停用和整站恢复会直接停任务，此时不能留下不可再领取的半本书。
    imports = active(
        m.Task,
        kind="study",
        input_refs__local_import=True,
        status__in=["cancelled", "paused", "uncertain"],
    )
    if owner_id is not None:
        imports = imports.filter(owner_id=owner_id)
    for task in imports.filter(study_id__in=active(m.Study, status="importing").values("id")):
        import_failed(task)


def execute_import(node, task):
    def progress(stage, done, total):
        with actor(SYSTEM):
            t, _ = engine.current(node)
            engine.renew(node, t)
            engine.event(t, "study_import_progress", {"stage": stage, "done": done, "total": total})

    refs = task.input_refs
    f = one(m.FileObject, owner_id=task.owner_id, id=refs["file_id"])
    progress("extract", 0, 0)
    text = source_text(read(f), "source." + refs["suffix"], refs["encoding"], progress)
    lines = source_lines(text)
    rows = parse_lines(lines)
    chapters = chapter_data(lines, rows)
    del text, lines
    manifest_hash = digest(rows)
    done = 0
    for batch in batched(chapters, BATCH_SIZE):
        with actor(SYSTEM):
            t, _ = engine.current(node)
            engine.renew(node, t)
            if not done:
                ver = add(
                    m.StudyVersion,
                    owner_id=t.owner_id,
                    study_id=t.study_id,
                    version=1,
                    file_id=f.id,
                    manifest_hash=manifest_hash,
                    source_status="available",
                )
            insert_chapters(ver, batch, done + 1)
            done += len(batch)
            engine.event(
                t,
                "study_import_progress",
                {"stage": "chapters", "done": done, "total": len(chapters)},
            )
            if done == len(chapters):
                require(
                    active(m.Study, owner_id=t.owner_id, id=t.study_id, status="importing").update(
                        status="ready"
                    )
                    == 1,
                    409,
                    "stale_import",
                )
                engine.mark(t, "completed")
                change(node, status="completed", output_ref=str(ver.id))


@api.get("/studies")
def studies(request, cursor: int = 0, limit: int = 50):
    return page(
        active(m.Study, owner_id=request.user.id).order_by("-created_at", "id"),
        "title status created_at",
        cursor,
        limit,
    )


@api.get(S)
def detail(request, study_id: UUID):
    st = study(request.user.id, study_id)
    v = latest(st)
    return fields(st, "title status") | {
        "version_id": v.id,
        "source_available": v.source_status == "available" and v.file_id is not None,
        "chapters": [
            fields(c, "chapter_key ordinal title checksum")
            for c in active(m.StudyChapter, owner_id=request.user.id, version_id=v.id)
            .only("id", "lock_version", "chapter_key", "ordinal", "title", "checksum")
            .order_by("ordinal")
        ],
    }


def original_source(uid, v):
    require(v.source_status == "available" and v.file_id, 409, "source_unavailable")
    f = one(m.FileObject, owner_id=uid, id=v.file_id)
    raw = read(f)
    suffix = (
        ".pdf" if raw.startswith(b"%PDF-") else ".docx" if raw.startswith(b"PK\x03\x04") else ".txt"
    )
    encoding = "utf-8"
    if f.media_type.startswith("text/plain; charset="):
        suffix = ".txt"
        encoding = f.media_type.split("=")[-1]
        require(encoding in ("utf-8", "gb18030", "big5", "utf-16"))
    text = source_text(raw, "source" + suffix, encoding)
    return f, text


@api.get(S + "/manifest")
def original_manifest(
    request,
    study_id: UUID,
    start: int = 0,
    limit: int | None = None,
    version_id: UUID | None = None,
):
    uid = request.user.id
    v = latest(study(uid, study_id))
    require(version_id is None or v.id == version_id, 412, "manifest_changed")
    require(start >= 0 and (limit is None or 0 <= limit <= 1000))
    _, text = original_source(uid, v)
    if version_id and limit is not None:
        # 仅保留所求区间，避免在相邻页重复分配全书的行对象。
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = []
        pos = 0
        for i in range(start + limit):
            end = normalized.find("\n", pos)
            if i >= start:
                lines.append(normalized[pos:] if end == -1 else normalized[pos:end])
            if end == -1:
                break
            pos = end + 1
        return {"version_id": v.id, "chapters": [], "lines": lines}
    lines = source_lines(text)
    return {
        "version_id": v.id,
        "chapters": [] if version_id else parse_lines(lines),
        "lines": lines[start:] if limit is None else lines[start : start + limit],
    }


@api.put(S + "/manifest")
def revise(request, study_id: UUID, data: Manifest):
    uid = request.user.id
    v = latest(study(uid, study_id))
    require(request.headers.get("If-Match") == f'"{v.id}"', 412, "manifest_changed")
    f, text = original_source(uid, v)
    chapters = chapter_data(source_lines(text), data.chapters)
    with actor(uid):
        st = ensure(active(m.Study, owner_id=uid, pk=study_id).select_for_update().first())
        current = latest(st)
        require(
            current.id == v.id and current.file_id == f.id and current.source_status == "available",
            412,
            "manifest_changed",
        )
        return {"version_id": version(st, f, chapters, data.chapters, v.version + 1).id}


@api.delete(S)
def delete(request, study_id: UUID):
    uid = request.user.id
    with actor(uid):
        imports = active(
            m.Task, owner_id=uid, study_id=study_id, kind="study", input_refs__local_import=True
        )
        pending = imports.select_for_update().first()
        change(study(uid, study_id), is_deleted=True)
        active(
            m.Asset, owner_id=uid, kind="study_note", source_label__startswith=f"study:{study_id}/"
        ).update(source_label="来源已删除")
        active(m.Task, owner_id=uid, study_id=study_id).exclude(status="completed").update(
            status="cancelled"
        )
        active(m.StudyChapter, owner_id=uid, study_id=study_id).update(
            text_ref=None, is_deleted=True
        )
        # 解除下载权限并清理本站报告副本。独立笔记及作者摘编保留。
        base = {"owner_id": uid, "study_id": study_id}
        whole_book_tasks = active(m.Task, **base, input_refs__has_key="whole_book")
        active(m.NodeRun, owner_id=uid, task_id__in=whole_book_tasks.values("id")).update(
            output_ref=None
        )
        active(m.StudyItem, **base).update(is_deleted=True, result_ref=None)
        for model in (m.StudyEvidence, m.StudyFinding, m.StudyReport):
            active(model, **base).update(is_deleted=True)
        manifests = active(
            m.BackupManifest,
            owner_id=uid,
            scope="personal",
            entries__contains=[{"study_id": str(study_id)}],
        )
        jobs = active(
            m.ExportJob, owner_id=uid, scope="study", manifest_id__in=manifests.values("id")
        )
        ids = list(active(m.StudyVersion, **base).values_list("file_id", flat=True))
        if pending:
            ids.append(pending.input_refs["file_id"])
        ids.extend(jobs.values_list("file_id", flat=True))
        jobs.update(is_deleted=True)
        manifests.update(is_deleted=True)
        for f in active(m.FileObject, owner_id=uid, id__in=ids):
            retire_file(f)
    return {"ok": True}


@api.get(S + "/runs")
def runs(request, study_id: UUID, cursor: int = 0, limit: int = 50):
    st = study(request.user.id, study_id)
    result = page(
        active(m.StudyRun, owner_id=request.user.id, study_id=st.id).order_by("-created_at", "id"),
        "task_id version_id scope template_version_id dimensions config_hash created_at",
        cursor,
        limit,
    )

    states = dict(
        active(
            m.Task,
            owner_id=st.owner_id,
            study_id=st.id,
            id__in=[row["task_id"] for row in result["items"]],
        ).values_list("id", "status")
    )
    base = {"owner_id": st.owner_id, "study_id": st.id}
    versions = {
        v.id: v
        for v in active(
            m.StudyVersion, **base, id__in={row["version_id"] for row in result["items"]}
        )
    }
    counts = dict(
        active(m.StudySelection, **base, run_id__in=[row["id"] for row in result["items"]])
        .values("run_id")
        .annotate(total=Count("id"))
        .values_list("run_id", "total")
    )
    reports = active(
        m.StudyReport,
        **base,
        run_id__in=[x["id"] for x in result["items"]],
    ).order_by("run_id", "-generation")
    generations = {}
    latest_ids = {}
    for rid, pk, generation in reports.values_list("run_id", "id", "generation"):
        latest_ids.setdefault(rid, pk)
        generations.setdefault(rid, []).append(generation)
    # 历史列表仅使用各次运行最新报告的覆盖数据，早期版本只需代次。
    latest_by_run = {
        row.run_id: row
        for row in reports.filter(id__in=latest_ids.values()).only(
            "run_id", "generation", "coverage"
        )
    }
    for row in result["items"]:
        row["status"] = states[row["task_id"]]
        report_row = latest_by_run.get(row["id"])
        original = ensure(versions.get(row["version_id"]))
        row["source_available"] = (
            original.source_status == "available" and original.file_id is not None
        )
        row["source_version"] = original.version
        row["selected_count"] = counts.get(row["id"], 0)
        row["covered_count"] = None
        if report_row:
            coverage = report_row.coverage
            row["covered_count"] = len(
                coverage if isinstance(coverage, list) else coverage["chapters"]
            )
        row["report_generation"] = report_row.generation if report_row else None
        row["report_generations"] = generations.get(row["id"], [])
        row["partial"] = bool(
            report_row and isinstance(report_row.coverage, dict) and report_row.coverage["gaps"]
        )
    return result


def fragments(text, segmentation):
    """沿用历史任务的定长切分，新任务优先在换行处断开。"""
    mode, _, window = (segmentation or "").partition(":")
    start = 0
    while start < len(text) or start == 0:
        end = min(start + 6000, len(text))
        if mode == "paragraph-v2":
            end = study_agent.fit(text, start, end, int(window))
        if mode in ("paragraph-v1", "paragraph-v2") and end < len(text):
            newline = text.rfind("\n", start, end)
            if newline >= start and text[start:newline].strip():
                end = newline + 1
        yield start, text[start:end]
        if end == len(text):
            return
        start = end


def prepare(uid, pk, data, plan=None):
    st = study(uid, pk)
    v = latest(st)
    permission(uid)
    c, p = profile(uid, data.model_profile_id)
    require(
        data.scope in ("all", "selected")
        and (data.scope == "selected") == bool(data.chapter_ids)
        and v.source_status == "available"
    )
    chapters = active(m.StudyChapter, owner_id=uid, version_id=v.id).order_by("ordinal")
    if data.chapter_ids:
        chapters = chapters.filter(chapter_key__in=data.chapter_ids)
    require(set(data.dimensions) <= set(DIMS))
    require(len(set(data.dimensions)) == len(data.dimensions))
    dims = {k: k for k in data.dimensions}
    templates = {}
    if data.template_version_id:
        template = one(m.StudyTemplate, owner_id=uid, id=data.template_version_id)
        dimension_ids = list(
            active(m.StudyTemplateItem, owner_id=uid, template_version_id=template.id)
            .order_by("position")
            .values_list("dimension_version_id", flat=True)
        )
        by_id = active(m.StudyDimension, owner_id=uid, id__in=dimension_ids).in_bulk()
        for key in dimension_ids:
            dim = ensure(by_id.get(key))
            require(dim.name not in templates, 422, "duplicate_dimension")
            dims[dim.name] = dim.question
            templates[dim.name] = {"output_schema": dim.output_schema, "example": dim.example}
    require(dims)
    segmentation = study_agent.segmentation(c.protocol, p, dims, templates)
    # 签名计划只含计数、偏移和选章校验摘要。确认时重新读取目录并重算授权。
    keys, counts = [], []
    offsets = {}
    if plan is not None:
        version_id, checksum, segmentation_id, counts, characters, calls, fragmented, offsets = plan
        require(str(v.id) == version_id and segmentation == segmentation_id, 409, "invalid_preview")
        pairs = list(chapters.filter(text_ref__isnull=False).values_list("chapter_key", "checksum"))
        require(len(pairs) == len(counts) and digest(pairs) == checksum, 409, "invalid_preview")
        keys = [str(k) for k, _ in pairs]
    else:
        pairs = []
        characters = calls = 0
        fragmented = False
        # 极小窗口下限制计划大小，超长章节按冻结的策略重新生成边界。
        remaining = 8192
        for key, checksum, text in chapters.values_list(
            "chapter_key", "checksum", "text_ref"
        ).iterator(chunk_size=128):
            require(text is not None, 409, "source_missing")
            keys.append(str(key))
            pairs.append((key, checksum))
            characters += len(text)
            nonempty = count = 0
            starts = []
            if segmentation == "paragraph-v1" and len(text) <= 6000:
                count, nonempty = 1, int(bool(text) and not text.isspace())
            else:
                for offset, piece in fragments(text, segmentation):
                    if offset and len(starts) < remaining:
                        starts.append(offset)
                    count += 1
                    nonempty += bool(piece.strip())
            if starts and len(starts) == count - 1:
                offsets[str(key)] = starts
                remaining -= len(starts)
            counts.append(count)
            calls += nonempty
            normal = max(1, (len(text) + 5999) // 6000)
            fragmented |= nonempty >= max(10, 4 * normal)
        plan = [
            str(v.id),
            digest(pairs),
            segmentation,
            counts,
            characters,
            calls,
            fragmented,
            offsets,
        ]
    require(keys and (not data.chapter_ids or len(keys) == len(data.chapter_ids)))
    return {
        "version_id": str(v.id),
        "model_profile_id": str(p.id),
        "endpoint_version": c.endpoint_version,
        "keys": keys,
        "source_characters": characters,
        "parts_per_chapter": counts,
        "plan_data": plan,
        "part_count": sum(counts),
        "estimated_calls": calls,
        "requires_call_confirmation": fragmented or calls >= 100,
        "model_name": p.model_name,
        "endpoint": c.endpoint,
        "templates": templates,
        "study_prompt": digest(study_agent.instructions(dims)),
        "segmentation": segmentation,
        "dims": dims,
        **({"parallelism": data.parallelism} if data.parallelism != 1 else {}),
    }


def study_lanes(requested):
    if requested == 1:
        return 1
    return min(requested, policy().worker_limit, settings.STUDY_PARALLELISM)


@api.post(S + "/preview")
def preview(request, study_id: UUID, data: RunPreview):
    scope = prepare(request.user.id, study_id, data)
    plan = scope.pop("plan_data")
    access = engine.authorization(request.user.id, None, scope)
    lanes = study_lanes(data.parallelism)
    if data.parallelism != 1:
        scope["parallelism"] = lanes
    token = signing.dumps(
        [data.model_dump(mode="json"), digest([scope, access]), plan], salt="study", compress=True
    )
    scope.pop("study_prompt")
    scope.pop("parts_per_chapter")
    return scope | {"preview_id": token, "parallelism": lanes}


@api.post(S + "/runs", response={202: dict})
def start(request, study_id: UUID, data: RunStart):
    uid = request.user.id
    study(uid, study_id)

    def submit():
        body, expected, *plans = unpack(data.preview_id, "study")
        cfg = RunPreview.model_validate(body)
        params = prepare(uid, study_id, cfg, plans[0] if plans else None)
        plan = params.pop("plan_data")
        if cfg.parallelism != 1:
            params["parallelism"] = study_lanes(cfg.parallelism)
        access = engine.authorization(uid, None, params)
        require(expected == digest([params, access]), 409, "invalid_preview")
        require(
            not params["requires_call_confirmation"]
            or data.confirmed_calls == params["estimated_calls"],
            422,
            "study_calls_unconfirmed",
            "本次预计调用较多，请核对调用次数后再确认。",
        )
        counts = params.pop("parts_per_chapter")
        if plan[-1]:
            params["study_offsets"] = plan[-1]
        engine.lock_author(uid)
        st = ensure(
            active(m.Study, owner_id=uid, id=study_id).select_for_update(no_key=True).first()
        )
        require(str(latest(st).id) == params["version_id"], 409, "invalid_preview")
        t = engine.submit(
            uid,
            params,
            "study",
            digest([request.path, request.headers["Idempotency-Key"]]),
            study=study_id,
            expected_access=access,
        )
        base = {"owner_id": uid, "study_id": study_id, "version_id": params["version_id"]}
        r = add(
            m.StudyRun,
            **base,
            task_id=t.id,
            scope=cfg.scope,
            dimensions=params["dims"],
            template_version_id=cfg.template_version_id,
            config_hash=expected,
        )
        base["run_id"] = r.id
        m.StudySelection.objects.bulk_create(
            [m.StudySelection(**base, chapter_key=key) for key in params["keys"]],
            batch_size=BATCH_SIZE,
        )
        items = (
            m.StudyItem(**base, chapter_key=key, part_no=i + 1, status="queued")
            for key, count in zip(params["keys"], counts, strict=True)
            for i in range(count)
        )
        for batch in batched(items, BATCH_SIZE):
            m.StudyItem.objects.bulk_create(batch)
        return summary(t) | {"run_id": r.id}

    with actor(uid):
        return Status(202, replay(request, data.model_dump(), submit))


def previous_calls(task, wanted):
    """找出将随续跑重发的片段最近一次未被作废的调用登记。"""
    if not wanted:
        return []
    scope = {"owner_id": task.owner_id, "task_id": task.id, "generation__lte": task.generation}
    nodes = {
        pk: (path, generation)
        for pk, path, generation in active(m.NodeRun, **scope).values_list(
            "id", "node_path", "generation"
        )
    }
    timestamps, paths = defaultdict(list), defaultdict(list)
    if any(path == "study" for path, _ in nodes.values()):
        starts = active(m.TaskEvent, **scope, kind="study_part_started").order_by("seq")
        for generation, created, payload in starts.values_list(
            "generation", "created_at", "payload_ref"
        ):
            part = json.loads(payload)
            timestamps[generation].append(created)
            paths[generation].append(f"study/{part['chapter_key']}/{part['part_no']}")
    repeated = []
    calls = active(m.ModelCall, owner_id=task.owner_id, node_run_id__in=nodes).order_by(
        "-created_at", "-id"
    )
    for call in calls.values("node_run_id", "status", "call_id", "model_name", "created_at"):
        path, generation = nodes[call.pop("node_run_id")]
        if path == "study":
            # 单路同代复用节点，调用登记在对应启动事件之后、下一片启动之前。
            index = bisect_right(timestamps[generation], call["created_at"]) - 1
            if index < 0:
                continue
            path = paths[generation][index]
        if path in wanted:
            repeated.append(wanted.pop(path) | {"call": call})
            if not wanted:
                break
    return sorted(repeated, key=lambda row: (row["chapter_key"], row["part_no"]))


def review_state(task, items):
    """有效租约内的请求仍可能正常返回，先等它收尾。"""
    if task.status not in ("uncertain", "paused"):
        return False, None
    scope = {"owner_id": task.owner_id, "task_id": task.id, "generation": task.generation}
    nodes = active(m.NodeRun, **scope)
    calls = list(
        active(
            m.ModelCall,
            owner_id=task.owner_id,
            node_run_id__in=nodes.values("id"),
            status__in=["running", "uncertain"],
        ).values("node_run_id", "status", "call_id", "model_name", "created_at")
    )
    if not calls and task.status == "paused":
        return False, None
    live = [c["node_run_id"] for c in calls if c["status"] == "running"]
    if live and nodes.filter(id__in=live, status="running", lease_until__gt=engine.now()).exists():
        return True, None
    if not task.input_refs.get("study_prompt"):
        return False, None

    # 并发节点路径含章键和片号。单路复用根节点，中断的只能是最后启动的一片。
    paths = dict(
        nodes.filter(id__in=[c["node_run_id"] for c in calls]).values_list("id", "node_path")
    )
    by_part = {}
    for call in calls:
        path = paths[call.pop("node_run_id")]
        if path == "study":
            last = active(m.TaskEvent, **scope, kind="study_part_started").order_by("-seq").first()
            if not last:
                return False, None
            part = json.loads(last.payload_ref)
            path = f"study/{part['chapter_key']}/{part['part_no']}"
        by_part[path] = call
    parts, other = [], {}
    for item in items:
        if item["status"] in ("completed", "cancelled"):
            continue
        key, number = item["chapter_key"], item["part_no"]
        path = f"study/{key}/{number}"
        call = by_part.get(path)
        if call or item["status"] in ("uncertain", "running"):
            parts.append({"chapter_key": key, "part_no": number, "call": call})
        else:
            other[path] = {"chapter_key": key, "part_no": number}
    # 缺失关联时不能把不明调用误当成可直接续跑的排队片段。
    if sum(p["call"] is not None for p in parts) != len(calls):
        return False, None
    parts.sort(key=lambda row: (row["chapter_key"], row["part_no"]))
    repeat_parts = previous_calls(task, other)
    can_skip = bool(parts) and len(parts) < sum(i["status"] != "cancelled" for i in items)
    return False, {
        "parts": parts,
        "repeat_parts": repeat_parts,
        "can_skip": can_skip,
        "service_host": urlsplit(task.input_refs.get("endpoint", "")).hostname,
        "review_id": digest([task.id, task.generation, task.status, parts, repeat_parts, can_skip]),
    }


@api.get(R)
def state(request, study_id: UUID, run_id: UUID):
    r = run(request.user.id, study_id, run_id)
    base = {"owner_id": r.owner_id, "study_id": r.study_id, "version_id": r.version_id}
    keys = active(m.StudySelection, **base, run_id=r.id).values("chapter_key")
    chapters = active(m.StudyChapter, **base, chapter_key__in=keys).order_by("ordinal")
    # 在同一条查询中读取状态和游标，避免跳过刚提交的排队或状态事件。
    latest = active(m.TaskEvent, owner_id=r.owner_id, task_id=OuterRef("pk")).order_by("-seq")
    task = ensure(
        active(m.Task, owner_id=r.owner_id, study_id=r.study_id, id=r.task_id)
        .annotate(last_seq=Subquery(latest.values("seq")[:1]))
        .first()
    )
    items = list(
        active(m.StudyItem, **base, run_id=r.id).values("chapter_key", "part_no", "status")
    )
    awaiting, recovery = review_state(task, items)
    result = summary(task, last_seq=task.last_seq or 0)
    if awaiting:
        result["allowed_actions"] = ["cancel"]
    elif recovery:
        result["recovery"] = recovery
        result["allowed_actions"] = ["reconcile", "cancel"]
    received = 0
    if task.status == "running":
        latest_event = (
            active(m.TaskEvent, owner_id=r.owner_id, task_id=task.id, generation=task.generation)
            .filter(seq__lte=result["last_seq"], kind__startswith="study_part_")
            .order_by("-seq")
            .first()
        )
        if latest_event and latest_event.kind == "study_part_receiving":
            data = json.loads(latest_event.payload_ref)
            if any(
                row["status"] == "running"
                and str(row["chapter_key"]) == data.get("chapter_key")
                and row["part_no"] == data.get("part_no")
                for row in items
            ):
                received = data["characters"]
                # 并行时把进度绑定到实际产生事件的分片。
                items.sort(
                    key=lambda row: (
                        not (
                            str(row["chapter_key"]) == data.get("chapter_key")
                            and row["part_no"] == data.get("part_no")
                        )
                    )
                )
    return result | {
        "awaiting_response": awaiting,
        "received_characters": received,
        "chapters": list(chapters.values("chapter_key", "ordinal", "title")),
        "items": items,
    }


@api.get(R + "/events")
def events(request, study_id: UUID, run_id: UUID):
    return stream(
        request,
        lambda: ensure(
            active(
                m.Task,
                owner_id=request.user.id,
                study_id=study_id,
                id=run(request.user.id, study_id, run_id).task_id,
            )
            .only("id", "status")
            .first()
        ),
        include_delta=False,
    )


@api.post(R + "/actions")
def control(request, study_id: UUID, run_id: UUID, data: Action):
    r = run(request.user.id, study_id, run_id)
    with actor(request.user.id):
        return control_task(request, r.task_id, data, data.model_dump())


@api.post(R + "/reconcile", operation_id="study_reconcile")
def reconcile(request, study_id: UUID, run_id: UUID, data: StudyReconcile):
    uid = request.user.id

    def recover():
        task = ensure(
            active(m.Task, owner_id=uid, study_id=study_id, id=r.task_id)
            .select_for_update()
            .first()
        )
        require(
            task.generation == data.expected_generation and task.status in ("paused", "uncertain"),
            409,
            "invalid_transition",
            "任务状态已变化，请重新核对。",
        )
        engine.validate(task)
        items = active(
            m.StudyItem, owner_id=uid, study_id=study_id, version_id=r.version_id, run_id=r.id
        )
        rows = list(items.values("id", "chapter_key", "part_no", "status", "lock_version"))
        _, review = review_state(task, rows)
        require(
            review
            and review["review_id"] == data.review_id
            and (data.decision != "skip" or review["can_skip"]),
            409,
            "study_review_changed",
            "调用记录已变化或仍在处理中，请刷新后核对。",
        )
        require(
            data.confirmed_repeat_cost is True
            or not (review["repeat_parts"] or (data.decision == "retry" and review["parts"])),
            422,
            "study_repeat_cost_unconfirmed",
            "请确认重新发送的片段可能产生重复计费。",
        )
        engine.check_queue_capacity(uid)
        affected = {(p["chapter_key"], p["part_no"]) for p in review["parts"]}
        status = "cancelled" if data.decision == "skip" else "queued"
        for row in rows:
            if (row["chapter_key"], row["part_no"]) in affected:
                changed = items.filter(id=row["id"], lock_version=row["lock_version"]).update(
                    status=status
                )
                require(changed == 1, 409, "version_conflict")
        engine.event(task, "study_reconciled", {"decision": data.decision, "parts": len(affected)})
        refs = task.input_refs
        if not refs.get("study_recovery"):
            refs["study_recovery"] = True
            refs["access_version"] = engine.study_recovery_access(refs["access_version"])
        change(
            task,
            status="queued",
            generation=task.generation + 1,
            queue_reason="waiting_for_worker",
            input_refs=refs,
        )
        engine.enqueue(task)
        return summary(task)

    with actor(uid):
        engine.lock_author(uid)
        r = run(uid, study_id, run_id)
        return replay(request, data.model_dump(), recover)


def dimension_order(rows, base, dimension):
    if dimension == "伏笔与回收":
        totals = (
            active(m.StudyEvidence, **base, finding_id=OuterRef("pk"))
            .values("finding_id")
            .annotate(n=Count("pk"))
            .values("n")
        )
        return rows.annotate(
            links=Coalesce(Subquery(totals, output_field=IntegerField()), Value(0))
        ).order_by("-links", "created_at", "id")
    return rows.order_by("created_at", "id")


class StudyReportLocation(Schema):
    chapter_key: UUID
    dimension: str
    position: int


@api.get(R + "/report/locations/{evidence_id}", response=StudyReportLocation)
def report_location(request, study_id: UUID, run_id: UUID, evidence_id: UUID, generation: int):
    r = run(request.user.id, study_id, run_id)
    base = {
        "owner_id": r.owner_id,
        "study_id": study_id,
        "run_id": r.id,
        "version_id": r.version_id,
    }
    rep = one(m.StudyReport, **base, generation=generation)
    evidence = one(m.StudyEvidence, **base, pk=evidence_id, item_status="completed")
    finding = one(m.StudyFinding, **base, report_id=rep.id, pk=evidence.finding_id)
    links = active(m.StudyEvidence, **base, chapter_key=evidence.chapter_key)
    rows = active(
        m.StudyFinding,
        **base,
        report_id=rep.id,
        dimension=finding.dimension,
        pk__in=links.values("finding_id"),
    )
    for position, pk in enumerate(
        dimension_order(rows, base, finding.dimension).values_list("pk", flat=True).iterator()
    ):
        if pk == finding.id:
            return {
                "chapter_key": evidence.chapter_key,
                "dimension": finding.dimension,
                "position": position,
            }
    raise Problem(404, "not_found")


@api.get(R + "/report")
def report(
    request,
    study_id: UUID,
    run_id: UUID,
    generation: int | None = None,
    overview: bool = False,
    dimension: str | None = None,
    cursor: int = 0,
    limit: int = 50,
    chapter_key: UUID | None = None,
):
    r = run(request.user.id, study_id, run_id)
    reports = active(m.StudyReport, owner_id=r.owner_id, study_id=study_id, run_id=r.id)
    if generation is not None:
        reports = reports.filter(generation=generation)
    rep = ensure(reports.order_by("-generation").first())
    frozen = rep.coverage
    if isinstance(frozen, list):
        # 旧版只记录整章清单。未列出的章节不能借用后来重试的完成状态。
        items = active(m.StudyItem, run_id=r.id)
        frozen = {
            "chapters": frozen,
            "completed_parts": items.filter(chapter_key__in=frozen).count(),
            "gaps": [
                {"chapter_key": pk, "part_no": part, "status": "unknown"}
                for pk, part in items.exclude(chapter_key__in=frozen).values_list(
                    "chapter_key", "part_no"
                )
            ],
        }
    # 按冻结版本的原章序读回，迁移重映射后的 UUID 顺序与章序无关。
    base = {
        "owner_id": r.owner_id,
        "study_id": study_id,
        "run_id": r.id,
        "version_id": r.version_id,
    }
    findings = active(m.StudyFinding, **base, report_id=rep.id)
    if chapter_key is not None:
        one(m.StudySelection, **base, chapter_key=chapter_key)
        # 先限定有该章依据的结论，再统计和分页。对读时仍返回跨章结论的全部依据。
        links = active(m.StudyEvidence, **base, chapter_key=chapter_key)
        findings = findings.filter(id__in=links.values("finding_id"))
    extra = {}
    if overview or dimension is not None:
        require(
            0 <= cursor
            and 1 <= limit <= 100
            and (dimension is None or (not overview and dimension in r.dimensions))
        )
        counts = dict(
            findings.values("dimension").annotate(n=Count("pk")).values_list("dimension", "n")
        )
        extra["dimension_counts"] = counts

        def selected(name):
            return dimension_order(findings.filter(dimension=name), base, name)

        if overview:
            # 每个维度只取第一条，普通维度由同一次查询分组。
            ordinary = (
                findings.exclude(dimension="伏笔与回收")
                .order_by("dimension", "created_at", "id")
                .distinct("dimension")
            )
            result = list(ordinary)
            if counts.get("情节结构"):
                # 只传章号索引，跨页跳转无需下载所有情节结论和引文。
                chapter = (
                    active(m.StudyEvidence, **base, finding_id=OuterRef("pk"))
                    .order_by("range_start", "id")
                    .values("chapter_key")[:1]
                )
                extra["story_chapters"] = list(
                    selected("情节结构")
                    .annotate(first_chapter=Subquery(chapter))
                    .values_list("first_chapter", flat=True)
                )
            if counts.get("伏笔与回收"):
                result.extend(selected("伏笔与回收")[:1])
        else:
            result = list(selected(dimension)[cursor : cursor + limit])
        ids = [f.id for f in result]
    else:
        result = findings.order_by("created_at", "id")
        ids = findings.values("id")
    order = dict(
        active(m.StudyChapter, owner_id=r.owner_id, version_id=r.version_id).values_list(
            "chapter_key", "ordinal"
        )
    )
    refs = {}
    for pk, fid, chapter, start in active(m.StudyEvidence, **base, finding_id__in=ids).values_list(
        "id", "finding_id", "chapter_key", "range_start"
    ):
        refs.setdefault(fid, []).append((order[chapter], start, pk, chapter))
    rows = []
    for finding in result:
        links = sorted(refs.get(finding.id, []))
        rows.append(
            fields(finding, "dimension kind claim exercise")
            | {
                "evidence_ids": [link[2] for link in links],
                "evidence_chapters": [link[3] for link in links],
            }
        )
    return fields(rep, "generation summary") | {
        **extra,
        "coverage": frozen["chapters"],
        "gaps": frozen["gaps"],
        "partial": bool(frozen["gaps"]),
        "completed_parts": frozen["completed_parts"],
        "statistics": frozen.get("statistics"),
        "findings": rows,
    }


@api.get(R + "/evidence/{evidence_id}")
def evidence(request, study_id: UUID, run_id: UUID, evidence_id: UUID, context: int | None = None):
    r = run(request.user.id, study_id, run_id)
    ev = one(m.StudyEvidence, owner_id=request.user.id, run_id=r.id, pk=evidence_id)
    ch = one(
        m.StudyChapter, owner_id=r.owner_id, version_id=r.version_id, chapter_key=ev.chapter_key
    )
    require(ch.text_ref is not None, 404, "source_missing")
    require(
        ch.text_ref[ev.range_start : ev.range_end] == ev.quote and digest(ev.quote) == ev.checksum,
        409,
        "source_changed",
    )
    extra = {}
    text = ch.text_ref
    if context is not None:
        require(0 <= context <= 5000)
        start = max(0, ev.range_start - context)
        text = ch.text_ref[start : ev.range_end + context]
        extra = {"text_offset": start, "truncated": len(text) < len(ch.text_ref)}
    return fields(ev, "chapter_key part_no paragraph_id range_start range_end quote") | {
        **extra,
        "title": ch.title,
        "text": text,
    }


@api.post(R + "/notes")
def notes(request, study_id: UUID, run_id: UUID, data: Note):
    r = run(request.user.id, study_id, run_id)
    one(m.StudyFinding, run_id=r.id, id=data.finding_id)
    with actor(r.owner_id):
        a = add(
            m.Asset,
            owner_id=r.owner_id,
            title=data.title,
            kind="study_note",
            source_label=f"study:{study_id}/{run_id}/{data.finding_id}",
            body=data.body,
            checksum=digest(data.body),
            tags=data.tags,
        )
    return {"asset_id": a.id}


@api.post("/study-dimensions")
def dimension(request, data: Dimension):
    with actor(request.user.id):
        return fields(
            add(
                m.StudyDimension,
                owner_id=request.user.id,
                definition_id=uuid4(),
                version=1,
                **data.model_dump(),
            ),
            "name question output_schema version example",
        )


@api.get("/study-dimensions")
def dimensions(request, cursor: int = 0, limit: int = 50):
    return page(
        active(m.StudyDimension, owner_id=request.user.id),
        "name question output_schema version example",
        cursor,
        limit,
    )


@api.post("/study-templates")
def template(request, data: Template):
    uid = request.user.id
    require(len(set(data.dimension_ids)) == len(data.dimension_ids))
    with actor(uid):
        t = add(m.StudyTemplate, owner_id=uid, definition_id=uuid4(), title=data.title, version=1)
        for i, pk in enumerate(data.dimension_ids, 1):
            one(m.StudyDimension, owner_id=uid, id=pk)
            add(
                m.StudyTemplateItem,
                owner_id=uid,
                template_version_id=t.id,
                dimension_version_id=pk,
                position=i,
            )
        return fields(t, "title version")


@api.get("/study-templates")
def templates(request, cursor: int = 0, limit: int = 50):
    uid = request.user.id
    result = page(
        active(m.StudyTemplate, owner_id=uid), "title version definition_id", cursor, limit
    )
    by_id = {x["id"]: x for x in result["items"]}
    for row in by_id.values():
        row["dimension_ids"] = []
    for item in active(
        m.StudyTemplateItem, owner_id=uid, template_version_id__in=list(by_id)
    ).order_by("position"):
        by_id[item.template_version_id]["dimension_ids"].append(item.dimension_version_id)
    return result


def planned_parts(ch, refs):
    starts = refs.get("study_offsets", {}).get(str(ch.chapter_key))
    if not starts:
        yield from fragments(ch.text_ref, refs.get("segmentation"))
        return
    offset = 0
    for end in starts:
        yield offset, ch.text_ref[offset:end]
        offset = end
    yield offset, ch.text_ref[offset:]


def ordered_items(query, base):
    ordinal = active(
        m.StudyChapter,
        owner_id=base["owner_id"],
        version_id=base["version_id"],
        chapter_key=OuterRef("chapter_key"),
    ).values("ordinal")[:1]
    return query.order_by(Subquery(ordinal), "part_no")


def chapter_parts(r, refs, *, pending=False):
    chapters = active(
        m.StudyChapter, owner_id=r.owner_id, version_id=r.version_id, chapter_key__in=refs["keys"]
    ).order_by("ordinal")
    rows = active(
        m.StudyItem, owner_id=r.owner_id, study_id=r.study_id, version_id=r.version_id, run_id=r.id
    )
    if pending:
        rows = rows.exclude(status__in=["completed", "cancelled"]).defer("result_ref")
    items = {(x.chapter_key, x.part_no): x for x in rows}
    if pending:
        chapters = chapters.filter(chapter_key__in={key for key, _ in items})
    for ch in chapters.iterator(chunk_size=64):
        require(ch.text_ref is not None, 409, "source_missing")
        parts = planned_parts(ch, refs)
        for index, (offset, text) in enumerate(parts, 1):
            if pending and (ch.chapter_key, index) not in items:
                continue
            yield items[ch.chapter_key, index], ch, offset, text


def observed(row, offset, text):
    quote = row.get("quote", "")
    pos = text.find(quote) if quote else -1
    supported = pos >= 0
    kind = "observation" if row.get("kind") == "observation" else "inference"
    return {
        "dimension": row["dimension"],
        "claim": row["claim"],
        "exercise": row.get("exercise"),
        "kind": kind if supported else "unsupported",
        "quote": quote if supported else None,
        "range_start": offset + pos if supported else None,
        "range_end": offset + pos + len(quote) if supported else None,
    }


@api.get(R + "/progress")
def progress(
    request,
    study_id: UUID,
    run_id: UUID,
    cursor: int = 0,
    limit: int = 20,
    chapter_key: UUID | None = None,
):
    """只读当前运行已完成的分片。正式报告与证据标识在代次结束后产生。"""
    r = run(request.user.id, study_id, run_id)
    task = one(m.Task, owner_id=r.owner_id, study_id=study_id, id=r.task_id)
    require(0 <= cursor and 1 <= limit <= 100)
    base = {"owner_id": r.owner_id, "study_id": study_id, "version_id": r.version_id}
    # 写回和完成事件在同一事务内，任务锁保证后续完成的分片只追加到末尾。
    completed = active(
        m.TaskEvent, owner_id=r.owner_id, task_id=task.id, kind="study_part_completed"
    )
    if chapter_key is not None:
        one(m.StudySelection, **base, run_id=r.id, chapter_key=chapter_key)
        completed = completed.alias(payload=Cast("payload_ref", JSONField())).filter(
            payload__chapter_key=str(chapter_key)
        )
    events = list(
        completed.order_by("seq").values_list("payload_ref", flat=True)[cursor : cursor + limit + 1]
    )
    keys = [
        (UUID(part["chapter_key"]), part["part_no"]) for part in map(json.loads, events[:limit])
    ]
    chapters = {key for key, _ in keys}
    wanted = set(keys)
    rows = {
        (row.chapter_key, row.part_no): row.result_ref
        for row in active(
            m.StudyItem,
            **base,
            run_id=r.id,
            status="completed",
            result_ref__isnull=False,
            chapter_key__in=chapters,
            part_no__in={part for _, part in wanted},
        )
    }
    parts = {}
    for ch in active(m.StudyChapter, **base, chapter_key__in=chapters).iterator(chunk_size=5):
        require(ch.text_ref is not None, 404, "source_missing")
        for index, part in enumerate(planned_parts(ch, task.input_refs), 1):
            if (ch.chapter_key, index) in wanted:
                parts[ch.chapter_key, index] = part
    result = []
    for key in keys:
        part = ensure(parts.get(key))
        result.append(
            {
                "chapter_key": key[0],
                "part_no": key[1],
                "findings": [observed(item, *part) for item in json.loads(ensure(rows.get(key)))],
            }
        )
    return {
        "generation": task.generation,
        "items": result,
        "next_cursor": cursor + limit if len(events) > limit else None,
    }


def measured_parts(parts, statistics):
    """先拼回同一章连续的已完成分片。缺口及换章均截断统计。"""
    chars = paragraphs = sentences = 0

    def count(text):
        nonlocal chars, paragraphs, sentences
        for line in text.splitlines():
            cleaned = "".join(line.split())
            if not cleaned:
                continue
            chars += len(cleaned)
            paragraphs += 1
            endings = list(re.finditer(r"[。！？!?…]+[”’」』》）]*", cleaned))
            sentences += len(endings) + int(not endings or endings[-1].end() != len(cleaned))

    pieces = []
    for item, ch, offset, text in parts:
        if offset == 0 or item.status != "completed":
            count("".join(pieces))
            pieces = []
        if item.status == "completed":
            pieces.append(text)
        yield item, ch, offset, text
    count("".join(pieces))
    statistics.update(
        {
            "characters": chars,
            "paragraphs": paragraphs,
            "sentences": sentences,
            "mean_sentence_length": round(chars / max(sentences, 1), 2),
        }
    )


def report_observations(parts):
    """只从本次有效分片取证，不补读未选章节，不让模型自行指定章号或配对。"""
    observations = []
    clues = {}
    for item, ch, offset, text in parts:
        if item.status != "completed":
            continue
        for row in json.loads(item.result_ref):
            details = observed(row, offset, text)
            evidence = []
            finding = {k: details[k] for k in ("dimension", "claim", "exercise", "kind")}
            observations.append((finding, evidence))
            quote = details["quote"]
            if not quote:
                continue
            start = details["range_start"]
            paragraph_start = ch.text_ref.rfind("\n", 0, start) + 1
            evidence.append(
                {
                    "chapter_key": item.chapter_key,
                    "part_no": item.part_no,
                    "paragraph_id": uuid5(item.chapter_key, str(paragraph_start)),
                    "range_start": start,
                    "range_end": details["range_end"],
                    "quote": quote,
                    "checksum": digest(quote),
                }
            )
            clue, role = row.get("clue"), row.get("role")
            if (
                finding["dimension"] == "伏笔与回收"
                and role in ("setup", "payoff")
                and isinstance(clue, str)
                and 2 <= len(clue) <= 32
                and clue.strip() == clue
                and clue.isprintable()
                and clue in quote
                and any(c.isalnum() for c in clue)
                and text.find(quote) == text.rfind(quote)
            ):
                clues.setdefault(clue, []).append((role, ch.ordinal, finding, evidence[0]))
    for clue, marks in clues.items():
        if len(marks) == 1 and marks[0][0] == "setup":
            marks[0][2]["claim"] += "（本次范围内未见回收）"
        elif (
            len(marks) == 2
            and marks[0][0] == "setup"
            and marks[1][0] == "payoff"
            and marks[0][1] < marks[1][1]
        ):
            first, last = marks
            observations.append(
                (
                    {
                        "dimension": "伏笔与回收",
                        "kind": "inference",
                        "claim": f"「{clue}」在第 {first[1]} 章出现，可能在第 {last[1]} 章得到回收。",
                        "exercise": "对照前后两次出现的动作和结果，判断后文是否回应了前文留下的问题。",
                    },
                    [first[3], last[3]],
                )
            )
    return observations, sorted(clues)


def snapshot(task):
    """同代次只在中断或完成时冻结一次，已完成分片在下次重试时复用。"""
    r = one(m.StudyRun, owner_id=task.owner_id, task_id=task.id)
    base = {
        "owner_id": r.owner_id,
        "study_id": r.study_id,
        "version_id": r.version_id,
        "run_id": r.id,
    }
    items = active(m.StudyItem, **base)
    count = items.filter(status="completed").count()
    if not count or active(m.StudyReport, **base, generation=task.generation).exists():
        return None
    gaps = [
        {"chapter_key": str(pk), "part_no": part, "status": status}
        for pk, part, status in ordered_items(items.exclude(status="completed"), base).values_list(
            "chapter_key", "part_no", "status"
        )
    ]
    missing = {g["chapter_key"] for g in gaps}
    coverage = [k for k in task.input_refs["keys"] if k not in missing]
    stats = {}
    observations, clue_terms = report_observations(
        measured_parts(chapter_parts(r, task.input_refs), stats)
    )
    report = add(
        m.StudyReport,
        **base,
        generation=task.generation,
        coverage={
            "chapters": coverage,
            "completed_parts": count,
            "gaps": gaps,
            "statistics": stats,
            "clue_terms": clue_terms,
        },
        summary=f"已分析 {count}/{count + len(gaps)} 个分片，完整覆盖 {len(coverage)} 章",
    )
    for batch in batched(observations, BATCH_SIZE):
        # 同条 INSERT 的审计时间一致。按现有 created_at、id 排序规则分配随机主键。
        ids = sorted(uuid4() for _ in batch)
        findings = []
        evidence = []
        for pk, (fields_in, citations) in zip(ids, batch, strict=True):
            findings.append(m.StudyFinding(id=pk, **base, report_id=report.id, **fields_in))
            evidence.extend(
                m.StudyEvidence(**base, finding_id=pk, **citation) for citation in citations
            )
        m.StudyFinding.objects.bulk_create(findings)
        m.StudyEvidence.objects.bulk_create(evidence, batch_size=BATCH_SIZE)
    return report


def parse_findings(output, dimensions):
    require(isinstance(output, str), 502, "invalid_study_response")
    raw = output.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].strip()
        if raw[:4].lower() == "json":
            raw = raw[4:].lstrip()
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        raise Problem(502, "invalid_study_response") from None
    require(
        isinstance(rows, list)
        and all(
            isinstance(x, dict)
            and isinstance(x.get("dimension"), str)
            and x["dimension"] in dimensions
            and isinstance(x.get("claim"), str)
            and x["claim"].strip()
            and "\x00" not in x["claim"]
            and isinstance(x.get("quote", ""), str)
            and (
                x.get("exercise") is None
                or (isinstance(x["exercise"], str) and "\x00" not in x["exercise"])
            )
            for x in rows
        ),
        502,
        "invalid_study_response",
    )
    return rows


def execute_part(root, task, r, entry, stop=None):
    item, ch, _, text = entry
    part = {"chapter_key": item.chapter_key, "part_no": item.part_no}
    with actor(SYSTEM):
        t, _ = engine.current(root)
        if stop and stop.is_set():
            return False
        if stop is None:
            node = root
        else:
            node = add(
                m.NodeRun,
                task_id=t.id,
                owner_id=t.owner_id,
                generation=t.generation,
                node_path=f"study/{item.chapter_key}/{item.part_no}",
                round_no=0,
                attempt=1,
                status="running",
                lease_owner=uuid4().hex,
                lease_until=engine.now() + timedelta(minutes=3),
            )
            node.study_stop = stop
        node.study_part = part
        engine.renew(node, t)
        change(item, status="running")
        engine.event(t, "study_part_started", part)
    try:
        rows = []
        if text.strip():
            output = study_agent.invoke(
                node, task.input_refs, r.dimensions, ch.ordinal, item.part_no, text
            )
            rows = parse_findings(output, r.dimensions)
        with actor(SYSTEM):
            t, _ = engine.current(node)
            gap = not rows and bool(text.strip())
            if gap:
                change(item, status="failed")
                engine.event(t, "study_part_failed", part | {"reason": "study_no_findings"})
            else:
                change(item, status="completed", result_ref=encode(rows))
                engine.event(t, "study_part_completed", part)
            if stop is not None:
                change(node, status="failed" if gap else "completed")
            return gap
    except Exception:
        if stop is not None:
            stop.set()
        with actor(SYSTEM):
            uncertain = active(
                m.ModelCall, node_run_id=node.id, status__in=["running", "uncertain"]
            ).exists()
            state = "uncertain" if uncertain else "failed"
            active(
                m.StudyItem, id=item.id, status="running", lock_version=item.lock_version
            ).update(status=state)
            if stop is not None:
                active(
                    m.NodeRun, id=node.id, status="running", lease_owner=node.lease_owner
                ).update(status=state)
        raise


def parallel_parts(root, task, r, entries, lanes):
    # 空出一路就补派。遇到异常时停止补派，在途请求仍各自收尾和计量。
    stop = Event()

    def worker(entry):
        try:
            return execute_part(root, task, r, entry, stop)
        except Exception:
            stop.set()
            raise
        finally:
            connections.close_all()

    gaps = False
    error = None
    entries = iter(entries)
    pending = set()
    with ThreadPoolExecutor(max_workers=lanes) as pool:
        while True:
            while len(pending) < lanes and not stop.is_set():
                try:
                    entry = next(entries)
                except StopIteration:
                    break
                except Exception as exc:  # noqa: BLE001 - 读片失败也要等待在途调用收尾
                    stop.set()
                    error = exc
                    break
                if not stop.is_set():
                    pending.add(pool.submit(worker, entry))
            if not pending:
                break
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                exc = future.exception()
                if exc is None:
                    gaps |= future.result()
                else:
                    stop.set()
                    # 其他分片可能被停止标记拦下，优先保留触发停止的原因。
                    if error is None or getattr(error, "code", None) == "study_stopped":
                        error = exc
    if error is not None:
        raise error
    return gaps


def execute_study(node, task):
    r = one(m.StudyRun, owner_id=task.owner_id, task_id=task.id)
    entries = chapter_parts(r, task.input_refs, pending=True)
    lanes = study_lanes(task.input_refs.get("parallelism", 1))
    if lanes > 1:
        has_gaps = parallel_parts(node, task, r, entries, lanes)
    else:
        has_gaps = False
        for entry in entries:
            has_gaps |= execute_part(node, task, r, entry)
    if has_gaps:
        raise Problem(502, "study_no_findings")
    with actor(SYSTEM):
        t, _ = engine.current(node)
        if lanes > 1:
            # 子租约会刷新根节点版本。
            node.refresh_from_db()
        report = ensure(snapshot(t))
        engine.mark(t, "completed")
        change(node, status="completed", output_ref=str(report.id))


@api.post(R + "/exports")
def export_report(request, study_id: UUID, run_id: UUID, generation: int | None = None):
    from django.utils.timezone import now

    uid = request.user.id

    def write():
        data = report(request, study_id, run_id, generation)
        lines = ["# 拆书报告", data["summary"], f"覆盖章节数 {len(data['coverage'])}"]
        if stats := data["statistics"]:
            lines.append(
                f"已完成片段共 {stats['characters']} 个非空白字符，{stats['paragraphs']} 段，{stats['sentences']} 句，平均每句 {stats['mean_sentence_length']} 字。"
            )
        titles = dict(
            active(
                m.StudyChapter, owner_id=uid, version_id=run(uid, study_id, run_id).version_id
            ).values_list("chapter_key", "title")
        )
        for key in data["coverage"]:
            lines.append(f"- 已完成 {titles[UUID(key)]}")
        for gap in data["gaps"]:
            lines.append(
                f"- 未完成 {titles[UUID(str(gap['chapter_key']))]} 第 {gap['part_no']} 片（{gap['status']}）"
            )
        evidence_ids = {pk for row in data["findings"] for pk in row["evidence_ids"]}
        citations = (
            active(m.StudyEvidence, owner_id=uid, study_id=study_id, run_id=run_id)
            .only("id", "quote", "chapter_key", "range_start")
            .in_bulk(evidence_ids)
        )
        for row in data["findings"]:
            lines.extend(["", f"## {row['dimension']}"])
            label = {"observation": "原文观察", "inference": "推断"}.get(row["kind"], "依据不足")
            lines.append(f"{label}　{row['claim']}")
            if row["exercise"]:
                lines.append("练习　" + row["exercise"])
            for pk in row["evidence_ids"]:
                ev = ensure(citations.get(pk))
                lines.append(
                    f"> {ev.quote[:120]} （{titles[ev.chapter_key]}，{ev.chapter_key}，{ev.range_start}）"
                )
            if not row["evidence_ids"]:
                lines.append("缺少可核对的原文证据")
        expiry = now() + timedelta(days=1)
        f = store(uid, "\n".join(lines).encode(), "text/markdown", expiry)
        mf = add(
            m.BackupManifest,
            owner_id=uid,
            scope="personal",
            storage_key=f.storage_key,
            checksum=f.checksum,
            schema_version=1,
            verified_at=now(),
            entries=[{"study_id": str(study_id), "run_id": str(run_id)}],
        )
        job = add(
            m.ExportJob,
            owner_id=uid,
            scope="study",
            file_id=f.id,
            manifest_id=mf.id,
            status="completed",
            expires_at=expiry,
        )
        return {"id": job.id, "file_id": f.id, "expires_at": expiry}

    with actor(uid):
        ensure(active(m.Study, owner_id=uid, id=study_id).select_for_update().first())
        run(uid, study_id, run_id)
        return replay(request, {} if generation is None else {"generation": generation}, write)


@api.patch("/study-templates/{template_id}")
def new_template_version(request, template_id: UUID, data: Template):
    uid = request.user.id
    require(len(set(data.dimension_ids)) == len(data.dimension_ids))
    prev = one(m.StudyTemplate, owner_id=uid, id=template_id)
    with actor(uid):
        v = add(
            m.StudyTemplate,
            owner_id=uid,
            definition_id=prev.definition_id,
            version=prev.version + 1,
            title=data.title,
        )
        for i, pk in enumerate(data.dimension_ids, 1):
            one(m.StudyDimension, owner_id=uid, id=pk)
            add(
                m.StudyTemplateItem,
                owner_id=uid,
                template_version_id=v.id,
                dimension_version_id=pk,
                position=i,
            )
        return fields(v, "title version definition_id")


class Control(Input):
    expected_generation: int


def study_action(verb):
    @api.post(R + "/" + verb, operation_id="study_" + verb, url_name="study_" + verb)
    def action(request, study_id: UUID, run_id: UUID, data: Control):
        return control(
            request,
            study_id,
            run_id,
            Action(
                action="retry_node" if verb == "retry" else verb,
                expected_generation=data.expected_generation,
            ),
        )


for verb in ("pause", "resume", "cancel", "retry"):
    study_action(verb)
