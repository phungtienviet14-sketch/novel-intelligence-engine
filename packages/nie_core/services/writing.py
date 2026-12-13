"""Writing Project use cases. Each public function is one unit of work and commits itself."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Float, and_, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nie_core.config import Settings
from nie_core.db.models import (
    CanonCommit,
    Chapter,
    ChapterRevision,
    DecisionLog,
    Draft,
    Finding,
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
    DraftOut,
    FindingOut,
    HeldChapterOut,
    InvocationOut,
    ProfileOut,
    ProjectOut,
    ReleaseOut,
    RunOut,
    UsageOut,
    UsageRow,
    WritingProjectCreate,
    WritingProjectUpdate,
)
from nie_core.services.projects import slugify
from nie_core.writing import store
from nie_core.writing.export import ExportBook, ExportChapter, render
from nie_core.writing.gates import NOT_DISMISSABLE
from nie_core.writing.genres import get_genre
from nie_core.writing.prompts import CRITERIA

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
    if not held or "directions" in held:
        return None
    issues = list((held.get("flags") or {}).get("issues") or [])
    return HeldChapterOut(
        number=held["number"],
        title=held.get("title", ""),
        body=held.get("body", ""),
        issues=issues,
        can_accept=not any(i.get("blocking") and i.get("code") in NOT_DISMISSABLE for i in issues),
        facts=[f for f in held.get("facts") or [] if isinstance(f, str)],
        threads_opened=[t for t in held.get("threads_opened") or [] if isinstance(t, str)],
    )


def _run_out(run: WritingRun | None) -> RunOut | None:
    if run is None:
        return None
    return RunOut(
        held_chapter=_held_out(run),
        directions=(run.held_chapter_json or {}).get("directions"),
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
    scores = session.execute(
        select(
            *(func.avg(cast(Chapter.flags_json["scores"][key].astext, Float)) for key in CRITERIA)
        ).where(Chapter.project_id == project.id, Chapter.flags_json.has_key("scores"))
    ).one()
    return ProjectOut(
        genre=project.genre,
        archived_at=project.archived_at,
        overdue_threads=store.overdue_threads(session, project.id),
        avg_scores={k: round(float(v), 2) for k, v in zip(CRITERIA, scores, strict=True) if v},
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
        genre=data.genre,
        brief_json=brief,
        budget_usd=own,
        is_dry_run=settings.llm_provider == "mock",
    )
    session.add(project)
    session.commit()
    session.refresh(project)
    return overview(session, project, cap)


def list_projects(session: Session, ceiling: float, *, archived: bool = False) -> list[ProjectOut]:
    """Stories newest first; archived ones only when asked for."""
    query = select(WritingProject).order_by(WritingProject.created_at.desc())
    query = query.where(
        WritingProject.archived_at.is_not(None)
        if archived
        else WritingProject.archived_at.is_(None)
    )
    return [overview(session, p, ceiling) for p in session.scalars(query).all()]


def _has_active_run(session: Session, project_id: uuid.UUID) -> bool:
    return bool(
        session.scalar(
            select(func.count()).where(
                WritingRun.project_id == project_id, WritingRun.status.in_(_ACTIVE)
            )
        )
    )


def update_project(
    session: Session, settings: Settings, project_id: uuid.UUID, data: WritingProjectUpdate
) -> ProjectOut:
    project = get_project(session, project_id)
    if data.genre is not None and data.genre != project.genre:
        if project.bible_md or project.source_revision_id is not None:
            raise ConflictError("Bible đã viết theo thể loại cũ: không đổi thể loại được nữa.")
        project.genre = data.genre
    if data.title is not None:
        project.title = data.title
    if data.brief is not None:
        brief = {k: v for k, v in data.brief.model_dump().items() if v}
        if brief != project.brief_json and project.bible_md:
            raise ConflictError("Bible đã viết theo đề bài cũ: sửa bible thay vì sửa đề bài.")
        project.brief_json = brief
    if data.budget_usd is not None:
        project.budget_usd = Decimal(str(min(data.budget_usd, settings.llm_budget_usd)))
    session.commit()
    session.refresh(project)
    return overview(session, project, settings.llm_budget_usd)


def set_archived(
    session: Session, settings: Settings, project_id: uuid.UUID, archived: bool
) -> ProjectOut:
    project = get_project(session, project_id)
    if archived and _has_active_run(session, project_id):
        raise ConflictError("Đang có lượt chạy chưa kết thúc: dừng nó trước khi cất truyện.")
    project.archived_at = datetime.now(UTC) if archived else None
    session.commit()
    session.refresh(project)
    return overview(session, project, settings.llm_budget_usd)


def replace_bible(session: Session, project_id: uuid.UUID, bible_md: str) -> BibleOut:
    """The owner rewrites the bible. Chapters not yet written are planned again from it."""
    project = get_project(session, project_id)
    if _has_active_run(session, project_id):
        raise ConflictError("Đang có lượt chạy chưa kết thúc: dừng nó trước khi sửa bible.")
    if project.bible_md == bible_md:
        raise ConflictError("Không có gì thay đổi.")
    store.replace_bible(session, project_id, bible_md)
    store.add_decision(session, project_id, "bible_edited", "Chủ truyện sửa bible.")
    session.commit()
    return BibleOut(bible_md=project.bible_md, premise=project.chosen_premise_json)


def export_project(session: Session, project_id: uuid.UUID, fmt: str) -> tuple[bytes, str, str]:
    """The story in one file: (content, media type, file name)."""
    project = get_project(session, project_id)
    rows = session.scalars(
        select(Chapter).where(Chapter.project_id == project_id).order_by(Chapter.number)
    ).all()
    genre = get_genre(project.genre)
    book = ExportBook(
        id=str(project.id),
        slug=project.slug,
        title=project.title,
        genre=genre.key,
        genre_name=genre.name,
        description=str((project.chosen_premise_json or {}).get("logline") or ""),
        created_at=project.created_at,
        chapters=[
            ExportChapter(
                number=c.number,
                title=c.title,
                body=c.body,
                summary=c.summary or "",
                word_count=c.word_count,
                flagged=bool((c.flags_json or {}).get("accepted_with_flags")),
            )
            for c in rows
        ],
    )
    content, media, ext = render(book, fmt)
    return content, media, f"{project.slug}.{ext}"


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
            # SQL NULL, or a JSON null that older versions stored when they cleared it.
            or_(
                WritingRun.held_chapter_json.is_(None),
                func.jsonb_typeof(WritingRun.held_chapter_json) == "null",
            ),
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
    # Locked, so a worker's claim that is committing now is seen instead of overwritten.
    run = session.scalar(
        select(WritingRun)
        .where(WritingRun.project_id == project_id, WritingRun.status.in_(_ACTIVE))
        .with_for_update()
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
        canon_excluded=bool((chapter.flags_json or {}).get("accepted_with_flags"))
        and not (chapter.flags_json or {}).get("accepted_by_owner"),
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
    """Earlier texts of a chapter, newest first, numbered from 1.

    Revision rows are never deleted and are keyed by chapter number, so those older than the
    chapter itself belong to one that was removed and then written again under its number.
    """
    get_project(session, project_id)
    rows = session.scalars(
        select(ChapterRevision)
        .join(
            Chapter,
            (Chapter.project_id == ChapterRevision.project_id)
            & (Chapter.number == ChapterRevision.chapter_number),
        )
        .where(
            ChapterRevision.project_id == project_id,
            ChapterRevision.chapter_number == number,
            ChapterRevision.created_at > Chapter.created_at,
        )
        .order_by(ChapterRevision.revision.desc())
    ).all()
    return [
        ChapterRevisionOut.model_validate(row).model_copy(update={"revision": len(rows) - i})
        for i, row in enumerate(rows)
    ]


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


def _waiting_run(session: Session, project_id: uuid.UUID) -> WritingRun | None:
    return session.scalar(
        select(WritingRun)
        .where(
            WritingRun.project_id == project_id,
            WritingRun.status == RunStatus.WAITING_FOR_INPUT.value,
        )
        .with_for_update()
    )


def _resume(run: WritingRun) -> None:
    run.held_chapter_json = None
    run.status = RunStatus.QUEUED.value
    run.worker_id = None


def request_directions(session: Session, project_id: uuid.UUID) -> None:
    """Before the next chapter, offer ways forward and wait for the owner."""
    project = get_project(session, project_id)
    project.brief_json = {**(project.brief_json or {}), "choose_direction": True}
    session.commit()


def choose_direction(session: Session, project_id: uuid.UUID, pick: int, note: str) -> RunOut:
    get_project(session, project_id)
    run = _waiting_run(session, project_id)
    held = (run.held_chapter_json or {}) if run is not None else {}
    options = held.get("directions")
    if run is None or not options:
        raise NotFoundError("Không có hướng đi nào đang chờ chọn.")
    if pick >= len(options):
        raise ConflictError("Không có hướng đi này.")
    store.choose_direction(session, project_id, int(held["number"]), options[pick], note)
    store.add_decision(
        session, project_id, "direction_chosen", options[pick]["title"], int(held["number"])
    )
    _resume(run)
    session.commit()
    session.refresh(run)
    out = _run_out(run)
    assert out is not None
    return out


def retract_fact(
    session: Session, project_id: uuid.UUID, assertion_id: uuid.UUID
) -> list[ProfileOut]:
    get_project(session, project_id)
    if not store.retract_assertion(session, project_id, assertion_id):
        raise NotFoundError("Không có điều này trong hồ sơ.")
    session.commit()
    return list_profiles(session, project_id)


def resolve_held(session: Session, project_id: uuid.UUID, action: str, note: str = "") -> RunOut:
    """Owner decision on the chapter that failed review.

    ``accept`` takes it into canon; it is refused while a review has not happened. ``recheck``
    runs the review again on the same scenes. ``rewrite`` writes the chapter again. Either way
    the run is queued to continue.
    """
    get_project(session, project_id)
    run = _waiting_run(session, project_id)  # locked: a second decision waits and then finds none
    if run is None or "title" not in (run.held_chapter_json or {}):
        raise NotFoundError("Không có chương nào đang chờ quyết định.")
    assert run.held_chapter_json is not None
    number = int(run.held_chapter_json["number"])
    draft = _held_draft(session, project_id, run)
    run.held_chapter_json = None
    run.status = RunStatus.QUEUED.value
    run.worker_id = None
    store.add_decision(session, project_id, "held_resolved", f"Chủ truyện chọn: {action}", number)
    if action == "accept":
        try:
            store.approve_draft(session, draft)  # commits
        except store.ReviewBlocked as exc:
            session.rollback()
            raise ConflictError(
                "Giám khảo chưa kiểm duyệt được chương này nên chưa thể nhận. "
                "Hãy kiểm duyệt lại hoặc viết lại chương."
            ) from exc
    elif action == "recheck":
        store.close_drafts(session, project_id, number, "SUPERSEDED")
        store.clear_checkpoints(session, project_id, number)  # ask the judge again
    else:
        store.reject_draft(session, draft)
        store.clear_drafts(session, project_id, number)
        if note:
            store.add_plan_note(session, project_id, number, note)
    session.commit()
    session.refresh(run)
    out = _run_out(run)
    assert out is not None
    return out


def _held_draft(session: Session, project_id: uuid.UUID, run: WritingRun) -> Draft:
    """The draft behind a waiting run. A chapter held before drafts existed gets one now."""
    held = dict(run.held_chapter_json or {})
    number = int(held.pop("number"))
    draft_id = held.pop("draft_id", None)
    if draft_id is not None:
        draft = session.get(Draft, uuid.UUID(draft_id))
        if draft is not None and draft.status == "HUMAN_REVIEW":
            return draft
    new_id = store.save_draft(
        session,
        project_id,
        number,
        {"summary": "", "flags": {}, **held},
        status="HUMAN_REVIEW",
        release_id=run.release_id,
    )
    found = session.get(Draft, new_id)
    assert found is not None
    return found


def acknowledge_chapter(session: Session, project_id: uuid.UUID, number: int) -> ChapterOut:
    get_chapter(session, project_id, number)
    if not store.acknowledge_chapter(session, project_id, number):
        raise ConflictError("Chương này không có gì đang bị giữ lại.")
    store.add_decision(
        session, project_id, "chapter_acknowledged", "Chủ truyện công nhận nội dung.", number
    )
    session.commit()
    return get_chapter(session, project_id, number)


def list_profiles(session: Session, project_id: uuid.UUID) -> list[ProfileOut]:
    get_project(session, project_id)
    return [ProfileOut.model_validate(p) for p in store.profiles(session, project_id)]


def merge_profiles(
    session: Session, project_id: uuid.UUID, from_id: uuid.UUID, into_id: uuid.UUID
) -> list[ProfileOut]:
    get_project(session, project_id)
    try:
        store.merge_entities(session, project_id, from_id, into_id)
    except store.MergeRefused as exc:
        raise ConflictError("Không gộp được hai mục này.") from exc
    session.commit()
    return list_profiles(session, project_id)


def list_drafts(session: Session, project_id: uuid.UUID) -> list[DraftOut]:
    """What was reviewed and how it ended, newest first."""
    get_project(session, project_id)
    drafts = session.scalars(
        select(Draft)
        .where(Draft.project_id == project_id)
        .order_by(Draft.created_at.desc(), Draft.chapter_number.desc())
        .limit(200)
    ).all()
    findings: dict[uuid.UUID, list[FindingOut]] = {d.id: [] for d in drafts}
    for row in session.scalars(
        select(Finding).where(Finding.draft_id.in_(findings)).order_by(Finding.created_at)
    ):
        findings[row.draft_id].append(FindingOut.model_validate(row))
    return [
        DraftOut(
            id=d.id,
            chapter_number=d.chapter_number,
            status=d.status,
            title=str(d.payload_json.get("title", "")),
            draft_sha256=d.draft_sha256,
            created_at=d.created_at,
            decided_at=d.decided_at,
            findings=findings[d.id],
        )
        for d in drafts
    ]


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
