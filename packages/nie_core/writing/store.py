"""Persistence for the writing pipeline.

Functions take a Session and do not commit, except ``commit_chapter`` which is the one
atomic canon commit.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import count
from typing import Any

from sqlalchemy import ColumnElement, Select, case, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from nie_core.db.models import (
    Approval,
    Assertion,
    CallCheckpoint,
    CanonBranch,
    CanonCommit,
    CanonFact,
    CanonThread,
    Chapter,
    ChapterPlan,
    ChapterRevision,
    DecisionLog,
    Draft,
    Entity,
    EntityAlias,
    EntityMerge,
    EvidenceRef,
    Finding,
    PlanningArtifact,
    SceneDraft,
    SourceChapter,
    WritingProject,
    WritingRun,
)
from nie_core.llm.types import LeaseLost
from nie_core.writing.gates import NOT_DISMISSABLE
from nie_core.writing.knowledge import norm
from nie_core.writing.state import Claim, canonical_predicate
from nie_core.writing.text import words

SOURCE_TAIL_CHARS = 2500
CANON_FACT_WINDOW = 120  # recent facts given to the model; older ones are pinned only by name
DEFAULT_SCENE_LENGTH = "800-1200"  # words asked of the writer for one scene
MAX_FACTS_PER_CHAPTER = 30
MAX_THREADS_PER_CHAPTER = 10
MAX_THREADS_IN_PROMPT = 60
MIN_CLOSE_MATCH_CHARS = 8


# The one person who runs this machine; there is no login.
OWNER = "owner"


@dataclass(frozen=True, slots=True)
class Canon:
    summaries: list[tuple[int, str]]
    facts: list[str]
    threads: list[str]
    tail: str
    scene_length: str = DEFAULT_SCENE_LENGTH
    # Arc and volume summaries for chapters older than the summary window, oldest first.
    history: list[str] = field(default_factory=list)


def scene_length_for(chapter_words: float) -> str:
    """A scene target that keeps a continuation near the book's own chapter length.

    A chapter has 3-4 scenes and the writer overshoots, hence a quarter of the chapter.
    """
    low = min(900, max(400, round(chapter_words / 400) * 100))
    return f"{low}-{low + 200}"


def _clean_list(items: Any, limit: int, max_len: int = 400) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:max_len])
        if len(out) >= limit:
            break
    return out


def _same_thread(closed: str, thread: str) -> bool:
    """Exact (case-insensitive) match, or one contains the other when long enough.

    The length floor stops a stray word such as "bí" from closing every open thread.
    """
    a, b = closed.casefold(), thread.casefold()
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return len(shorter) >= MIN_CLOSE_MATCH_CHARS and shorter in longer


def _flagged_chapters(project_id: uuid.UUID) -> Select[int]:
    return select(Chapter.number).where(
        Chapter.project_id == project_id,
        Chapter.flags_json["accepted_with_flags"].astext == "true",
        func.coalesce(Chapter.flags_json["accepted_by_owner"].astext, "false") != "true",
    )


def _clean_facts(project_id: uuid.UUID) -> tuple[ColumnElement[bool], ...]:
    """Facts that may be given to a model.

    A chapter with flags that no owner took on failed review, so nothing it claims is canon. Its rows are
    kept and filtered out when read. Canon read from a source book belongs to no row in
    ``chapters`` and always passes.
    """
    return (
        CanonFact.project_id == project_id,
        CanonFact.source_chapter.not_in(_flagged_chapters(project_id)),
    )


def _open_threads(project_id: uuid.UUID) -> tuple[ColumnElement[bool], ...]:
    """Open story threads, by the same rule as :func:`_clean_facts`.

    A flagged chapter neither opens nor closes a thread: one it "closed" is still open.
    """
    flagged = _flagged_chapters(project_id)
    return (
        CanonThread.project_id == project_id,
        CanonThread.opened_chapter.not_in(flagged),
        or_(CanonThread.closed_chapter.is_(None), CanonThread.closed_chapter.in_(flagged)),
    )


def canon_snapshot(
    session: Session,
    project_id: uuid.UUID,
    upto: int,
    *,
    max_summaries: int = 25,
    max_facts: int = CANON_FACT_WINDOW,
    max_threads: int = MAX_THREADS_IN_PROMPT,
) -> Canon:
    history, covered, _ = _memory(session, project_id, upto, max_summaries)
    # With history the window starts where it ends, so no chapter falls between the two.
    room = min(upto - 1 - covered, max_summaries + ARC_CHAPTERS) if history else max_summaries
    rows = session.execute(
        select(Chapter.number, Chapter.summary)
        .where(Chapter.project_id == project_id, Chapter.number < upto, Chapter.number > covered)
        .order_by(Chapter.number.desc())
        .limit(max(room, 0))
    ).all()
    facts = session.scalars(
        select(CanonFact.fact)
        .where(*_clean_facts(project_id), CanonFact.source_chapter < upto)
        .order_by(CanonFact.source_chapter.desc(), CanonFact.created_at.desc(), CanonFact.id.desc())
        .limit(max_facts)
    ).all()
    threads = session.scalars(
        select(CanonThread.thread)
        .where(*_open_threads(project_id), CanonThread.opened_chapter < upto)
        .order_by(CanonThread.opened_chapter.desc(), CanonThread.created_at.desc(), CanonThread.id)
        .limit(max_threads)
    ).all()
    tail = session.scalar(
        select(Chapter.body)
        .where(Chapter.project_id == project_id, Chapter.number < upto)
        .order_by(Chapter.number.desc())
        .limit(1)
    )
    summaries = [(r[0], r[1]) for r in reversed(rows)]
    ending = (tail or "")[-800:]
    scene_length = DEFAULT_SCENE_LENGTH
    project = session.get(WritingProject, project_id)
    if project is not None and project.source_revision_id is not None:
        recent = (
            select(SourceChapter.word_count)
            .where(SourceChapter.revision_id == project.source_revision_id)
            .order_by(SourceChapter.number.desc())
            .limit(100)
            .subquery()
        )
        average = session.scalar(select(func.avg(recent.c.word_count)))
        scene_length = scene_length_for(float(average or 0))
        # A continuation: the last chapters of the book come before the first written one.
        room = max_summaries - len(summaries)
        if room > 0:
            saved = (project.chosen_premise_json or {}).get("source_summaries") or []
            earlier = [(int(n), str(s)) for n, s in saved if int(n) < upto]
            summaries = earlier[-room:] + summaries
        if not tail:
            last = session.scalar(
                select(SourceChapter.body)
                .where(SourceChapter.revision_id == project.source_revision_id)
                .order_by(SourceChapter.number.desc())
                .limit(1)
            )
            ending = (last or "")[-SOURCE_TAIL_CHARS:]
    return Canon(
        summaries=summaries,
        facts=list(reversed(facts)),
        threads=list(reversed(threads)),
        tail=ending,
        scene_length=scene_length,
        history=history,
    )


def get_chapter(session: Session, project_id: uuid.UUID, number: int) -> Chapter | None:
    return session.scalar(
        select(Chapter).where(Chapter.project_id == project_id, Chapter.number == number)
    )


def load_plan(session: Session, project_id: uuid.UUID, number: int) -> dict[str, Any] | None:
    row = session.scalar(
        select(ChapterPlan).where(
            ChapterPlan.project_id == project_id, ChapterPlan.number == number
        )
    )
    if row is None:
        return None
    return {
        "number": row.number,
        "title": row.title,
        "purpose": row.purpose,
        "scenes": row.scenes_json,
        "ending_hook": row.ending_hook,
        "state_change": row.state_change,
    }


def last_plan_number(session: Session, project_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.max(ChapterPlan.number), 0)).where(
                ChapterPlan.project_id == project_id
            )
        )
        or 0
    )


def save_plans(session: Session, project_id: uuid.UUID, chapters: list[dict[str, Any]]) -> None:
    for ch in chapters:
        session.execute(
            pg_insert(ChapterPlan)
            .values(
                project_id=project_id,
                number=ch["number"],
                title=ch["title"],
                purpose=ch["purpose"],
                scenes_json=ch["scenes"],
                ending_hook=ch["ending_hook"],
                state_change=ch["state_change"],
            )
            .on_conflict_do_nothing(index_elements=["project_id", "number"])
        )


def scene_drafts(session: Session, project_id: uuid.UUID, number: int) -> dict[int, str]:
    rows = session.execute(
        select(SceneDraft.scene_index, SceneDraft.text).where(
            SceneDraft.project_id == project_id, SceneDraft.chapter_number == number
        )
    ).all()
    return {r[0]: r[1] for r in rows}


def _hold_lease(session: Session, lease: tuple[uuid.UUID, int]) -> str | None:
    """Lock the run row and check this worker still owns it; returns the run's release.

    A worker whose lease was taken over can no longer write: raises LeaseLost after rolling
    back. The lock lasts until the caller commits.
    """
    current = session.execute(
        select(WritingRun.lease_epoch, WritingRun.release_id)
        .where(WritingRun.id == lease[0])
        .with_for_update()
    ).one_or_none()
    if current is None or current[0] != lease[1]:
        session.rollback()
        raise LeaseLost()
    return current[1]


def save_scene_draft(
    session: Session,
    project_id: uuid.UUID,
    number: int,
    index: int,
    text: str,
    lease: tuple[uuid.UUID, int] | None = None,
) -> None:
    if lease is not None:
        _hold_lease(session, lease)
    stmt = pg_insert(SceneDraft).values(
        project_id=project_id, chapter_number=number, scene_index=index, text=text
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["project_id", "chapter_number", "scene_index"],
            set_={"text": stmt.excluded.text},
        )
    )


def add_decision(
    session: Session, project_id: uuid.UUID, kind: str, detail: str, chapter: int | None = None
) -> None:
    session.add(
        DecisionLog(project_id=project_id, chapter_number=chapter, kind=kind[:40], detail=detail)
    )


def clear_checkpoints(session: Session, project_id: uuid.UUID, number: int) -> None:
    """Forget the answers received for this chapter: the next attempt asks again."""
    session.execute(
        delete(CallCheckpoint).where(
            CallCheckpoint.project_id == project_id, CallCheckpoint.chapter_number == number
        )
    )


def clear_drafts(session: Session, project_id: uuid.UUID, number: int) -> None:
    clear_checkpoints(session, project_id, number)
    session.execute(
        delete(SceneDraft).where(
            SceneDraft.project_id == project_id, SceneDraft.chapter_number == number
        )
    )


class ReviewBlocked(RuntimeError):
    """The draft still has a finding that stops it from becoming canon."""


def _sha(*parts: Any) -> str:
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def save_draft(
    session: Session,
    project_id: uuid.UUID,
    number: int,
    payload: dict[str, Any],
    *,
    status: str,
    release_id: str | None = None,
    lease: tuple[uuid.UUID, int] | None = None,
) -> uuid.UUID:
    """Keep a reviewed chapter and its findings. Replaces any open draft. The caller commits."""
    if lease is not None:
        _hold_lease(session, lease)
    close_drafts(session, project_id, number, "SUPERSEDED")
    keys = ("summary", "facts", "threads_opened", "threads_closed", "knowledge")
    delta = [payload.get(k) for k in keys]
    draft = Draft(
        project_id=project_id,
        chapter_number=number,
        status=status,
        payload_json=payload,
        draft_sha256=_sha(str(payload["title"])[:300], payload["body"]),
        delta_sha256=_sha(*delta),
        release_id=release_id,
    )
    session.add(draft)
    session.flush()
    for issue in (payload.get("flags") or {}).get("issues") or []:
        session.add(
            Finding(
                draft_id=draft.id,
                code=str(issue.get("code", ""))[:80],
                severity="BLOCKER" if issue.get("blocking") else "WARNING",
                detail=str(issue.get("detail", "")),
            )
        )
    return draft.id


def close_drafts(session: Session, project_id: uuid.UUID, number: int, status: str) -> None:
    session.execute(
        update(Draft)
        .where(
            Draft.project_id == project_id,
            Draft.chapter_number == number,
            Draft.status.in_(("REVIEWING", "HUMAN_REVIEW")),
        )
        .values(status=status, decided_at=func.now())
    )


def _open_blockers(session: Session, draft_id: uuid.UUID) -> list[str]:
    return list(
        session.scalars(
            select(Finding.code).where(
                Finding.draft_id == draft_id,
                Finding.severity == "BLOCKER",
                Finding.status == "OPEN",
            )
        )
    )


def _record_approval(session: Session, draft: Draft, decision: str) -> None:
    session.add(
        Approval(
            draft_id=draft.id,
            decision=decision,
            draft_sha256=draft.draft_sha256,
            delta_sha256=draft.delta_sha256,
            actor=OWNER,
        )
    )


def reject_draft(session: Session, draft: Draft) -> None:
    """The owner turns a draft down. The caller commits."""
    _record_approval(session, draft, "REJECT")
    draft.status = "REJECTED"
    draft.decided_at = func.now()


def approve_draft(session: Session, draft: Draft) -> bool:
    """The owner takes a held draft into canon despite its findings.

    Findings that stand for a review that never happened cannot be dismissed.
    Commits, like :func:`commit_chapter`.
    """
    stuck = sorted(set(_open_blockers(session, draft.id)) & NOT_DISMISSABLE)
    if stuck:
        raise ReviewBlocked(", ".join(stuck))
    session.execute(
        update(Finding)
        .where(Finding.draft_id == draft.id, Finding.status == "OPEN")
        .values(status="DISMISSED_BY_USER", reason="Chủ truyện nhận chương này.")
    )
    _record_approval(session, draft, "APPROVE")
    payload = dict(draft.payload_json)
    return commit_chapter(
        session,
        project_id=draft.project_id,
        number=draft.chapter_number,
        title=payload["title"],
        body=payload["body"],
        summary=payload.get("summary", ""),
        facts=payload.get("facts"),
        threads_opened=payload.get("threads_opened"),
        threads_closed=payload.get("threads_closed"),
        flags={**(payload.get("flags") or {}), "accepted_by_owner": True},
        approval_mode="HUMAN",
        release_id=draft.release_id,
        draft_id=draft.id,
        knowledge=payload.get("knowledge"),
        thread_due=payload.get("thread_due"),
    )


def acknowledge_chapter(session: Session, project_id: uuid.UUID, number: int) -> bool:
    """The owner takes the facts of a chapter that was written with flags. The caller commits.

    Returns False when there is no such chapter or nothing of it is held back.
    """
    chapter = session.scalar(
        select(Chapter)
        .where(Chapter.project_id == project_id, Chapter.number == number)
        .with_for_update()
    )
    if chapter is None:
        return False
    flags = dict(chapter.flags_json or {})
    if not flags.get("accepted_with_flags") or flags.get("accepted_by_owner"):
        return False
    chapter.flags_json = {**flags, "accepted_by_owner": True}
    record_commit(
        session,
        project_id,
        kind="DECISION",
        approval_mode="HUMAN",
        content=f"{chapter.title}\n{chapter.body}",
        chapter_number=number,
    )
    return True


def record_commit(
    session: Session,
    project_id: uuid.UUID,
    *,
    kind: str,
    approval_mode: str,
    content: str,
    chapter_number: int | None = None,
    release_id: str | None = None,
    draft_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Add the next commit to the story's branch. The caller commits with the change itself."""
    session.execute(
        pg_insert(CanonBranch)
        .values(
            project_id=project_id,
            kind=select(
                case(
                    (WritingProject.source_revision_id.is_(None), "ORIGINAL"),
                    else_="CONTINUATION",
                )
            )
            .where(WritingProject.id == project_id)
            .scalar_subquery(),
        )
        .on_conflict_do_nothing(index_elements=["project_id", "name"])
    )
    # Locks the branch row until the transaction ends, so sequence numbers cannot collide.
    branch_id, seq = session.execute(
        update(CanonBranch)
        .where(CanonBranch.project_id == project_id, CanonBranch.name == "main")
        .values(head_seq=CanonBranch.head_seq + 1)
        .returning(CanonBranch.id, CanonBranch.head_seq)
    ).one()
    parent = session.scalar(
        select(CanonCommit.id).where(CanonCommit.branch_id == branch_id, CanonCommit.seq == seq - 1)
    )
    commit_id = uuid.uuid4()
    session.add(
        CanonCommit(
            id=commit_id,
            project_id=project_id,
            branch_id=branch_id,
            seq=seq,
            parent_commit_id=parent,
            kind=kind,
            approval_mode=approval_mode,
            approved_by=OWNER if approval_mode == "HUMAN" else None,
            chapter_number=chapter_number,
            release_id=release_id,
            draft_id=draft_id,
            content_sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        )
    )
    session.flush()  # what the commit adds points at it
    return commit_id


def commit_chapter(
    session: Session,
    *,
    project_id: uuid.UUID,
    number: int,
    title: str,
    body: str,
    summary: str,
    facts: Any,
    threads_opened: Any,
    threads_closed: Any,
    flags: dict[str, Any],
    lease: tuple[uuid.UUID, int] | None = None,
    approval_mode: str = "AUTO_GATED",
    release_id: str | None = None,
    draft_id: uuid.UUID | None = None,
    knowledge: dict[str, Any] | None = None,
    thread_due: dict[str, int] | None = None,
) -> bool:
    """Atomically store the chapter, its canon deltas and clear its drafts.

    Idempotent: returns False (and changes nothing) when the chapter already exists.
    Any failure rolls the whole commit back.
    """
    try:
        if lease is not None:
            run_release = _hold_lease(session, lease)
            release_id = release_id or run_release
        inserted = session.execute(
            pg_insert(Chapter)
            .values(
                project_id=project_id,
                number=number,
                title=title[:300],
                body=body,
                word_count=len(words(body)),
                summary=summary,
                flags_json=flags,
            )
            .on_conflict_do_nothing(index_elements=["project_id", "number"])
            .returning(Chapter.id)
        ).scalar_one_or_none()
        if inserted is None:
            session.rollback()
            return False

        # Compare with clean canon only: what a flagged chapter claimed must not stop a later
        # chapter from establishing it, or the claim would stay hidden for good.
        known = {
            f.lower()
            for f in session.scalars(select(CanonFact.fact).where(*_clean_facts(project_id)))
        }
        for fact in _clean_list(facts, MAX_FACTS_PER_CHAPTER):
            if fact.lower() not in known:
                known.add(fact.lower())
                session.add(CanonFact(project_id=project_id, fact=fact, source_chapter=number))
        # Threads that were open before this chapter; only these can be closed by it.
        open_threads = session.execute(
            select(CanonThread.id, CanonThread.thread).where(*_open_threads(project_id))
        ).all()
        open_keys = {text.casefold() for _, text in open_threads}
        for thread in _clean_list(threads_opened, MAX_THREADS_PER_CHAPTER):
            if thread.casefold() not in open_keys:  # the model often re-announces a thread
                open_keys.add(thread.casefold())
                due = _due_for(thread, thread_due, number)
                session.add(
                    CanonThread(
                        project_id=project_id,
                        thread=thread,
                        opened_chapter=number,
                        due_chapter=due,
                    )
                )
        to_close = {
            thread_id
            for closed in _clean_list(threads_closed, MAX_THREADS_PER_CHAPTER)
            for thread_id, text in open_threads
            if _same_thread(closed, text)
        }
        if to_close:
            session.execute(
                update(CanonThread)
                .where(CanonThread.id.in_(to_close))
                .values(closed_chapter=number)
            )
        if draft_id is not None:
            # populate_existing: a draft the caller already loaded must show what the lock waited for
            draft = session.get(Draft, draft_id, with_for_update=True, populate_existing=True)
            if draft is None or draft.status not in ("REVIEWING", "HUMAN_REVIEW"):
                raise ReviewBlocked("bản nháp không còn mở")
            if draft.draft_sha256 != _sha(title[:300], body):
                raise ReviewBlocked("nội dung khác với bản đã kiểm duyệt")
            if _open_blockers(session, draft_id):
                raise ReviewBlocked("còn lỗi chặn")
            draft.status = "ACCEPTED"
            draft.decided_at = func.now()
        commit_id = record_commit(
            session,
            project_id,
            draft_id=draft_id,
            kind="CHAPTER",
            approval_mode=approval_mode,
            content=f"{title[:300]}\n{body}",
            chapter_number=number,
            release_id=release_id,
        )
        if knowledge:
            _insert_knowledge(session, project_id, number, commit_id, knowledge)
        clear_drafts(session, project_id, number)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise


MAX_THREAD_DELAY = 200  # a thread "due in 5000 chapters" has no due date


def _due_for(thread: str, thread_due: dict[str, int] | None, number: int) -> int | None:
    """The chapter a new thread should be paid off by: ``number`` plus the judge's estimate."""
    if not thread_due:
        return None
    wanted = norm(thread)
    for text, after in thread_due.items():
        if norm(str(text)) == wanted:
            try:
                delay = int(after)
            except (TypeError, ValueError):
                return None
            return number + delay if 0 < delay <= MAX_THREAD_DELAY else None
    return None


def due_threads(
    session: Session, project_id: uuid.UUID, first: int, last: int, limit: int = 8
) -> list[str]:
    """Open threads whose due chapter falls on or before ``last`` (overdue ones first)."""
    rows = session.execute(
        select(CanonThread.thread, CanonThread.due_chapter)
        .where(
            *_open_threads(project_id),
            CanonThread.opened_chapter < first,
            CanonThread.due_chapter.is_not(None),
            CanonThread.due_chapter <= last,
        )
        .order_by(CanonThread.due_chapter, CanonThread.created_at)
        .limit(limit)
    ).all()
    return [f"{thread} (hạn chương {due})" for thread, due in rows]


OVERDUE_GRACE = 20  # chapters past its due date before a thread counts as forgotten


def overdue_threads(session: Session, project_id: uuid.UUID) -> int:
    """Open threads more than OVERDUE_GRACE chapters past due, measured from the last chapter."""
    last = session.scalar(
        select(func.coalesce(func.max(Chapter.number), 0)).where(Chapter.project_id == project_id)
    )
    return int(
        session.scalar(
            select(func.count()).where(
                *_open_threads(project_id),
                CanonThread.due_chapter.is_not(None),
                CanonThread.due_chapter < int(last or 0) - OVERDUE_GRACE,
            )
        )
        or 0
    )


def reject_chapter(session: Session, project_id: uuid.UUID, number: int) -> None:
    """Remove a committed chapter and everything it added to the canon.

    Facts it introduced are deleted, threads it opened are deleted and threads it closed are
    opened again, so the next attempt starts from the canon as it was before the chapter.
    """
    chapter = session.scalar(
        select(Chapter).where(Chapter.project_id == project_id, Chapter.number == number)
    )
    if chapter is not None:
        commit_id = record_commit(
            session,
            project_id,
            kind="RETCON",
            approval_mode="HUMAN",
            content=f"{chapter.title}\n{chapter.body}",
            chapter_number=number,
        )
        session.execute(
            update(Assertion)
            .where(
                Assertion.project_id == project_id,
                Assertion.chapter_number == number,
                Assertion.retracted_commit_id.is_(None),
            )
            .values(retracted_commit_id=commit_id)
        )
    session.execute(
        delete(CanonFact).where(
            CanonFact.project_id == project_id, CanonFact.source_chapter == number
        )
    )
    session.execute(
        delete(CanonThread).where(
            CanonThread.project_id == project_id, CanonThread.opened_chapter == number
        )
    )
    session.execute(
        update(CanonThread)
        .where(CanonThread.project_id == project_id, CanonThread.closed_chapter == number)
        .values(closed_chapter=None)
    )
    clear_drafts(session, project_id, number)
    session.execute(
        delete(Chapter).where(Chapter.project_id == project_id, Chapter.number == number)
    )


def correct_chapter(
    session: Session,
    project_id: uuid.UUID,
    number: int,
    *,
    body: str,
    title: str | None = None,
    reason: str = "",
) -> bool:
    """Change a committed chapter's text, keeping what it said. The caller commits.

    The canon facts and threads stay as they are: this is for fixing wording, not events.
    Returns False when the chapter does not exist.
    """
    chapter = session.scalar(
        select(Chapter)
        .where(Chapter.project_id == project_id, Chapter.number == number)
        .with_for_update()
    )
    if chapter is None:
        return False
    previous = session.scalar(
        select(func.count())
        .select_from(ChapterRevision)
        .where(ChapterRevision.project_id == project_id, ChapterRevision.chapter_number == number)
    )
    session.add(
        ChapterRevision(
            project_id=project_id,
            chapter_number=number,
            revision=(previous or 0) + 1,
            title=chapter.title,
            body=chapter.body,
            reason=reason[:300],
        )
    )
    chapter.body = body
    chapter.title = (title or chapter.title)[:300]
    chapter.word_count = len(words(body))
    record_commit(
        session,
        project_id,
        kind="CORRECTION",
        approval_mode="HUMAN",
        content=f"{chapter.title}\n{body}",
        chapter_number=number,
    )
    return True


def seed_canon(
    session: Session,
    project_id: uuid.UUID,
    *,
    chapter: int,
    facts: list[str],
    threads: list[str],
) -> None:
    """Canon a continuation starts from, read out of the source book. The caller commits."""
    for fact in facts:
        session.add(CanonFact(project_id=project_id, fact=fact, source_chapter=chapter))
    for thread in threads:
        session.add(CanonThread(project_id=project_id, thread=thread, opened_chapter=chapter))
    if facts or threads:
        record_commit(
            session,
            project_id,
            kind="IMPORT",
            approval_mode="IMPORT",
            content="\n".join(sorted([*facts, *threads])),
        )


# ---------------------------------------------------------------------- people and places
@dataclass(frozen=True, slots=True)
class Fact:
    id: uuid.UUID
    predicate: str
    value: str
    chapter_number: int
    quote: str


@dataclass(frozen=True, slots=True)
class Profile:
    id: uuid.UUID
    type: str
    name: str
    aliases: list[str]
    facts: list[Fact]


def _merge_targets(session: Session, project_id: uuid.UUID) -> dict[uuid.UUID, uuid.UUID]:
    rows = session.execute(
        select(EntityMerge.from_id, EntityMerge.into_id).where(EntityMerge.project_id == project_id)
    )
    return {row.from_id: row.into_id for row in rows}


def _resolve(entity_id: uuid.UUID, merges: dict[uuid.UUID, uuid.UUID]) -> uuid.UUID:
    seen = {entity_id}
    while entity_id in merges:
        entity_id = merges[entity_id]
        if entity_id in seen:  # merge_entities refuses loops; a stored one must not hang a reader
            break
        seen.add(entity_id)
    return entity_id


def _rejected_commits(project_id: uuid.UUID) -> Select[uuid.UUID]:
    """Commits of a chapter that was rejected since: what they added is no longer canon.

    A rejection is a RETCON commit for the chapter number, later in the branch than the commit
    that added the rows. A chapter written again under that number commits after the RETCON.
    """
    added = aliased(CanonCommit)
    retcon = aliased(CanonCommit)
    return (
        select(added.id)
        .where(added.project_id == project_id, added.chapter_number.is_not(None))
        .where(
            exists().where(
                retcon.project_id == added.project_id,
                retcon.kind == "RETCON",
                retcon.chapter_number == added.chapter_number,
                retcon.seq > added.seq,
            )
        )
    )


def _stamps(session: Session) -> Iterator[datetime]:
    """Strictly increasing times for rows written in one transaction.

    ``created_at`` defaults to the transaction's start, so rows of one chapter would tie and
    their order would be left to the sort.
    """
    base = session.scalar(select(func.clock_timestamp()))
    assert base is not None
    for i in count():
        yield base + timedelta(microseconds=i)


def _alias_index(session: Session, project_id: uuid.UUID) -> dict[str, uuid.UUID]:
    merges = _merge_targets(session, project_id)
    rows = session.execute(
        select(EntityAlias.alias_norm, EntityAlias.entity_id)
        .where(
            EntityAlias.project_id == project_id,
            EntityAlias.added_commit_id.not_in(_rejected_commits(project_id)),
        )
        .order_by(EntityAlias.created_at)
    )
    index: dict[str, uuid.UUID] = {}
    for row in rows:
        index.setdefault(row.alias_norm, _resolve(row.entity_id, merges))
    return index


def _insert_knowledge(
    session: Session,
    project_id: uuid.UUID,
    number: int,
    commit_id: uuid.UUID,
    knowledge: dict[str, Any],
) -> None:
    """Add what a verified delta says. Names already known keep their entity."""
    index = _alias_index(session, project_id)
    stamps = _stamps(session)
    owner = {"project_id": project_id, "added_commit_id": commit_id}
    for item in knowledge.get("entities") or []:
        names = [item["name"], *item.get("aliases", [])]
        entity_id = next((index[norm(n)] for n in names if norm(n) in index), None)
        display = entity_id is None
        if entity_id is None:
            entity_id = uuid.uuid4()
            session.add(
                Entity(
                    id=entity_id,
                    type=item["type"],
                    chapter_number=number,
                    created_at=next(stamps),
                    **owner,
                )
            )
            session.flush()
        for name in names:
            if norm(name) not in index:
                index[norm(name)] = entity_id
                session.add(
                    EntityAlias(
                        entity_id=entity_id,
                        alias=name,
                        alias_norm=norm(name),
                        is_display=display,
                        created_at=next(stamps),
                        **owner,
                    )
                )
                display = False
    session.flush()
    # What each entity says now, as the profile shows it: the value last stated before this
    # chapter. A state that returns to an older value is news; the same value again is not.
    merges = _merge_targets(session, project_id)
    latest: dict[tuple[uuid.UUID, str], str] = {}
    for row in session.scalars(
        select(Assertion)
        .where(
            Assertion.project_id == project_id,
            Assertion.retracted_commit_id.is_(None),
            Assertion.chapter_number < number,
            Assertion.chapter_number.not_in(_flagged_chapters(project_id)),
        )
        .order_by(Assertion.chapter_number, Assertion.created_at)
    ):
        latest[(_resolve(row.entity_id, merges), norm(row.predicate))] = norm(row.value)
    for item in knowledge.get("assertions") or []:
        entity_id = index.get(norm(item["subject"]))
        if entity_id is None:
            continue
        key = (entity_id, norm(item["predicate"]))
        if latest.get(key) == norm(item["value"]):
            continue
        latest[key] = norm(item["value"])
        assertion_id = uuid.uuid4()
        session.add(
            Assertion(
                id=assertion_id,
                entity_id=entity_id,
                predicate=item["predicate"],
                value=item["value"],
                chapter_number=number,
                created_at=next(stamps),
                **owner,
            )
        )
        session.flush()
        session.add(
            EvidenceRef(assertion_id=assertion_id, quote=item["quote"], chapter_number=number)
        )


def profiles(session: Session, project_id: uuid.UUID, upto: int | None = None) -> list[Profile]:
    """Everyone and everything the clean chapters before ``upto`` say something about."""
    merges = _merge_targets(session, project_id)
    where = [
        Assertion.project_id == project_id,
        Assertion.retracted_commit_id.is_(None),
        Assertion.chapter_number.not_in(_flagged_chapters(project_id)),
    ]
    if upto is not None:
        where.append(Assertion.chapter_number < upto)
    rows = session.execute(
        select(Assertion, EvidenceRef.quote)
        .join(EvidenceRef, EvidenceRef.assertion_id == Assertion.id)
        .where(*where)
        .order_by(Assertion.chapter_number, Assertion.created_at)
    ).all()
    facts: dict[uuid.UUID, list[Fact]] = {}
    for assertion, quote in rows:
        facts.setdefault(_resolve(assertion.entity_id, merges), []).append(
            Fact(
                assertion.id, assertion.predicate, assertion.value, assertion.chapter_number, quote
            )
        )
    names: dict[uuid.UUID, list[tuple[bool, str]]] = {}
    for alias in session.scalars(
        select(EntityAlias)
        .where(
            EntityAlias.project_id == project_id,
            EntityAlias.added_commit_id.not_in(_rejected_commits(project_id)),
        )
        .order_by(EntityAlias.created_at)
    ):
        target = _resolve(alias.entity_id, merges)
        # a merged-away entity gives its names but not the display name
        display = alias.is_display and target == alias.entity_id
        names.setdefault(target, []).append((display, alias.alias))
    out = []
    for entity in session.scalars(
        select(Entity)
        .where(Entity.id.in_(facts))
        .order_by(Entity.chapter_number, Entity.created_at)
    ):
        known = sorted(names.get(entity.id, []), key=lambda pair: not pair[0])
        out.append(
            Profile(
                id=entity.id,
                type=entity.type,
                name=known[0][1] if known else "?",
                aliases=[alias for _, alias in known[1:]],
                facts=facts[entity.id],
            )
        )
    return out


def _named_in(name: str, haystack: str) -> bool:
    """``name`` stands alone in ``haystack`` (both already :func:`norm`-ed).

    Whole words only: a one-syllable name such as "An" must not match "ban" or "lan tỏa".
    """
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", haystack) is not None


def character_notes(
    session: Session,
    project_id: uuid.UUID,
    upto: int,
    mentions: str,
    limit: int = 40,
    *,
    known: list[Profile] | None = None,
) -> list[str]:
    """The latest state of everyone named in ``mentions``, one line each, for the prompt."""
    haystack = norm(mentions)
    lines: list[str] = []
    for profile in known if known is not None else profiles(session, project_id, upto):
        if not any(_named_in(norm(n), haystack) for n in (profile.name, *profile.aliases)):
            continue
        latest = {canonical_predicate(f.predicate): f for f in profile.facts}
        stated = "; ".join(f"{key}: {f.value} (ch.{f.chapter_number})" for key, f in latest.items())
        lines.append(f"Hồ sơ {profile.name}: {stated}")
    return lines[:limit]


def pinned_facts(
    session: Session,
    project_id: uuid.UUID,
    upto: int,
    mentions: str,
    *,
    window: int = CANON_FACT_WINDOW,
    limit: int = 20,
    known: list[Profile] | None = None,
) -> list[str]:
    """Older facts, past the recent window, that mention someone the plan names.

    The recent window forgets by age; a person who has a profile and is named in this chapter's plan
    keeps their old facts (a scar, a debt) in front of the model. Same filter and order as the window
    (:func:`canon_snapshot`), oldest first, and each line says it is old.
    """
    if limit <= 0:
        return []
    haystack = norm(mentions)
    names = [
        norm(n)
        for profile in (known if known is not None else profiles(session, project_id, upto))
        for n in (profile.name, *profile.aliases)
        if _named_in(norm(n), haystack)
    ]
    if not names:
        return []
    older = session.execute(
        select(CanonFact.fact, CanonFact.source_chapter)
        .where(*_clean_facts(project_id), CanonFact.source_chapter < upto)
        .order_by(CanonFact.source_chapter.desc(), CanonFact.created_at.desc(), CanonFact.id.desc())
        .offset(window)
    ).all()
    hits: list[tuple[str, int]] = []
    for fact, number in older:
        text = norm(fact)
        if any(_named_in(n, text) for n in names):
            hits.append((fact, number))
            if len(hits) == limit:
                break
    return [f"(cũ, ch.{number}) {fact}" for fact, number in reversed(hits)]


class MergeRefused(ValueError):
    """The two cannot be merged: unknown, the same one, or already one."""


def merge_entities(
    session: Session, project_id: uuid.UUID, from_id: uuid.UUID, into_id: uuid.UUID
) -> None:
    """The owner says two entries are one. The caller commits."""
    # Lock the branch first: a merge made at the same moment is then seen below, not raced.
    session.execute(
        select(CanonBranch.id)
        .where(CanonBranch.project_id == project_id, CanonBranch.name == "main")
        .with_for_update()
    ).first()
    found = set(
        session.scalars(
            select(Entity.id).where(
                Entity.project_id == project_id, Entity.id.in_((from_id, into_id))
            )
        )
    )
    merges = _merge_targets(session, project_id)
    if found != {from_id, into_id} or from_id in merges or _resolve(into_id, merges) == from_id:
        raise MergeRefused("không gộp được hai mục này")
    commit_id = record_commit(
        session,
        project_id,
        kind="CORRECTION",
        approval_mode="HUMAN",
        content=f"merge {from_id} -> {into_id}",
    )
    session.add(
        EntityMerge(
            from_id=from_id, into_id=into_id, project_id=project_id, added_commit_id=commit_id
        )
    )


# ---------------------------------------------------------------------- planning
def save_options(
    session: Session, project_id: uuid.UUID, number: int, options: list[dict[str, str]]
) -> None:
    session.add(
        PlanningArtifact(
            project_id=project_id,
            kind="DIRECTIONS",
            chapter_number=number,
            content_json={"options": options},
        )
    )


def choose_direction(
    session: Session, project_id: uuid.UUID, number: int, option: dict[str, str], note: str
) -> None:
    """Make the picked direction part of the bible; chapters not yet written are planned again."""
    project = session.get(WritingProject, project_id, with_for_update=True)
    assert project is not None
    chosen = f"{option['title']}: {option['summary']}"
    if note:
        chosen += f"\nÝ của chủ truyện: {note}"
    project.bible_md = (
        f"{project.bible_md or ''}\n\n## Hướng đã chọn từ chương {number}\n{chosen}".strip()
    )
    project.brief_json = {
        k: v for k, v in (project.brief_json or {}).items() if k != "choose_direction"
    }
    session.execute(
        delete(ChapterPlan).where(
            ChapterPlan.project_id == project_id, ChapterPlan.number >= number
        )
    )
    # Scenes and answers written from the old plan would be reused and ignore the new direction.
    session.execute(
        delete(CallCheckpoint).where(
            CallCheckpoint.project_id == project_id, CallCheckpoint.chapter_number >= number
        )
    )
    session.execute(
        delete(SceneDraft).where(
            SceneDraft.project_id == project_id, SceneDraft.chapter_number >= number
        )
    )
    session.add(
        PlanningArtifact(
            project_id=project_id,
            kind="CHOSEN_DIRECTION",
            chapter_number=number,
            content_json={**option, "note": note},
        )
    )


def replace_bible(session: Session, project_id: uuid.UUID, bible_md: str) -> None:
    """The owner's own bible. Plans, scene drafts and saved answers for chapters not yet written
    were made from the old one and go. The caller commits."""
    project = session.get(WritingProject, project_id, with_for_update=True)
    assert project is not None
    project.bible_md = bible_md
    written = session.scalar(
        select(func.coalesce(func.max(Chapter.number), 0)).where(Chapter.project_id == project_id)
    )
    after = int(written or 0)
    session.execute(
        delete(ChapterPlan).where(ChapterPlan.project_id == project_id, ChapterPlan.number > after)
    )
    session.execute(
        delete(CallCheckpoint).where(
            CallCheckpoint.project_id == project_id, CallCheckpoint.chapter_number > after
        )
    )
    session.execute(
        delete(SceneDraft).where(
            SceneDraft.project_id == project_id, SceneDraft.chapter_number > after
        )
    )


def add_plan_note(session: Session, project_id: uuid.UUID, number: int, note: str) -> None:
    """What the owner wants different when the chapter is written again."""
    plan = session.scalar(
        select(ChapterPlan).where(
            ChapterPlan.project_id == project_id, ChapterPlan.number == number
        )
    )
    if plan is not None:
        plan.purpose = f"{plan.purpose}\nYêu cầu của chủ truyện: {note}".strip()


def retract_assertion(session: Session, project_id: uuid.UUID, assertion_id: uuid.UUID) -> bool:
    """The owner says a recorded fact is wrong. The caller commits."""
    row = session.get(Assertion, assertion_id, with_for_update=True)
    if row is None or row.project_id != project_id or row.retracted_commit_id is not None:
        return False
    row.retracted_commit_id = record_commit(
        session,
        project_id,
        kind="CORRECTION",
        approval_mode="HUMAN",
        content=f"retract {assertion_id}",
        chapter_number=row.chapter_number,
    )
    return True


# ------------------------------------------------------------------- long memory
ARC_CHAPTERS = 10  # one arc summary per this many chapters
VOLUME_ARCS = 5  # one volume summary per this many arcs (50 chapters)
ARC_SUMMARY = "ARC_SUMMARY"
VOLUME_SUMMARY = "VOLUME_SUMMARY"


@dataclass(frozen=True, slots=True)
class MemorySpan:
    """A summary the canon needs and does not have: what it covers and what it is made from."""

    kind: str
    first: int
    last: int
    items: list[tuple[int, str]]
    sha: str


def _saved_memory(
    session: Session, project_id: uuid.UUID
) -> dict[tuple[str, int, int], tuple[str, str]]:
    """Newest saved (sha, text) per span. Rows are never updated: a stale one is superseded."""
    rows = session.scalars(
        select(PlanningArtifact)
        .where(
            PlanningArtifact.project_id == project_id,
            PlanningArtifact.kind.in_((ARC_SUMMARY, VOLUME_SUMMARY)),
        )
        .order_by(PlanningArtifact.created_at, PlanningArtifact.id)
    )
    out: dict[tuple[str, int, int], tuple[str, str]] = {}
    for row in rows:
        data = row.content_json or {}
        try:
            key = (row.kind, int(data["first"]), int(data["last"]))
        except (KeyError, TypeError, ValueError):
            continue
        out[key] = (str(data.get("sha", "")), str(data.get("text", "")))
    return out


def _memory(
    session: Session, project_id: uuid.UUID, upto: int, window: int
) -> tuple[list[str], int, list[MemorySpan]]:
    """History lines for the prompt, the last chapter they cover, and the summaries still missing.

    Chapters older than the summary window are covered by arc summaries (10 chapters each); arcs
    older than one more volume are folded into volume summaries (50 chapters each). A summary
    whose inputs changed since it was written (a chapter corrected) is stale and missing again.
    """
    project = session.get(WritingProject, project_id)
    start = (project.first_chapter if project is not None else 1) or 1
    end = upto - window - 1  # the last chapter that needs history
    if end < start + ARC_CHAPTERS - 1:
        return [], start - 1, []
    chapters = dict(
        session.execute(
            select(Chapter.number, Chapter.summary).where(
                Chapter.project_id == project_id, Chapter.number >= start, Chapter.number <= end
            )
        ).all()
    )
    saved = _saved_memory(session, project_id)
    arcs: list[tuple[int, int, str | None]] = []
    todo: list[MemorySpan] = []
    for first in range(start, end - ARC_CHAPTERS + 2, ARC_CHAPTERS):
        last = first + ARC_CHAPTERS - 1
        items = [(n, str(chapters.get(n) or "")) for n in range(first, last + 1)]
        if any(n not in chapters for n in range(first, last + 1)):
            break  # a gap: nothing after it can be summarised in order
        sha = _sha(items)
        got = saved.get((ARC_SUMMARY, first, last))
        if got and got[0] == sha:
            arcs.append((first, last, got[1]))
        else:
            arcs.append((first, last, None))
            todo.append(MemorySpan(ARC_SUMMARY, first, last, items, sha))
    lines: list[str] = []
    covered = start - 1
    span = ARC_CHAPTERS * VOLUME_ARCS
    i = 0
    while i < len(arcs):
        group = arcs[i : i + VOLUME_ARCS]
        full = len(group) == VOLUME_ARCS and group[-1][1] <= end - span
        if full and all(text is not None for *_, text in group):
            items = [(a, str(text)) for a, _, text in group]
            first, last = group[0][0], group[-1][1]
            sha = _sha(items)
            got = saved.get((VOLUME_SUMMARY, first, last))
            if got and got[0] == sha:
                lines.append(f"Chương {first}-{last}: {got[1]}")
                covered = last
                i += VOLUME_ARCS
                continue
            todo.append(MemorySpan(VOLUME_SUMMARY, first, last, items, sha))
        first, last, text = arcs[i]
        if text is None:
            break  # history stays in order: nothing after a missing arc is shown
        lines.append(f"Chương {first}-{last}: {text}")
        covered = last
        i += 1
    return lines, covered, todo


def memory_todo(
    session: Session, project_id: uuid.UUID, upto: int, window: int = 25
) -> list[MemorySpan]:
    return _memory(session, project_id, upto, window)[2]


def save_memory(session: Session, project_id: uuid.UUID, span: MemorySpan, text: str) -> None:
    """Keep one arc or volume summary. The caller commits."""
    session.add(
        PlanningArtifact(
            project_id=project_id,
            kind=span.kind,
            chapter_number=span.last,
            content_json={
                "first": span.first,
                "last": span.last,
                "sha": span.sha,
                "text": text.strip()[:4000],
            },
        )
    )


# ---------------------------------------------------------------------- outline
OUTLINE = "OUTLINE"


def load_outline(session: Session, project_id: uuid.UUID) -> dict[str, Any] | None:
    row = session.scalar(
        select(PlanningArtifact)
        .where(PlanningArtifact.project_id == project_id, PlanningArtifact.kind == OUTLINE)
        .order_by(PlanningArtifact.created_at.desc(), PlanningArtifact.id.desc())
        .limit(1)
    )
    return dict(row.content_json) if row is not None else None


def save_outline(session: Session, project_id: uuid.UUID, outline: dict[str, Any]) -> None:
    """Keep the story outline (volumes, arcs). A newer one supersedes it. The caller commits."""
    session.add(
        PlanningArtifact(
            project_id=project_id, kind=OUTLINE, chapter_number=0, content_json=outline
        )
    )


# ------------------------------------------------------------------------ state
def state_claims(
    session: Session, project_id: uuid.UUID, upto: int
) -> tuple[list[Claim], dict[str, str]]:
    """Everything clean canon before ``upto`` says about each entity, oldest first, under the
    entity's display name, and every alias (normalised) mapped to that name (normalised)."""
    claims: list[Claim] = []
    names: dict[str, str] = {}
    for profile in profiles(session, project_id, upto):
        key = norm(profile.name)
        for name in (profile.name, *profile.aliases):
            names[norm(name)] = key
        claims.extend(
            Claim(profile.name, f.predicate, f.value, f.quote, f.chapter_number)
            for f in profile.facts
        )
    return claims, names
