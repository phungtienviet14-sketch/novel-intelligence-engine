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
    Chapter,
    DecisionLog,
    LlmUsage,
    SourceChapter,
    SourceNote,
    WritingProject,
    WritingRun,
)
from nie_core.domain.enums import RunStatus, WritingStatus
from nie_core.errors import ConflictError, NotFoundError
from nie_core.llm.budget import effective_budget
from nie_core.schemas.writing import (
    BibleOut,
    ChapterItem,
    ChapterOut,
    DecisionOut,
    ProjectOut,
    RunOut,
    UsageOut,
    UsageRow,
    WritingProjectCreate,
)
from nie_core.services.projects import slugify

_ACTIVE = (RunStatus.QUEUED.value, RunStatus.RUNNING.value)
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


def _run_out(run: WritingRun | None) -> RunOut | None:
    if run is None:
        return None
    return RunOut(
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
        select(func.coalesce(func.sum(LlmUsage.usd), 0)).where(LlmUsage.project_id == project.id)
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


def start_run(session: Session, project_id: uuid.UUID, chapters: int) -> RunOut:
    first = get_project(session, project_id).first_chapter
    if not first <= chapters < first + MAX_CHAPTERS_PER_RUN:
        raise ConflictError(
            f"Truyện này viết từ chương {first}. Nhập số từ {first} đến "
            f"{first + MAX_CHAPTERS_PER_RUN - 1}."
        )
    run = WritingRun(project_id=project_id, target_chapters=chapters)
    session.add(run)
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
    if run.status == RunStatus.QUEUED.value:
        run.status = RunStatus.CANCELLED.value
        run.finished_at = func.now()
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


def usage(session: Session, project_id: uuid.UUID, ceiling: float) -> UsageOut:
    project = get_project(session, project_id)
    rows = session.execute(
        select(
            LlmUsage.role,
            LlmUsage.model,
            func.count(),
            func.sum(LlmUsage.tokens_in),
            func.sum(LlmUsage.tokens_out),
            func.sum(LlmUsage.usd),
        )
        .where(LlmUsage.project_id == project_id)
        .group_by(LlmUsage.role, LlmUsage.model)
        .order_by(LlmUsage.role)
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
