"""Writing Project use cases. Each public function is one unit of work and commits itself."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nie_core.config import Settings
from nie_core.db.models import (
    CanonCommit,
    Chapter,
    ChapterRevision,
    DecisionLog,
    HarnessRelease,
    ModelInvocation,
    SourceChapter,
    SourceNote,
    WritingProject,
    WritingRun,
)
from nie_core.domain.enums import RunStatus, WritingStatus
from nie_core.errors import ConflictError, NotFoundError
from nie_core.llm.budget import effective_budget
from nie_core.llm.rights import has_active_grant
from nie_core.schemas.writing import (
    BibleOut,
    CanonCommitOut,
    ChapterCorrection,
    ChapterItem,
    ChapterOut,
    ChapterRevisionOut,
    DecisionOut,
    HeldChapterOut,
    InvocationOut,
    ProjectOut,
    ReleaseOut,
    RunOut,
    UsageOut,
    UsageRow,
    WritingProjectCreate,
)
from nie_core.services.projects import slugify
from nie_core.writing import store

_ACTIVE = (
    RunStatus.QUEUED.value,
    RunStatus.RUNNING.value,
    RunStatus.WAITING_FOR_INPUT.value,
)
MAX_CHAPTERS_PER_RUN = 500


def _unique_slug(session: Session, title: str) -> str:
    base = slugify(title) or "truyen"
    slug = base
    for _ in range(8):
        taken = session.scalar(select(func.count()).where(WritingProject.slug == slug)) or 0
        if not taken:
            return slug
        slug = f"{base[:55].strip('-')}-{uuid.uuid4().hex[:4]}"
    return f"truyen-{uuid.uuid4().hex[:12]}"


def get_project(session: Session, project_id: uuid.UUID) -> WritingProject:
    project = session.get(WritingProject, project_id)
    if project is None:
        raise NotFoundError("Không tìm thấy truyện.")
    return project


def _latest_run(session: Session, project_id: uuid.UUID) -> WritingRun | None:
    return session.scalar(
        select(WritingRun)
        .where(WritingRun.project_id == project_id)
        .order_by(WritingRun.created_at.desc())
        .limit(1)
    )


def _held_out(run: WritingRun) -> HeldChapterOut | None:
    held = run.held_chapter_json
    if not held:
        return None
    return HeldChapterOut(
        number=held["number"],
        title=held.get("title", ""),
        body=held.get("body", ""),
        issues=list((held.get("flags") or {}).get("issues") or []),
    )


def _run_out(run: WritingRun | None) -> RunOut | None:
    if run is None:
        return None
    return RunOut(
        held_chapter=_held_out(run),
        id=run.id,
        status=run.status,
        target_chapters=run.target_chapters,
        cancel_requested=run.cancel_requested,
        error=run.error,
        heartbeat_at=run.heartbeat_at,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


def _source_progress(session: Session, project: WritingProject) -> tuple[int, int]:
    """Chapters in the book being continued, and how many of them have been read."""
    if project.source_revision_id is None:
        return 0, 0
    total = session.scalar(
        select(func.count()).where(SourceChapter.revision_id == project.source_revision_id)
    )
    read = session.scalar(
        select(func.count(func.distinct(SourceChapter.number)))
        .join(
            SourceNote,
            and_(
                SourceNote.revision_id == SourceChapter.revision_id,
                SourceNote.level == 0,
                SourceChapter.number.between(SourceNote.first_chapter, SourceNote.last_chapter),
            ),
        )
        .where(SourceChapter.revision_id == project.source_revision_id)
    )
    return int(total or 0), int(read or 0)


def overview(session: Session, project: WritingProject, ceiling: float) -> ProjectOut:
    spent = session.scalar(
        select(func.coalesce(func.sum(ModelInvocation.cost_usd), 0)).where(
            ModelInvocation.project_id == project.id
        )
    )
    chapters, words = session.execute(
        select(func.count(), func.coalesce(func.sum(Chapter.word_count), 0)).where(
            Chapter.project_id == project.id
        )
    ).one()
    flagged = session.scalar(
        select(func.count()).where(
            Chapter.project_id == project.id,
            Chapter.flags_json["accepted_with_flags"].astext == "true",
        )
    )
    source_total, source_read = _source_progress(session, project)
    return ProjectOut(
        first_chapter=project.first_chapter,
        source_chapters=source_total,
        source_read=source_read,
        id=project.id,
        slug=project.slug,
        title=project.title,
        status=project.status,
        budget_usd=effective_budget(project.budget_usd, ceiling),
        spent_usd=float(spent or 0),
        chapters_written=int(chapters),
        flagged_chapters=int(flagged or 0),
        words_total=int(words),
        bible_ready=bool(project.bible_md),
        run=_run_out(_latest_run(session, project.id)),
        created_at=project.created_at,
    )


def create_project(session: Session, settings: Settings, data: WritingProjectCreate) -> ProjectOut:
    cap = settings.llm_budget_usd
    own = Decimal(str(min(data.budget_usd, cap))) if data.budget_usd else None
    brief = {k: v for k, v in data.brief.model_dump().items() if v}
    project = WritingProject(
        slug=_unique_slug(session, data.title),
        title=data.title.strip(),
        brief_json=brief,
        budget_usd=own,
        is_dry_run=settings.llm_provider == "mock",
    )
    session.add(project)
    session.commit()
    session.refresh(project)
    return overview(session, project, cap)


def list_projects(session: Session, ceiling: float) -> list[ProjectOut]:
    projects = session.scalars(select(WritingProject).order_by(WritingProject.created_at.desc()))
    return [overview(session, p, ceiling) for p in projects.all()]


def project_overview(session: Session, project_id: uuid.UUID, ceiling: float) -> ProjectOut:
    return overview(session, get_project(session, project_id), ceiling)


def start_run(
    session: Session, project_id: uuid.UUID, chapters: int, *, provider: str | None = None
) -> RunOut:
    """Queue a run, or resume the one waiting for rights.

    ``provider`` is the external host the run would send to; None when nothing leaves.
    """
    first = get_project(session, project_id).first_chapter
    if not first <= chapters < first + MAX_CHAPTERS_PER_RUN:
        raise ConflictError(
            f"Truyện này viết từ chương {first}. Nhập số từ {first} đến "
            f"{first + MAX_CHAPTERS_PER_RUN - 1}."
        )
    if provider is not None and not has_active_grant(session, project_id, provider):
        raise ConflictError(
            f"Chưa có quyền gửi nội dung truyện này tới '{provider}'. Ghi quyền trước đã."
        )
    run = session.scalar(
        select(WritingRun)
        .where(
            WritingRun.project_id == project_id,
            WritingRun.status == RunStatus.WAITING_FOR_INPUT.value,
            WritingRun.held_chapter_json.is_(None),
        )
        .with_for_update()
    )
    if run is None:
        run = WritingRun(project_id=project_id, target_chapters=chapters)
        session.add(run)
    else:  # it stopped for lack of rights; scene drafts written so far are reused
        run.target_chapters = chapters
        run.status = RunStatus.QUEUED.value
        run.worker_id = None
        run.error = None
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError("Truyện này đang có một lượt chạy chưa kết thúc.") from exc
    session.refresh(run)
    out = _run_out(run)
    assert out is not None
    return out


def cancel_run(
    session: Session, project_id: uuid.UUID, *, stale_seconds: float | None = None
) -> RunOut:
    """Stop the active run.

    A queued run is cancelled at once. A running run is asked to stop and does so at its next
    LLM call; if no worker has touched it for ``stale_seconds`` (the worker is gone) it is
    cancelled right away, otherwise the project would stay locked with no way to start again.
    """
    project = get_project(session, project_id)
    run = session.scalar(
        select(WritingRun).where(
            WritingRun.project_id == project_id, WritingRun.status.in_(_ACTIVE)
        )
    )
    if run is None:
        raise NotFoundError("Không có lượt chạy nào đang hoạt động.")
    if run.status in (RunStatus.QUEUED.value, RunStatus.WAITING_FOR_INPUT.value):
        run.status = RunStatus.CANCELLED.value
        run.finished_at = func.now()
        project.status = WritingStatus.IDLE.value
    else:
        run.cancel_requested = True
        abandoned = stale_seconds is not None and bool(
            session.scalar(
                select(
                    WritingRun.heartbeat_at < func.now() - timedelta(seconds=stale_seconds)
                ).where(WritingRun.id == run.id)
            )
        )
        if abandoned:
            run.status = RunStatus.CANCELLED.value
            run.finished_at = func.now()
            project.status = WritingStatus.IDLE.value
    session.commit()
    session.refresh(run)
    out = _run_out(run)
    assert out is not None
    return out


def _chapter_item(chapter: Chapter) -> ChapterItem:
    flags = chapter.flags_json or {}
    return ChapterItem(
        number=chapter.number,
        title=chapter.title,
        word_count=chapter.word_count,
        accepted_with_flags=bool(flags.get("accepted_with_flags")),
        issue_count=len(flags.get("issues") or []),
        created_at=chapter.created_at,
    )


def list_chapters(session: Session, project_id: uuid.UUID) -> list[ChapterItem]:
    get_project(session, project_id)
    rows = session.scalars(
        select(Chapter).where(Chapter.project_id == project_id).order_by(Chapter.number)
    )
    return [_chapter_item(c) for c in rows.all()]


def get_chapter(session: Session, project_id: uuid.UUID, number: int) -> ChapterOut:
    get_project(session, project_id)
    chapter = session.scalar(
        select(Chapter).where(Chapter.project_id == project_id, Chapter.number == number)
    )
    if chapter is None:
        raise NotFoundError("Chương chưa được viết.")
    item = _chapter_item(chapter)
    return ChapterOut(
        **item.model_dump(),
        body=chapter.body,
        summary=chapter.summary,
        issues=list((chapter.flags_json or {}).get("issues") or []),
    )


def correct_chapter(
    session: Session, project_id: uuid.UUID, number: int, change: ChapterCorrection
) -> ChapterOut:
    before = get_chapter(session, project_id, number)
    if change.body == before.body and change.title in (None, before.title):
        raise ConflictError("Không có gì thay đổi.")
    store.correct_chapter(
        session,
        project_id,
        number,
        body=change.body,
        title=change.title,
        reason=change.reason,
    )
    store.add_decision(
        session, project_id, "chapter_corrected", change.reason or "Chủ truyện sửa chữ.", number
    )
    session.commit()
    return get_chapter(session, project_id, number)


def chapter_revisions(
    session: Session, project_id: uuid.UUID, number: int
) -> list[ChapterRevisionOut]:
    """Earlier texts of a chapter, newest first."""
    get_project(session, project_id)
    rows = session.scalars(
        select(ChapterRevision)
        .where(ChapterRevision.project_id == project_id, ChapterRevision.chapter_number == number)
        .order_by(ChapterRevision.revision.desc())
    )
    return [ChapterRevisionOut.model_validate(row) for row in rows]


def canon_commits(session: Session, project_id: uuid.UUID) -> list[CanonCommitOut]:
    """How the canon came to be, newest first."""
    get_project(session, project_id)
    rows = session.scalars(
        select(CanonCommit)
        .where(CanonCommit.project_id == project_id)
        .order_by(CanonCommit.seq.desc())
        .limit(1000)
    )
    return [CanonCommitOut.model_validate(row) for row in rows]


def list_decisions(session: Session, project_id: uuid.UUID, limit: int = 100) -> list[DecisionOut]:
    get_project(session, project_id)
    rows = session.scalars(
        select(DecisionLog)
        .where(DecisionLog.project_id == project_id)
        .order_by(DecisionLog.id.desc())
        .limit(limit)
    )
    return [
        DecisionOut(
            id=r.id,
            chapter_number=r.chapter_number,
            kind=r.kind,
            detail=r.detail,
            created_at=r.created_at,
        )
        for r in rows.all()
    ]


def chapter_trace(session: Session, project_id: uuid.UUID, number: int) -> list[InvocationOut]:
    """Every model call made while working on one chapter, oldest first."""
    get_project(session, project_id)
    rows = session.scalars(
        select(ModelInvocation)
        .where(ModelInvocation.project_id == project_id, ModelInvocation.chapter_number == number)
        .order_by(ModelInvocation.created_at, ModelInvocation.attempt_no)
    )
    return [InvocationOut.model_validate(row) for row in rows]


def get_release(session: Session, release_id: str) -> ReleaseOut:
    release = session.get(HarnessRelease, release_id)
    if release is None:
        raise NotFoundError("Không tìm thấy bản phát hành.")
    return ReleaseOut.model_validate(release)


def usage(session: Session, project_id: uuid.UUID, ceiling: float) -> UsageOut:
    project = get_project(session, project_id)
    rows = session.execute(
        select(
            ModelInvocation.role,
            ModelInvocation.model_requested,
            func.count(),
            func.sum(ModelInvocation.tokens_in),
            func.sum(ModelInvocation.tokens_out),
            func.sum(ModelInvocation.cost_usd),
        )
        # attempts that were billed, or may have been
        .where(
            ModelInvocation.project_id == project_id,
            ModelInvocation.status.in_(("OK", "OUTCOME_UNKNOWN")),
        )
        .group_by(ModelInvocation.role, ModelInvocation.model_requested)
        .order_by(ModelInvocation.role)
    ).all()
    out = [
        UsageRow(
            role=r[0],
            model=r[1],
            calls=int(r[2]),
            tokens_in=int(r[3] or 0),
            tokens_out=int(r[4] or 0),
            usd=float(r[5] or 0),
        )
        for r in rows
    ]
    return UsageOut(
        total_usd=round(sum(r.usd for r in out), 6),
        budget_usd=effective_budget(project.budget_usd, ceiling),
        rows=out,
    )


def bible(session: Session, project_id: uuid.UUID) -> BibleOut:
    project = get_project(session, project_id)
    return BibleOut(bible_md=project.bible_md, premise=project.chosen_premise_json)


def resolve_held(session: Session, project_id: uuid.UUID, action: str) -> RunOut:
    """Owner decision on the chapter that failed review.

    ``accept`` commits it as it is (flagged); ``rewrite`` discards it and its scene drafts so
    the chapter is written again. Either way the run is queued to continue.
    """
    get_project(session, project_id)
    run = session.scalar(
        select(WritingRun).where(
            WritingRun.project_id == project_id,
            WritingRun.status == RunStatus.WAITING_FOR_INPUT.value,
        )
    )
    if run is None or not run.held_chapter_json:
        raise NotFoundError("Không có chương nào đang chờ quyết định.")
    held = dict(run.held_chapter_json)
    number = int(held["number"])
    if action == "accept":
        flags = dict(held["flags"])
        flags["accepted_with_flags"] = True
        flags["accepted_by_owner"] = True
        store.commit_chapter(
            session,
            project_id=project_id,
            number=number,
            title=held["title"],
            body=held["body"],
            summary=held["summary"],
            facts=held.get("facts"),
            threads_opened=held.get("threads_opened"),
            threads_closed=held.get("threads_closed"),
            flags=flags,
            approval_mode="HUMAN",
            release_id=run.release_id,
        )
    else:
        store.clear_drafts(session, project_id, number)
    store.add_decision(session, project_id, "held_resolved", f"Chủ truyện chọn: {action}", number)
    run.held_chapter_json = None
    run.status = RunStatus.QUEUED.value
    run.worker_id = None
    session.commit()
    session.refresh(run)
    out = _run_out(run)
    assert out is not None
    return out


def reject_chapter(session: Session, project_id: uuid.UUID, number: int) -> None:
    """Take the latest chapter out of the canon so it can be written again."""
    get_project(session, project_id)
    active = session.scalar(
        select(func.count()).where(
            WritingRun.project_id == project_id, WritingRun.status.in_(_ACTIVE)
        )
    )
    if active:
        raise ConflictError("Đang có lượt chạy chưa kết thúc: dừng nó trước khi loại chương.")
    last = session.scalar(select(func.max(Chapter.number)).where(Chapter.project_id == project_id))
    if last is None or number != last:
        raise ConflictError("Chỉ loại được chương cuối cùng đã viết.")
    store.reject_chapter(session, project_id, number)
    store.add_decision(session, project_id, "chapter_rejected", "Chủ truyện loại chương.", number)
    session.commit()
