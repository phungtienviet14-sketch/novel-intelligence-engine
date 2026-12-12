"""Run queue and owner decisions: JSON null, row locks, checkpoints (audit findings)."""

from __future__ import annotations

import threading
import time
import uuid

from alembic import command
from sqlalchemy import select, text

from nie_core.db.models import CallCheckpoint, SceneDraft, WritingRun
from nie_core.db.session import make_engine, make_session_factory
from nie_core.errors import NotFoundError
from nie_core.llm.mock import MockLlm
from nie_core.llm.types import LlmFatalError, LlmFormatError, LlmTransientError
from nie_core.services import writing as service
from nie_core.writing import store
from tests.conftest import alembic_config, recreate_database, scratch_url
from tests.integration.test_writing_engine import llm_settings, make_project
from tests.integration.test_writing_runner import execute, queue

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


# ---- #13: a new direction must not reuse scenes written from the old plan -----------
def test_choosing_a_direction_drops_scene_drafts_and_checkpoints_from_that_chapter_on(engine):
    pid = make_project(engine)
    option = {"title": "Rẽ trái", "summary": "đi về phía núi"}
    with make_session_factory(engine)() as s:
        for number in (4, 5, 6):
            store.save_scene_draft(s, pid, number, 0, f"nháp {number}")
            s.add(
                CallCheckpoint(
                    project_id=pid,
                    chapter_number=number,
                    request_sha256="r" * 64,
                    ordinal=1,
                    response_sha256="p" * 64,
                    finish_reason="stop",
                )
            )
        s.commit()
        store.choose_direction(s, pid, 5, option, "")
        s.commit()
        kept_drafts = s.scalars(select(SceneDraft.chapter_number)).all()
        kept_checkpoints = s.scalars(select(CallCheckpoint.chapter_number)).all()
    assert kept_drafts == [4] and kept_checkpoints == [4]


# ---- #2: a non-transient retry restarts the ordinals together with the stored rows ---
def test_a_format_failure_retry_restarts_the_checkpoint_ordinals(engine, test_database_url):
    class Script(MockLlm):
        """Call 9 (scene 2) fails to parse, call 11 loses the network, call 12 ends the run."""

        def __init__(self):
            super().__init__()
            self.count = 0

        def complete(self, **kwargs):
            self.count += 1
            if self.count == 9:
                raise LlmFormatError("không đọc được")
            if self.count == 11:
                raise LlmTransientError("mạng chập chờn")
            if self.count == 12:
                raise LlmFatalError("dừng ở đây")
            return super().complete(**kwargs)

    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    execute(engine, llm_settings(test_database_url), run_id, Script())
    with make_session_factory(engine)() as s:
        assert s.get_one(WritingRun, run_id).status == "failed"
        ordinals = set(s.scalars(select(CallCheckpoint.ordinal)))
    # attempt 2 stored the retried answer under ordinal 1, so the attempt after the network
    # failure finds it instead of asking (and paying) again
    assert ordinals == {1}
