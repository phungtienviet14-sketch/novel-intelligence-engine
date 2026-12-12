"""Worker process: heartbeat plus the writing-run queue."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine

from nie_core import __version__
from nie_core.config import Settings, get_settings
from nie_core.db.models import WorkerHeartbeat, WritingRun
from nie_core.db.session import make_engine, make_session_factory
from nie_core.domain.enums import RunStatus
from nie_core.llm.types import LlmClient
from nie_core.logging import configure_logging
from nie_core.writing.runner import claim_lease, execute_run

logger = logging.getLogger("nie_worker")


def default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def beat(
    engine: Engine,
    worker_id: str,
    started_at: datetime,
    info: dict[str, Any] | None = None,
    *,
    task_done: bool = False,
) -> None:
    """Upsert this worker's heartbeat row."""
    info = info or {}
    stmt = pg_insert(WorkerHeartbeat).values(
        worker_id=worker_id, started_at=started_at, last_seen_at=func.now(), info_json=info
    )
    update: dict[str, Any] = {"last_seen_at": func.now(), "info_json": info}
    if task_done:
        update["last_task_at"] = func.now()
    stmt = stmt.on_conflict_do_update(index_elements=[WorkerHeartbeat.worker_id], set_=update)
    with engine.begin() as conn:
        conn.execute(stmt)


class ActiveRun:
    """The run this worker is executing right now, shared with the heartbeat thread.

    Set after a claim and cleared when ``execute_run`` returns or raises, so a run that
    crashed out of the worker stops being kept alive and is reclaimed once it goes stale.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._run_id: uuid.UUID | None = None

    def set(self, run_id: uuid.UUID) -> None:
        with self._lock:
            self._run_id = run_id

    def clear(self) -> None:
        with self._lock:
            self._run_id = None

    def get(self) -> uuid.UUID | None:
        with self._lock:
            return self._run_id


def touch_runs(engine: Engine, worker_id: str, run_id: uuid.UUID | None) -> int:
    """Refresh the heartbeat of the run this worker is executing right now.

    A single LLM call or a retry backoff can outlast ``run_stale_seconds``; without this a
    second worker would take over a live run and write the same chapter twice. Only the
    active run is touched: another RUNNING row of this worker is one that crashed out.
    """
    if run_id is None:
        return 0
    with engine.begin() as conn:
        result = conn.execute(
            update(WritingRun)
            .where(
                WritingRun.id == run_id,
                WritingRun.worker_id == worker_id,
                WritingRun.status == RunStatus.RUNNING.value,
            )
            .values(heartbeat_at=func.now())
        )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def _heartbeat_loop(
    engine: Engine,
    worker_id: str,
    started_at: datetime,
    info: dict[str, Any],
    interval: float,
    stop: threading.Event,
    active: ActiveRun,
) -> None:
    """Keeps the worker and its runs visible as alive while a long run occupies the main thread."""
    while not stop.wait(interval):
        try:
            beat(engine, worker_id, started_at, info)
            touch_runs(engine, worker_id, active.get())
        except Exception:
            logger.exception("heartbeat failed")


def run(
    settings: Settings | None = None,
    *,
    stop_event: threading.Event | None = None,
    max_runs: int | None = None,
    client_factory: Callable[[], LlmClient] | None = None,
) -> None:
    settings = settings or get_settings()
    stop_event = stop_event or threading.Event()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    worker_id = default_worker_id()
    started_at = datetime.now(UTC)
    info = {"version": __version__, "pid": os.getpid()}
    logger.info("worker started", extra={"worker_id": worker_id})

    beat(engine, worker_id, started_at, info)
    hb_stop = threading.Event()
    active = ActiveRun()
    heartbeat = threading.Thread(
        target=_heartbeat_loop,
        args=(
            engine,
            worker_id,
            started_at,
            info,
            settings.worker_heartbeat_seconds,
            hb_stop,
            active,
        ),
        daemon=True,
    )
    heartbeat.start()
    done = 0
    try:
        while not stop_event.is_set():
            try:
                claimed = claim_lease(session_factory, worker_id, settings.run_stale_seconds)
            except Exception:  # database restarting, network blip: keep the worker alive
                logger.exception("claiming a run failed")
                stop_event.wait(settings.worker_poll_seconds * 5)
                continue
            if claimed is None:
                stop_event.wait(settings.worker_poll_seconds)
                continue
            run_id, epoch = claimed
            logger.info("run claimed", extra={"run_id": str(run_id)})
            active.set(run_id)
            try:
                execute_run(
                    run_id,
                    session_factory=session_factory,
                    settings=settings,
                    client=client_factory() if client_factory else None,
                    stop_event=stop_event,
                    epoch=epoch,
                )
                beat(engine, worker_id, started_at, info, task_done=True)
            except Exception:
                # The run keeps its RUNNING status but is no longer kept alive; once its
                # heartbeat is stale it is reclaimed and resumed from the saved scene drafts.
                logger.exception("run crashed; it will be resumed after the heartbeat goes stale")
                stop_event.wait(settings.worker_poll_seconds * 5)
                continue
            finally:
                active.clear()
            done += 1
            if max_runs is not None and done >= max_runs:
                break
    finally:
        hb_stop.set()
        heartbeat.join(timeout=5)
        engine.dispose()
        logger.info("worker stopped", extra={"worker_id": worker_id})


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stop = threading.Event()

    def _handle(signum: int, _frame: Any) -> None:
        logger.info("shutdown signal received", extra={"signal": signum})
        stop.set()

    for name in ("SIGTERM", "SIGINT"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _handle)
    run(settings, stop_event=stop)


if __name__ == "__main__":
    main()
