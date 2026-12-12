"""Run queue and owner decisions: JSON null, row locks, checkpoints (audit findings)."""

from __future__ import annotations

import threading
import time
import uuid

from alembic import command
from sqlalchemy import select, text

from nie_core.db.models import WritingRun
from nie_core.db.session import make_engine, make_session_factory
from nie_core.errors import NotFoundError
from nie_core.services import writing as service
from tests.conftest import alembic_config, recreate_database, scratch_url
from tests.integration.test_writing_engine import make_project

HELD = {"number": 1, "title": "T", "body": "x", "summary": "", "flags": {"issues": []}}


def add_run(engine, pid, status: str, held=None, **kw) -> uuid.UUID:
    with make_session_factory(engine)() as s:
        run = WritingRun(project_id=pid, target_chapters=1, status=status, **kw)
        run.held_chapter_json = held
        s.add(run)
        s.commit()
        return run.id


def held_is_sql_null(engine, run_id) -> bool:
    with engine.connect() as conn:
        return bool(
            conn.execute(
                text("SELECT held_chapter_json IS NULL FROM writing_runs WHERE id = :i"),
                {"i": run_id},
            ).scalar_one()
        )


# ---- #14 / #21: clearing the held chapter stores SQL NULL ---------------------------
def test_a_resolved_hold_leaves_sql_null_and_a_rights_wait_can_be_resumed(engine):
    pid = make_project(engine)
    run_id = add_run(engine, pid, "waiting_for_input", HELD)
    sf = make_session_factory(engine)
    with sf() as s:
        service.resolve_held(s, pid, "recheck")
    assert held_is_sql_null(engine, run_id)

    # the run later parks for rights (the runner leaves held_chapter_json alone)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET status = 'waiting_for_input'"))
    with sf() as s:
        resumed = service.start_run(s, pid, 1)
    assert resumed.id == run_id and resumed.status == "queued"


def test_start_run_also_resumes_a_run_that_holds_a_json_null(engine):
    pid = make_project(engine)
    run_id = add_run(engine, pid, "waiting_for_input")
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET held_chapter_json = 'null'::jsonb"))
    with make_session_factory(engine)() as s:
        assert service.start_run(s, pid, 1).id == run_id


def test_migration_0019_turns_json_null_into_sql_null():
    url = scratch_url("mig19")
    recreate_database(url)
    cfg = alembic_config(url)
    engine = make_engine(url)

    def run(sql: str) -> list[tuple]:
        with engine.begin() as conn:
            result = conn.execute(text(sql))
            return [tuple(r) for r in result] if result.returns_rows else []

    try:
        command.upgrade(cfg, "0018")
        run("INSERT INTO writing_projects (slug, title) VALUES ('m', 'M')")
        run(
            "INSERT INTO writing_runs (project_id, target_chapters, status, held_chapter_json) "
            "SELECT id, 1, 'cancelled', x FROM writing_projects, "
            "(VALUES ('null'::jsonb), ('{\"number\": 2}'::jsonb), (NULL)) AS v(x)"
        )
        command.upgrade(cfg, "0019")
        assert run(
            "SELECT held_chapter_json IS NULL, held_chapter_json::text FROM writing_runs "
            "ORDER BY held_chapter_json::text NULLS FIRST"
        ) == [(True, None), (True, None), (False, '{"number": 2}')]
        command.downgrade(cfg, "0018")
        command.upgrade(cfg, "head")
    finally:
        engine.dispose()


# ---- #15 / #16: the owner's writes serialise against the worker and each other -------
def _blocked_by_a_lock(engine, pid, work, *, change):
    """Hold the run row locked, run ``work`` in another session, then ``change`` and commit."""
    sf = make_session_factory(engine)
    outcome: dict[str, object] = {}

    def other() -> None:
        with sf() as s:
            try:
                outcome["value"] = work(s)
            except Exception as exc:
                outcome["error"] = exc

    with sf() as holder:
        holder.execute(select(WritingRun).where(WritingRun.project_id == pid).with_for_update())
        thread = threading.Thread(target=other, daemon=True)
        thread.start()
        time.sleep(0.5)
        blocked = thread.is_alive()
        change(holder)
        holder.commit()
    thread.join(timeout=10)
    return blocked, outcome


def test_cancel_run_waits_for_a_claim_and_does_not_overwrite_it(engine):
    pid = make_project(engine)
    run_id = add_run(engine, pid, "queued")

    def claim(holder):
        holder.execute(
            text("UPDATE writing_runs SET status = 'running', lease_epoch = lease_epoch + 1")
        )

    blocked, outcome = _blocked_by_a_lock(
        engine, pid, lambda s: service.cancel_run(s, pid), change=claim
    )
    assert blocked
    out = outcome["value"]
    # it saw the committed claim: a running run is asked to stop, not marked cancelled
    assert out.status == "running" and out.cancel_requested  # type: ignore[attr-defined]
    with make_session_factory(engine)() as s:
        assert s.get_one(WritingRun, run_id).status == "running"


def test_resolve_held_waits_for_a_concurrent_decision(engine):
    pid = make_project(engine)
    add_run(engine, pid, "waiting_for_input", HELD)

    def decided(holder):
        holder.execute(text("UPDATE writing_runs SET status = 'queued', held_chapter_json = NULL"))

    blocked, outcome = _blocked_by_a_lock(
        engine, pid, lambda s: service.resolve_held(s, pid, "rewrite"), change=decided
    )
    assert blocked
    assert isinstance(outcome.get("error"), NotFoundError)
