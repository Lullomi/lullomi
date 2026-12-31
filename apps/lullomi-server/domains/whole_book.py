"""独立全书分析的提交、读取、恢复与冻结来源校验。"""

import json
import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from django.core import signing
from django.db.models import Case, Count, Value, When
from ninja import Schema, Status
from pydantic import Field

from common.db import Problem, active, actor, change, digest, ensure, one, replay, require
from common.web import Input, api
from worker import engine

from . import models as m
from .connections import locked_profiles, permission, profile
from .studies import R, run, unpack

PATH = R + "/whole-book"
FORMAT = "whole-book-v1"
VOLUME = re.compile(r"^(?:#{1,4}\s+)?第[〇零一二三四五六七八九十百千万两\d]+卷(?:$|\s|[：:])")
DIMENSIONS = ["剧情结构与连载节奏", "人物与关系", "世界观与信息揭示", "伏笔与回收", "文风与写法"]
CANCELLABLE = ("queued", "running", "uncertain", "paused", "failed")


class WholeBookPreviewIn(Input):
    source_generation: int = Field(ge=1, strict=True)
    model_profile_id: UUID
    new_version: bool = False


class WholeBookConfirmIn(Input):
    preview_id: str = Field(min_length=1, max_length=4000)


class WholeBookActionIn(Input):
    expected_generation: int = Field(ge=1, strict=True)
    action: Literal["retry", "cancel"]
    review_id: str | None = Field(None, pattern="^[0-9a-f]{64}$")
    confirmed_repeat_cost: bool = Field(False, strict=True)


class WholeBookGap(Schema):
    chapter_key: UUID
    title: str
    ordinal: int
    part_no: int | None
    status: str


class WholeBookCoverage(Schema):
    total_chapters: int
    covered_chapters: int
    completed_parts: int
    gaps: list[WholeBookGap]


class WholeBookPricing(Schema):
    basis: Literal["unknown", "configured"]
    input_price: str | None
    output_price: str | None
    currency: str | None


class WholeBookPreview(Schema):
    eligible: bool
    reason: str | None
    preview_id: str | None
    source_report_id: UUID
    source_generation: int
    source_version: int
    source_version_id: UUID
    version: int
    coverage: WholeBookCoverage
    dimensions: list[str]
    model_name: str
    pricing: WholeBookPricing
    service_host: str | None
    segment_count: int
    planned_calls: int


class WholeBookJob(Schema):
    task_id: UUID
    status: str
    generation: int
    version: int
    source_report_id: UUID
    source_generation: int
    source_version: int
    source_version_id: UUID
    model_name: str
    queue_reason: str | None
    created_at: datetime


class WholeBookHistory(Schema):
    items: list[WholeBookJob]
    next_cursor: int | None


class WholeBookProgress(Schema):
    phase: Literal["preparing", "segment", "synthesis", "completed"]
    segments_completed: int
    segments_total: int
    synthesis_completed: int
    planned_calls: int
    stage: str | None


class WholeBookCitation(Schema):
    evidence_id: UUID
    finding_id: UUID
    chapter_key: UUID
    ordinal: int
    title: str


class WholeBookConclusion(Schema):
    dimension: str
    change: str | None
    method: str | None
    insufficient: bool
    references: list[WholeBookCitation]


class WholeBookClue(Schema):
    description: str
    status: Literal["paired", "open"]
    references: list[WholeBookCitation]


class WholeBookReport(Schema):
    overview: str | None
    overview_references: list[WholeBookCitation]
    findings: list[WholeBookConclusion]
    clues: list[WholeBookClue]


class WholeBookCall(Schema):
    call_id: UUID
    status: str
    model_name: str
    created_at: datetime


class WholeBookRecovery(Schema):
    review_id: str
    stage: str | None
    service_host: str | None
    repeat_cost: bool
    call: WholeBookCall | None


class WholeBookDetail(WholeBookJob):
    coverage: WholeBookCoverage
    dimensions: list[str]
    progress: WholeBookProgress
    recovery: WholeBookRecovery | None
    allowed_actions: list[str]
    report: WholeBookReport | None


def basis(r):
    return {
        "owner_id": r.owner_id,
        "study_id": r.study_id,
        "version_id": r.version_id,
        "run_id": r.id,
    }


def source(r, generation, report_id=None):
    frozen = one(
        m.StudyReport, **basis(r), generation=generation, **({"id": report_id} if report_id else {})
    )
    edition = one(m.StudyVersion, owner_id=r.owner_id, study_id=r.study_id, id=r.version_id)
    return frozen, edition


def source_ready(edition):
    return (
        edition.source_status == "available"
        and active(
            m.FileObject, owner_id=edition.owner_id, pk=edition.file_id, status="ready"
        ).exists()
    )


def validate_source(task):
    refs = task.input_refs
    r = run(task.owner_id, task.study_id, refs["run_id"])
    frozen, edition = source(r, refs["source_generation"], refs["source_report_id"])
    require(
        str(edition.id) == refs["version_id"]
        and edition.manifest_hash == refs["manifest_hash"]
        and frozen.lock_version == refs["report_lock_version"]
        and source_ready(edition),
        409,
        "whole_book_source_changed",
        "逐章报告或原书来源已不可用。",
    )
    return r, frozen


def directory(r, heartbeat=None):
    chapters = active(
        m.StudyChapter, owner_id=r.owner_id, study_id=r.study_id, version_id=r.version_id
    )
    # 只在数据库内按是否有正文分类，调用方不会读取正文或引文。
    rows = (
        chapters.annotate(
            contents=Case(
                When(text_ref__isnull=True, then=Value("missing")),
                When(text_ref__regex=r"^[[:space:]]*$", then=Value("blank")),
                default=Value("present"),
            )
        )
        .order_by("ordinal")
        .values("chapter_key", "ordinal", "title", "contents")
    )
    volume = None
    result = {}
    for row in rows.iterator():
        if heartbeat:
            heartbeat()
        if VOLUME.match(row["title"]):
            volume = {"ordinal": row["ordinal"], "title": row["title"]}
        if row["contents"] != "blank":
            key = row["chapter_key"] = str(row["chapter_key"])
            result[key] = row | {"volume": volume}
    return result


def coverage_for(r, frozen, chapters):
    data = frozen.coverage
    old = not isinstance(data, dict)
    covered = set(data if old else data["chapters"])
    gaps = {}
    if not old:
        task = one(m.Task, id=r.task_id, owner_id=r.owner_id, study_id=r.study_id)
        for gap in data["gaps"]:
            status = gap["status"]
            if (
                status == "running"
                and task.generation == frozen.generation
                and task.status == "uncertain"
            ):
                status = "uncertain"
            gaps.setdefault(str(gap["chapter_key"]), []).append(gap | {"status": status})
    missing = []
    for key, ch in chapters.items():
        identity = {k: ch[k] for k in ("chapter_key", "ordinal", "title")}
        parts = gaps.get(key)
        if parts:
            missing.extend(g | identity for g in parts)
        elif key not in covered or ch["contents"] == "missing":
            status = "source_missing" if ch["contents"] == "missing" else "not_selected"
            missing.append(identity | {"part_no": None, "status": status})
    # 分片编号在创建运行时固定。补跑可以改变状态，覆盖始终来自逐章报告快照。
    if not old and not missing:
        counts = dict(
            active(m.StudyItem, **basis(r))
            .filter(chapter_key__in=chapters)
            .values("chapter_key")
            .annotate(parts=Count("id"))
            .values_list("chapter_key", "parts")
        )
        missing = [
            {k: chapter[k] for k in ("chapter_key", "ordinal", "title")}
            | {"part_no": None, "status": "coverage_unverified"}
            for key, chapter in chapters.items()
            if not counts.get(UUID(key))
        ]
        if not missing and sum(counts.values()) > data["completed_parts"]:
            missing = [
                {k: chapter[k] for k in ("chapter_key", "ordinal", "title")}
                | {"part_no": None, "status": "coverage_unverified"}
                for chapter in chapters.values()
            ]
    return {
        "total_chapters": len(chapters),
        "covered_chapters": len(chapters) - len({g["chapter_key"] for g in missing}),
        "completed_parts": 0 if old else data["completed_parts"],
        "gaps": missing,
    }, old


def jobs(r):
    return active(
        m.Task,
        scope="study",
        kind="study",
        owner_id=r.owner_id,
        study_id=r.study_id,
        input_refs__whole_book=FORMAT,
        input_refs__run_id=str(r.id),
    )


def report_jobs(r, frozen):
    return jobs(r).filter(input_refs__source_report_id=str(frozen.id))


def identity(t):
    refs = t.input_refs
    return {
        "task_id": t.id,
        "status": t.status,
        "queue_reason": t.queue_reason,
        "generation": t.generation,
        "version": refs["analysis_version"],
        "created_at": t.created_at,
        **{
            k: refs[k]
            for k in (
                "source_report_id",
                "source_generation",
                "source_version",
                "source_version_id",
                "model_name",
            )
        },
    }


def report_access(uid, conn):
    """历史结果只依赖外发授权代次，模型运行参数和提示词可独立更新。"""
    pref = permission(uid)
    return digest(
        [
            conn.id,
            conn.endpoint_version,
            conn.authorized_version,
            pref.lock_version if pref else None,
        ]
    )


@api.get(PATH, response=WholeBookHistory, operation_id="whole_book_history")
def history(request, study_id: UUID, run_id: UUID, cursor: int = 0, limit: int = 50):
    r = run(request.user.id, study_id, run_id)
    permission(r.owner_id)
    require(0 <= cursor and 1 <= limit <= 100)
    rows = list(jobs(r).order_by("-created_at", "-id")[cursor : cursor + limit + 1])
    return {
        "items": [identity(t) for t in rows[:limit]],
        "next_cursor": cursor + limit if len(rows) > limit else None,
    }


@api.post(PATH + "/preview", response=WholeBookPreview, operation_id="whole_book_preview")
def preview(request, study_id: UUID, run_id: UUID, data: WholeBookPreviewIn):
    from worker.whole_book import make_plan

    uid = request.user.id
    r = run(uid, study_id, run_id)
    frozen, edition = source(r, data.source_generation)
    # 短事务内冻结展示内容、分段参数及授权，计算计划前释放配置锁。
    with actor(uid):
        engine.lock_author(uid)
        [(conn, model)] = locked_profiles(uid, {data.model_profile_id})
        read_access = report_access(uid, conn)
        access = engine.profile_access(uid, None, {"whole_book": FORMAT}, conn, model)
    chapters = directory(r)
    coverage, old = coverage_for(r, frozen, chapters)
    reason = (
        "source_unavailable"
        if not source_ready(edition)
        else "legacy_coverage"
        if old
        else "incomplete_coverage"
        if not chapters or coverage["gaps"]
        else None
    )
    existing = report_jobs(r, frozen)
    previous = existing.order_by("-created_at", "-id").first()
    number = previous.input_refs["analysis_version"] + 1 if previous and data.new_version else 1
    if (
        data.new_version
        and existing.filter(status__in=("queued", "running", "uncertain", "paused")).exists()
    ):
        reason = reason or "analysis_in_progress"
    price = model.input_price is not None and model.output_price is not None and model.currency
    pricing = {
        "basis": "configured" if price else "unknown",
        "currency": model.currency,
        "input_price": str(model.input_price) if model.input_price is not None else None,
        "output_price": str(model.output_price) if model.output_price is not None else None,
    }
    refs = {
        "whole_book": FORMAT,
        "run_id": str(r.id),
        "study_id": str(r.study_id),
        "source_report_id": str(frozen.id),
        "source_generation": frozen.generation,
        "version_id": str(edition.id),
        "source_version_id": str(edition.id),
        "source_version": edition.version,
        "report_lock_version": frozen.lock_version,
        "manifest_hash": edition.manifest_hash,
        "analysis_version": number,
        "model_profile_id": str(model.id),
        "model_name": model.model_name,
        "dimensions": DIMENSIONS,
        "coverage": coverage,
        "service_host": urlsplit(conn.endpoint).hostname,
        "report_access": read_access,
    }
    token = None
    refs.update(segment_count=0, planned_calls=0)
    if not reason:
        try:
            plan, size, planned_calls, _ = make_plan(r, frozen, chapters, conn.protocol, model)
        except Problem as exc:
            if exc.code not in ("required_context_too_long", "source_evidence_unverified"):
                raise
            reason = exc.code
        else:
            refs.update(
                segment_count=len(plan),
                context_chars=size,
                planned_calls=planned_calls,
                plan_hash=digest(plan),
            )
            if not planned_calls:
                reason = "no_citable_evidence"
            else:
                token = signing.dumps([str(uid), refs, access, pricing], salt=FORMAT, compress=True)
    keys = (
        "source_report_id",
        "source_generation",
        "source_version",
        "source_version_id",
        "model_name",
        "dimensions",
        "coverage",
        "service_host",
        "segment_count",
        "planned_calls",
    )
    return {k: refs[k] for k in keys} | {
        "eligible": reason is None,
        "reason": reason,
        "preview_id": token,
        "version": number,
        "pricing": pricing,
    }


@api.post(PATH, response={202: WholeBookJob}, operation_id="whole_book_start")
def start(request, study_id: UUID, run_id: UUID, data: WholeBookConfirmIn):
    uid = request.user.id

    def perform():
        author_id, refs, access, pricing = unpack(data.preview_id, FORMAT)
        require(
            author_id == str(uid)
            and refs["run_id"] == str(run_id)
            and refs["study_id"] == str(study_id),
            409,
            "invalid_preview",
        )
        frozen, edition = source(r, refs["source_generation"], refs["source_report_id"])
        require(
            frozen.lock_version == refs["report_lock_version"]
            and edition.manifest_hash == refs["manifest_hash"]
            and source_ready(edition),
            409,
            "invalid_preview",
        )
        existing = report_jobs(r, frozen)
        previous = existing.filter(input_refs__analysis_version=refs["analysis_version"]).first()
        if previous:
            # 已有任务只返回原回执。此分支不会再次派发或变更模型目标。
            return identity(previous)
        require(
            not existing.filter(status__in=("queued", "running", "uncertain", "paused")).exists(),
            409,
            "whole_book_in_progress",
            "当前已有全书分析任务，请先查看该任务。",
        )
        [(conn, model)] = locked_profiles(uid, {refs["model_profile_id"]})
        require(
            refs["service_host"] == urlsplit(conn.endpoint).hostname
            and access == engine.profile_access(uid, None, refs, conn, model),
            409,
            "invalid_preview",
        )
        require(
            (pricing["input_price"], pricing["output_price"], pricing["currency"])
            == (
                str(model.input_price) if model.input_price is not None else None,
                str(model.output_price) if model.output_price is not None else None,
                model.currency,
            ),
            409,
            "invalid_preview",
        )
        task = engine.submit(
            uid,
            refs,
            "study",
            digest([FORMAT, frozen.id, refs["analysis_version"]]),
            study=study_id,
            expected_access=access,
        )
        return identity(task)

    with actor(uid):
        engine.lock_author(uid)
        r = run(uid, study_id, run_id)
        permission(uid)
        # 与删除及目录换版串行，冻结报告仍可在原书合法换版后读取。
        ensure(active(m.Study, owner_id=uid, pk=study_id).select_for_update(no_key=True).first())
        return Status(202, replay(request, data.model_dump(), perform))


def stage_nodes(t):
    return active(
        m.NodeRun, owner_id=t.owner_id, task_id=t.id, node_path__startswith="study/whole/"
    )


def recovery_for(t):
    if t.status not in ("failed", "uncertain"):
        return None
    nodes = stage_nodes(t)
    stages = nodes.exclude(node_path__in=nodes.filter(status="completed").values("node_path"))
    node = stages.order_by("-generation", "-created_at", "-id").first()
    call = None
    if node:
        call = (
            active(m.ModelCall, owner_id=t.owner_id, node_run_id=node.id)
            .order_by("-created_at", "-id")
            .values("call_id", "status", "model_name", "created_at")
            .first()
        )
        if (
            call
            and call["status"] == "running"
            and node.lease_until
            and node.lease_until > engine.now()
        ):
            return None
        # 更早的尝试可能已经外发，而最近一次在发出前失败。
        if not call:
            call = (
                active(
                    m.ModelCall,
                    owner_id=t.owner_id,
                    node_run_id__in=stages.filter(node_path=node.node_path).values("id"),
                )
                .order_by("-created_at", "-id")
                .values("call_id", "status", "model_name", "created_at")
                .first()
            )
    stage = node.node_path if node else None
    return {
        "stage": stage,
        "call": call,
        "repeat_cost": call is not None,
        "service_host": t.input_refs["service_host"],
        "review_id": digest([t.id, t.generation, t.status, stage, call]),
    }


@api.get(PATH + "/{task_id}", response=WholeBookDetail, operation_id="whole_book_detail")
def detail(request, study_id: UUID, run_id: UUID, task_id: UUID):
    r = run(request.user.id, study_id, run_id)
    t = ensure(jobs(r).filter(pk=task_id).first())
    permission(r.owner_id)
    validate_source(t)
    refs = t.input_refs
    stages = stage_nodes(t)
    done = stages.filter(status="completed")
    segment_count = done.filter(node_path__startswith="study/whole/segment/").count()
    synthesis_count = done.count() - segment_count
    active_stage = (
        stages.filter(generation=t.generation, status="running")
        .order_by("-created_at", "-id")
        .first()
    )
    recovery = recovery_for(t)
    result = None
    if t.status == "completed":
        conn, _ = profile(r.owner_id, refs["model_profile_id"])
        require(
            refs.get("report_access") == report_access(r.owner_id, conn),
            409,
            "authorization_changed",
        )
        root = one(
            m.NodeRun,
            owner_id=r.owner_id,
            task_id=t.id,
            generation=t.generation,
            node_path="study",
            status="completed",
            output_ref__isnull=False,
        )
        result = json.loads(root.output_ref)
    phase = (
        "completed"
        if result
        else "synthesis"
        if segment_count == refs["segment_count"]
        else "segment"
        if active_stage or segment_count
        else "preparing"
    )
    actions = ["cancel"] if t.status in CANCELLABLE else []
    if recovery:
        actions.insert(0, "retry")
    return identity(t) | {
        "coverage": refs["coverage"],
        "dimensions": refs["dimensions"],
        "report": result,
        "allowed_actions": actions,
        "recovery": recovery,
        "progress": {
            "phase": phase,
            "segments_completed": segment_count,
            "segments_total": refs["segment_count"],
            "synthesis_completed": synthesis_count,
            "planned_calls": refs["planned_calls"],
            "stage": active_stage.node_path if active_stage else None,
        },
    }


@api.post(PATH + "/{task_id}/actions", response=WholeBookJob, operation_id="whole_book_action")
def action(request, study_id: UUID, run_id: UUID, task_id: UUID, data: WholeBookActionIn):
    uid = request.user.id

    def perform():
        t = engine.locked_task(task_id)
        require(t.generation == data.expected_generation, 409, "invalid_transition")
        if data.action == "cancel":
            require(t.status in CANCELLABLE, 409, "invalid_transition")
            engine.mark(t, "cancelled")
        else:
            engine.validate(t)
            review = recovery_for(t)
            require(
                review and review["review_id"] == data.review_id,
                409,
                "study_review_changed",
                "调用记录已变化或仍在处理中，请刷新后核对。",
            )
            require(
                not review["repeat_cost"] or data.confirmed_repeat_cost,
                422,
                "study_repeat_cost_unconfirmed",
                "请确认重新发送可能产生重复计费。",
            )
            engine.check_queue_capacity(uid)
            engine.event(
                t,
                "whole_book_reconciled",
                {"stage": review["stage"], "repeat_cost": review["repeat_cost"]},
            )
            change(
                t, status="queued", generation=t.generation + 1, queue_reason="waiting_for_worker"
            )
            engine.enqueue(t)
        return identity(t)

    with actor(uid):
        engine.lock_author(uid)
        r = run(uid, study_id, run_id)
        ensure(jobs(r).filter(pk=task_id).first())
        return replay(request, data.model_dump(), perform)
