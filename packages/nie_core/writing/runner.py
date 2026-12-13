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
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import WritingProject, WritingRun
from nie_core.domain.enums import RunStatus, WritingStatus
from nie_core.llm.budget import BudgetedLlm, effective_budget
from nie_core.llm.factory import make_client
from nie_core.llm.rights import RightsDenied
from nie_core.llm.types import (
    BudgetExceeded,
    LeaseLost,
    LlmClient,
    LlmFatalError,
    LlmTransientError,
    RunCancelled,
    RunInterrupted,
)
from nie_core.logging import redact
from nie_core.releases import current_release
from nie_core.writing import store
from nie_core.writing.engine import ChapterHeld, DirectionNeeded, WritingEngine

logger = logging.getLogger("nie_runner")

RETRY_BACKOFF_SECONDS = (30, 120, 300, 600)
MAX_CHAPTER_ATTEMPTS = len(RETRY_BACKOFF_SECONDS) + 1


def claim_run(
    session_factory: sessionmaker[Session], worker_id: str, stale_seconds: float
) -> uuid.UUID | None:
    claimed = claim_lease(session_factory, worker_id, stale_seconds)
    return None if claimed is None else claimed[0]


def claim_lease(
    session_factory: sessionmaker[Session], worker_id: str, stale_seconds: float
) -> tuple[uuid.UUID, int] | None:
    """Claim a run and return it with its new lease epoch (bumped on every claim)."""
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
        run.lease_epoch = run.lease_epoch + 1
        if run.started_at is None:
            run.started_at = func.now()
        run_id, epoch = run.id, run.lease_epoch
        session.commit()
        return run_id, epoch


def _heartbeat_hook(
    session_factory: sessionmaker[Session],
    run_id: uuid.UUID,
    epoch: int,
    stop_event: threading.Event | None = None,
) -> Callable[[], None]:
    """Runs before every LLM call: refreshes the heartbeat and honours cancel / shutdown.

    Only touches the run while this worker still holds the lease; otherwise raises LeaseLost
    (it must not keep alive a run that another worker now owns).
    """

    def hook() -> None:
        with session_factory() as session:
            row = session.execute(
                update(WritingRun)
                .where(WritingRun.id == run_id, WritingRun.lease_epoch == epoch)
                .values(heartbeat_at=func.now())
                .returning(WritingRun.cancel_requested)
            ).one_or_none()
            session.commit()
        if row is None:
            raise LeaseLost()
        cancel = row[0]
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
    epoch: int | None = None,
) -> None:
    with session_factory() as session:
        run = session.get(WritingRun, run_id)
        if run is None or (epoch is not None and run.lease_epoch != epoch):
            return
        run.status = status.value
        run.error = redact(error)[:2000] if error else None
        run.finished_at = func.now()
        run.heartbeat_at = func.now()
        project = session.get(WritingProject, run.project_id)
        if project is not None:
            project.status = project_status.value
        session.commit()


def _hold(
    session_factory: sessionmaker[Session],
    run_id: uuid.UUID,
    number: int,
    payload: dict[str, Any],
    epoch: int | None = None,
) -> None:
    """Park the run until the owner decides: a chapter that failed review, or a direction."""
    with session_factory() as session:
        run = session.get(WritingRun, run_id)
        if run is None or (epoch is not None and run.lease_epoch != epoch):
            return
        run.status = RunStatus.WAITING_FOR_INPUT.value
        run.held_chapter_json = {"number": number, **payload}
        run.heartbeat_at = func.now()
        project = session.get(WritingProject, run.project_id)
        if project is not None:
            project.status = WritingStatus.IDLE.value
        session.commit()


def _wait_for_rights(
    session_factory: sessionmaker[Session], run_id: uuid.UUID, message: str, epoch: int
) -> None:
    """Park the run, not cancel it: starting it again after a new grant resumes the work."""
    with session_factory() as session:
        run = session.get(WritingRun, run_id)
        if run is None or run.lease_epoch != epoch:
            return
        run.status = RunStatus.WAITING_FOR_INPUT.value
        run.error = redact(message)[:2000]
        run.heartbeat_at = func.now()
        project = session.get(WritingProject, run.project_id)
        if project is not None:
            project.status = WritingStatus.IDLE.value
        session.commit()


def _release(
    session_factory: sessionmaker[Session], run_id: uuid.UUID, epoch: int | None = None
) -> None:
    """Graceful shutdown: put the run back in the queue so another worker resumes it."""
    with session_factory() as session:
        conditions = [WritingRun.id == run_id]
        if epoch is not None:
            conditions.append(WritingRun.lease_epoch == epoch)
        session.execute(
            update(WritingRun)
            .where(*conditions)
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
    epoch: int | None = None,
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
        if epoch is None:
            epoch = run.lease_epoch
        mock_provider = settings.llm_provider == "mock"
        if mock_provider != project.is_dry_run:
            mismatch = (
                "Truyện thật không được chạy với NIE_LLM_PROVIDER=mock: văn bản giả sẽ vào canon."
                if mock_provider
                else "Truyện chạy thử (dry run) không được chạy với nhà cung cấp thật."
            )
        else:
            mismatch = ""
        project_id, target = project.id, run.target_chapters
        first_chapter = project.first_chapter
        budget = effective_budget(project.budget_usd, settings.llm_budget_usd)
        project.status = WritingStatus.ACTIVE.value
        session.commit()

    held_epoch: int = epoch
    if mismatch:
        _finish(
            session_factory, run_id, RunStatus.FAILED, WritingStatus.FAILED, mismatch, held_epoch
        )
        return

    def fail(message: str) -> None:
        _finish(
            session_factory, run_id, RunStatus.FAILED, WritingStatus.FAILED, message, held_epoch
        )

    try:
        llm_client = client or make_client(settings)
    except LlmFatalError as exc:
        fail(str(exc))
        return

    try:
        release_id = current_release(session_factory, settings)
    except OSError as exc:  # the data folder cannot be written
        fail(f"Không ghi được bản phát hành: {type(exc).__name__}")
        return
    with session_factory() as session:
        session.execute(
            update(WritingRun)
            .where(WritingRun.id == run_id, WritingRun.lease_epoch == held_epoch)
            .values(release_id=release_id)
        )
        session.commit()

    llm = BudgetedLlm(
        llm_client,
        session_factory,
        settings,
        project_id,
        budget_usd=budget,
        before_call=_heartbeat_hook(session_factory, run_id, held_epoch, stop_event),
        run_id=run_id,
        release_id=release_id,
    )
    engine = WritingEngine(
        session_factory,
        llm,
        project_id,
        read_workers=settings.max_llm_concurrency,
        lease=(run_id, held_epoch),
        parallel_drafts=settings.writing_parallel_drafts and settings.max_llm_concurrency >= 2,
    )
    if llm.model_for("judge") == llm.model_for("writer"):
        engine.log("judge_same_model", "Giám khảo dùng cùng model với người viết.")

    for number in range(first_chapter, target + 1):
        attempts = 0
        while True:
            if stop_event.is_set():
                _release(session_factory, run_id, held_epoch)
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
                    held_epoch,
                )
                return
            except ChapterHeld as held:
                _hold(session_factory, run_id, held.number, held.payload, held_epoch)
                return
            except DirectionNeeded as asked:
                _hold(
                    session_factory, run_id, asked.number, {"directions": asked.options}, held_epoch
                )
                return
            except RunCancelled:
                _finish(
                    session_factory,
                    run_id,
                    RunStatus.CANCELLED,
                    WritingStatus.IDLE,
                    None,
                    held_epoch,
                )
                return
            except LeaseLost:
                logger.warning("lease lost; leaving the run to its new owner")
                return
            except RunInterrupted:
                _release(
                    session_factory, run_id, held_epoch
                )  # scene drafts are kept; another start resumes
                return
            except RightsDenied as exc:
                engine.log("blocked_rights", str(exc), number)
                _wait_for_rights(session_factory, run_id, str(exc), held_epoch)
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
                if isinstance(exc, LlmTransientError):
                    llm.rewind()  # the network failed, not the answers: reuse them
                else:
                    with session_factory() as session:
                        store.clear_checkpoints(session, project_id, number)
                        session.commit()
                    # the stored rows are gone: the in-memory ordinals must start over with them
                    llm.rewind()
                if attempts >= MAX_CHAPTER_ATTEMPTS:
                    fail(f"Chương {number} thất bại sau {attempts} lần: {message}")
                    return
                pause(RETRY_BACKOFF_SECONDS[attempts - 1])

    _finish(session_factory, run_id, RunStatus.SUCCEEDED, WritingStatus.IDLE, None, held_epoch)
