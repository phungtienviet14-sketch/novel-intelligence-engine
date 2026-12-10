"""Run queue and the continuous, budgeted, self-recovering run loop.

A run is claimed with ``FOR UPDATE SKIP LOCKED``. A run whose heartbeat is stale (worker
died) is claimed again and resumed: committed chapters are skipped and scene drafts reused.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import WritingProject, WritingRun
from nie_core.domain.enums import RunStatus, WritingStatus
from nie_core.llm.budget import BudgetedLlm, effective_budget
from nie_core.llm.factory import make_client
from nie_core.llm.types import (
    BudgetExceeded,
    LlmClient,
    LlmFatalError,
    RunCancelled,
    RunInterrupted,
)
from nie_core.logging import redact
from nie_core.writing import store
from nie_core.writing.engine import ChapterHeld, WritingEngine

logger = logging.getLogger("nie_runner")

RETRY_BACKOFF_SECONDS = (30, 120, 300, 600)
MAX_CHAPTER_ATTEMPTS = len(RETRY_BACKOFF_SECONDS) + 1


def claim_run(
    session_factory: sessionmaker[Session], worker_id: str, stale_seconds: float
) -> uuid.UUID | None:
    with session_factory() as session:
        stale_before = func.now() - timedelta(seconds=stale_seconds)
        run = session.scalar(
            select(WritingRun)
            .where(
                or_(
                    WritingRun.status == RunStatus.QUEUED.value,
                    and_(
                        WritingRun.status == RunStatus.RUNNING.value,
                        WritingRun.heartbeat_at < stale_before,
                    ),
                )
            )
            .order_by(WritingRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if run is None:
            return None
        run.status = RunStatus.RUNNING.value
        run.worker_id = worker_id
        run.heartbeat_at = func.now()
        if run.started_at is None:
            run.started_at = func.now()
        run_id = run.id
        session.commit()
        return run_id


def _heartbeat_hook(
    session_factory: sessionmaker[Session],
    run_id: uuid.UUID,
    stop_event: threading.Event | None = None,
) -> Callable[[], None]:
    """Runs before every LLM call: refreshes the heartbeat and honours cancel / shutdown."""

    def hook() -> None:
        with session_factory() as session:
            cancel = session.execute(
                update(WritingRun)
                .where(WritingRun.id == run_id)
                .values(heartbeat_at=func.now())
                .returning(WritingRun.cancel_requested)
            ).scalar_one_or_none()
            session.commit()
        if cancel:
            raise RunCancelled()
        if stop_event is not None and stop_event.is_set():
            raise RunInterrupted()

    return hook


def _finish(
    session_factory: sessionmaker[Session],
    run_id: uuid.UUID,
    status: RunStatus,
    project_status: WritingStatus,
    error: str | None = None,
) -> None:
    with session_factory() as session:
        run = session.get(WritingRun, run_id)
        if run is None:
            return
        run.status = status.value
        run.error = redact(error)[:2000] if error else None
        run.finished_at = func.now()
        run.heartbeat_at = func.now()
        project = session.get(WritingProject, run.project_id)
        if project is not None:
            project.status = project_status.value
        session.commit()


def _hold(session_factory: sessionmaker[Session], run_id: uuid.UUID, held: ChapterHeld) -> None:
    """Park the run until the owner decides what to do with the failed chapter."""
    with session_factory() as session:
        run = session.get(WritingRun, run_id)
        if run is None:
            return
        run.status = RunStatus.WAITING_FOR_INPUT.value
        run.held_chapter_json = {"number": held.number, **held.payload}
        run.heartbeat_at = func.now()
        project = session.get(WritingProject, run.project_id)
        if project is not None:
            project.status = WritingStatus.IDLE.value
        session.commit()


def _release(session_factory: sessionmaker[Session], run_id: uuid.UUID) -> None:
    """Graceful shutdown: put the run back in the queue so another worker resumes it."""
    with session_factory() as session:
        session.execute(
            update(WritingRun)
            .where(WritingRun.id == run_id)
            .values(status=RunStatus.QUEUED.value, worker_id=None)
        )
        session.commit()


def execute_run(
    run_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    client: LlmClient | None = None,
    stop_event: threading.Event | None = None,
    sleep: Callable[[float], None] | None = None,
) -> None:
    stop_event = stop_event or threading.Event()
    wake = stop_event

    def pause(seconds: float) -> None:
        # Backoff that a shutdown signal can cut short (the loop then re-queues the run).
        if sleep is not None:
            sleep(seconds)
        else:
            wake.wait(seconds)

    with session_factory() as session:
        run = session.get(WritingRun, run_id)
        if run is None:
            return
        project = session.get(WritingProject, run.project_id)
        if project is None:
            return
        project_id, target = project.id, run.target_chapters
        first_chapter = project.first_chapter
        budget = effective_budget(project.budget_usd, settings.llm_budget_usd)
        project.status = WritingStatus.ACTIVE.value
        session.commit()

    def fail(message: str) -> None:
        _finish(session_factory, run_id, RunStatus.FAILED, WritingStatus.FAILED, message)

    try:
        llm_client = client or make_client(settings)
    except LlmFatalError as exc:
        fail(str(exc))
        return

    llm = BudgetedLlm(
        llm_client,
        session_factory,
        settings,
        project_id,
        budget_usd=budget,
        before_call=_heartbeat_hook(session_factory, run_id, stop_event),
    )
    engine = WritingEngine(
        session_factory, llm, project_id, read_workers=settings.max_llm_concurrency
    )
    if llm.model_for("judge") == llm.model_for("writer"):
        engine.log("judge_same_model", "Giám khảo dùng cùng model với người viết.")

    for number in range(first_chapter, target + 1):
        attempts = 0
        while True:
            if stop_event.is_set():
                _release(session_factory, run_id)
                return
            with session_factory() as session:
                if store.get_chapter(session, project_id, number) is not None:
                    break
            try:
                engine.write_chapter(number)
                break
            except BudgetExceeded as exc:
                engine.log("budget_exhausted", str(exc), number)
                _finish(
                    session_factory,
                    run_id,
                    RunStatus.BUDGET_EXHAUSTED,
                    WritingStatus.BUDGET_EXHAUSTED,
                    str(exc),
                )
                return
            except ChapterHeld as held:
                _hold(session_factory, run_id, held)
                return
            except RunCancelled:
                _finish(session_factory, run_id, RunStatus.CANCELLED, WritingStatus.IDLE)
                return
            except RunInterrupted:
                _release(session_factory, run_id)  # scene drafts are kept; another start resumes
                return
            except LlmFatalError as exc:
                engine.log("run_error", f"Lỗi không thể thử lại: {exc}", number)
                fail(str(exc))
                return
            except Exception as exc:  # transient, format or unexpected: retry with backoff
                attempts += 1
                message = f"{type(exc).__name__}: {redact(str(exc))[:300]}"
                logger.warning(
                    "chapter attempt failed", extra={"chapter": number, "attempt": attempts}
                )
                engine.log("retry", f"Lần {attempts} thất bại: {message}", number)
                if attempts >= MAX_CHAPTER_ATTEMPTS:
                    fail(f"Chương {number} thất bại sau {attempts} lần: {message}")
                    return
                pause(RETRY_BACKOFF_SECONDS[attempts - 1])

    _finish(session_factory, run_id, RunStatus.SUCCEEDED, WritingStatus.IDLE)
