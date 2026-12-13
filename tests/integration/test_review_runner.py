"""Runner and worker resilience added by the code review."""

import threading
import time
import uuid

import pytest
from sqlalchemy import func, select, text

import nie_worker.main as worker_main
from nie_core.db.models import DecisionLog, ModelInvocation, SceneDraft, WritingProject
from nie_core.db.session import make_session_factory
from nie_core.llm.mock import MockLlm
from nie_core.llm.types import LlmFatalError, LlmTransientError
from nie_core.writing.runner import RETRY_BACKOFF_SECONDS, claim_run, execute_run
from tests.integration.test_writing_engine import llm_settings, make_project
from tests.integration.test_writing_runner import (
    Flaky,
    chapters,
    execute,
    project_status,
    queue,
    run_row,
)


@pytest.fixture
def settings(test_database_url):
    return llm_settings(test_database_url)


class OnCall(MockLlm):
    """Runs ``action`` right after the n-th call returns."""

    def __init__(self, n: int, action):
        super().__init__()
        self.n, self.action = n, action

    def complete(self, **kwargs):
        result = super().complete(**kwargs)
        if len(self.calls) == self.n:
            self.action()
        return result


# premises, pick, bible, outline, plan, scene a, scene b, pair, edit -> the 10th call is inside
# scene 2
INSIDE_SCENE_TWO = 10


def drafts(engine) -> int:
    with make_session_factory(engine)() as s:
        return s.scalars(select(func.count()).select_from(SceneDraft)).one()


def test_shutdown_mid_chapter_requeues_and_resumes(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    stop = threading.Event()
    execute(engine, settings, run_id, OnCall(INSIDE_SCENE_TWO, stop.set), stop_event=stop)

    row = run_row(engine, run_id)
    assert row.status == "queued" and row.worker_id is None
    assert chapters(engine, pid) == 0 and drafts(engine) == 1

    resumed = MockLlm()
    execute(engine, settings, run_id, resumed)
    assert run_row(engine, run_id).status == "succeeded"
    # scene 2's first draft arrived before the shutdown: it comes back from its checkpoint
    assert resumed.tasks("scene") == 3 and resumed.tasks("bible") == 0


def test_cancel_during_a_chapter_keeps_the_drafts(engine, settings):
    def cancel():
        with engine.begin() as conn:
            conn.execute(text("UPDATE writing_runs SET cancel_requested = true"))

    pid = make_project(engine)
    run_id = queue(engine, pid, 2)
    execute(engine, settings, run_id, OnCall(INSIDE_SCENE_TWO, cancel))
    assert run_row(engine, run_id).status == "cancelled"
    assert chapters(engine, pid) == 0 and drafts(engine) == 1


def test_backoff_wait_is_cut_short_by_shutdown(engine, settings):
    stop = threading.Event()

    class FailAndStop(MockLlm):
        def complete(self, **kwargs):
            stop.set()
            raise LlmTransientError("mạng chập chờn")

    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    started = time.monotonic()
    execute_run(
        run_id,
        session_factory=make_session_factory(engine),
        settings=settings,
        client=FailAndStop(),
        stop_event=stop,
    )
    assert time.monotonic() - started < RETRY_BACKOFF_SECONDS[0]
    assert run_row(engine, run_id).status == "queued"


def test_backoff_schedule_and_attempt_limit(engine, settings):
    class Broken(MockLlm):
        def complete(self, **kwargs):
            raise RuntimeError("lỗi lạ")

    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    slept: list[float] = []
    execute_run(
        run_id,
        session_factory=make_session_factory(engine),
        settings=settings,
        client=Broken(),
        sleep=slept.append,
    )
    assert slept == list(RETRY_BACKOFF_SECONDS)
    assert "5 lần" in run_row(engine, run_id).error
    with make_session_factory(engine)() as s:
        retries = s.scalar(select(func.count()).where(DecisionLog.kind == "retry"))
    assert retries == 5


def test_stored_failure_text_is_redacted(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    execute(engine, settings, run_id, Flaky(1, LlmFatalError("bad key sk-abcdefgh12345678")))
    assert "sk-abcdefgh12345678" not in run_row(engine, run_id).error
    with make_session_factory(engine)() as s:
        details = " ".join(s.scalars(select(DecisionLog.detail)))
    assert "sk-abcdefgh12345678" not in details


def test_budget_running_out_keeps_finished_chapters(engine, settings):
    sf = make_session_factory(engine)
    probe = make_project(engine)
    execute(engine, settings, queue(engine, probe, 1), MockLlm())
    with sf() as s:
        one_chapter = float(
            s.scalar(
                select(func.sum(ModelInvocation.cost_usd)).where(
                    ModelInvocation.project_id == probe
                )
            )
        )

    pid = make_project(engine, budget=round(one_chapter * 1.6, 4))
    run_id = queue(engine, pid, 3)
    execute(engine, settings, run_id, MockLlm())
    assert run_row(engine, run_id).status == "budget_exhausted"
    assert project_status(engine, pid) == "budget_exhausted"
    assert chapters(engine, pid) == 1


def test_unknown_run_is_ignored(engine, settings):
    client = MockLlm()
    execute(engine, settings, uuid.uuid4(), client)
    assert client.calls == []


def test_touch_runs_refreshes_only_the_run_being_executed(engine):
    sf = make_session_factory(engine)
    first = queue(engine, make_project(engine), 1)
    second = queue(engine, make_project(engine), 1)
    third = queue(engine, make_project(engine), 1)
    assert claim_run(sf, "w1", 120) == first
    assert claim_run(sf, "w1", 120) == second  # w1 also holds a RUNNING run it dropped
    assert claim_run(sf, "w2", 120) == third
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET heartbeat_at = now() - interval '10 minutes'"))

    assert worker_main.touch_runs(engine, "w1", None) == 0
    assert worker_main.touch_runs(engine, "w1", first) == 1
    assert worker_main.touch_runs(engine, "w1", third) == 0  # another worker's run
    assert claim_run(sf, "w3", 120) in {second, third}  # untouched runs look abandoned
    assert claim_run(sf, "w3", 120) in {second, third}
    assert claim_run(sf, "w3", 120) is None


def test_a_crashed_run_stops_being_kept_alive(engine, settings, monkeypatch):
    def crash(run_id, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker_main, "execute_run", crash)
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    config = settings.model_copy(
        update={
            "worker_poll_seconds": 0.01,
            "worker_heartbeat_seconds": 0.02,
            "run_stale_seconds": 1e9,  # no reclaim: only the heartbeat could touch the row
        }
    )
    stop = threading.Event()
    thread = threading.Thread(
        target=worker_main.run, args=(config,), kwargs={"stop_event": stop}, daemon=True
    )
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while run_row(engine, run_id).worker_id is None and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.4)  # the crash is over; a heartbeat already in flight has landed
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE writing_runs SET heartbeat_at = now() - interval '10 minutes'")
            )
        time.sleep(0.6)  # many heartbeat intervals
        with engine.connect() as conn:
            age = conn.execute(text("SELECT now() - heartbeat_at FROM writing_runs")).scalar_one()
        assert age.total_seconds() > 300
    finally:
        stop.set()
        thread.join(timeout=10)


def test_worker_survives_a_failing_claim(engine, settings, monkeypatch):
    real = worker_main.claim_lease
    calls = {"n": 0}

    def flaky_claim(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database is restarting")
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_main, "claim_lease", flaky_claim)
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    fast = settings.model_copy(update={"worker_poll_seconds": 0.01})
    worker_main.run(fast, stop_event=threading.Event(), max_runs=1, client_factory=MockLlm)
    assert run_row(engine, run_id).status == "succeeded" and calls["n"] >= 2


def test_worker_survives_a_crashing_run_and_resumes_it(engine, settings, monkeypatch):
    real = worker_main.execute_run
    calls = {"n": 0}

    def crash_once(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_main, "execute_run", crash_once)
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    fast = settings.model_copy(update={"worker_poll_seconds": 0.01, "run_stale_seconds": 0.05})
    worker_main.run(fast, stop_event=threading.Event(), max_runs=1, client_factory=MockLlm)
    assert run_row(engine, run_id).status == "succeeded" and calls["n"] == 2


def test_raising_the_ceiling_lets_a_story_without_its_own_budget_continue(engine, settings):
    sf = make_session_factory(engine)
    pid = make_project(engine)
    with sf() as s:
        s.get(WritingProject, pid).budget_usd = None
        s.commit()

    tight = settings.model_copy(update={"llm_budget_usd": 0.01})
    first = queue(engine, pid, 1)
    execute(engine, tight, first, MockLlm())
    assert run_row(engine, first).status == "budget_exhausted"

    second = queue(engine, pid, 1)
    execute(engine, settings, second, MockLlm())
    assert run_row(engine, second).status == "succeeded"
    assert chapters(engine, pid) == 1
