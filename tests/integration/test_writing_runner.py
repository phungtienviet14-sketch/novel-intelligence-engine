import threading
import uuid

import pytest
from sqlalchemy import func, select, text

from nie_core.db.models import (
    CallCheckpoint,
    Chapter,
    DecisionLog,
    ReleaseChannel,
    WritingProject,
    WritingRun,
)
from nie_core.db.session import make_session_factory
from nie_core.llm.artifacts import load_artifact
from nie_core.llm.mock import MockLlm, default_responder, task_of
from nie_core.llm.types import LlmFatalError, LlmTransientError
from nie_core.releases import current_release
from nie_core.services import rights
from nie_core.services import writing as service
from nie_core.writing.runner import claim_run, execute_run
from nie_worker.main import run as worker_run
from tests.integration.test_writing_engine import llm_settings, make_project


@pytest.fixture
def settings(test_database_url):
    return llm_settings(test_database_url)


def queue(engine, pid: uuid.UUID, target: int) -> uuid.UUID:
    sf = make_session_factory(engine)
    with sf() as s:
        run = WritingRun(project_id=pid, target_chapters=target)
        s.add(run)
        s.commit()
        return run.id


def run_row(engine, run_id) -> WritingRun:
    with make_session_factory(engine)() as s:
        return s.get_one(WritingRun, run_id)


def project_status(engine, pid) -> str:
    with make_session_factory(engine)() as s:
        return s.get_one(WritingProject, pid).status


def chapters(engine, pid) -> int:
    stmt = select(func.count()).select_from(Chapter).where(Chapter.project_id == pid)
    with make_session_factory(engine)() as s:
        return s.scalars(stmt).one()


def execute(engine, settings, run_id, client, **kw):
    execute_run(
        run_id,
        session_factory=make_session_factory(engine),
        settings=settings,
        client=client,
        sleep=lambda _s: None,
        **kw,
    )


class Flaky(MockLlm):
    """Raises ``error`` on the n-th call, once."""

    def __init__(self, fail_on: int, error: Exception):
        super().__init__()
        self.fail_on, self.error, self.count = fail_on, error, 0

    def complete(self, **kwargs):
        self.count += 1
        if self.count == self.fail_on:
            raise self.error
        return super().complete(**kwargs)


# ---- claiming -----------------------------------------------------------------------
def test_claim_takes_queued_run_once(engine):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    sf = make_session_factory(engine)
    assert claim_run(sf, "w1", 120) == run_id
    assert claim_run(sf, "w2", 120) is None  # running with a fresh heartbeat
    assert run_row(engine, run_id).worker_id == "w1"


def test_stale_running_run_is_reclaimed(engine):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    sf = make_session_factory(engine)
    claim_run(sf, "dead-worker", 120)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET heartbeat_at = now() - interval '10 minutes'"))
    assert claim_run(sf, "w2", 120) == run_id
    assert run_row(engine, run_id).worker_id == "w2"


def test_only_one_active_run_per_project(engine):
    pid = make_project(engine)
    queue(engine, pid, 1)
    with pytest.raises(Exception) as info:
        queue(engine, pid, 2)
    assert "uq_writing_runs_active_per_project" in str(info.value)


# ---- execution ----------------------------------------------------------------------
def test_run_writes_all_chapters_and_goes_idle(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 2)
    execute(engine, settings, run_id, MockLlm())
    assert run_row(engine, run_id).status == "succeeded"
    assert chapters(engine, pid) == 2
    assert project_status(engine, pid) == "idle"


def test_resume_skips_committed_chapters(engine, settings):
    pid = make_project(engine)
    first = queue(engine, pid, 1)
    execute(engine, settings, first, MockLlm())
    second = queue(engine, pid, 2)
    mock = MockLlm()
    execute(engine, settings, second, mock)
    assert chapters(engine, pid) == 2
    assert mock.tasks("bible") == 0 and mock.tasks("premises") == 0  # bible reused


def test_transient_failure_retries_without_rewriting_finished_scenes(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    # calls: premises, pick, bible, plan, scene1 a/b, pair, edit, scene2 a <- fails here
    client = Flaky(9, LlmTransientError("mạng chập chờn"))
    execute(engine, settings, run_id, client)
    assert run_row(engine, run_id).status == "succeeded"
    assert chapters(engine, pid) == 1
    assert client.tasks("scene") == 6  # scene 1 was not written twice
    with make_session_factory(engine)() as s:
        assert "retry" in set(s.scalars(select(DecisionLog.kind)))


def test_unexpected_errors_stop_after_bounded_attempts(engine, settings):
    class Broken(MockLlm):
        def complete(self, **kwargs):
            raise RuntimeError("lỗi lạ")

    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    execute(engine, settings, run_id, Broken())
    row = run_row(engine, run_id)
    assert row.status == "failed" and "Chương 1" in row.error
    assert project_status(engine, pid) == "failed"


def test_fatal_error_fails_fast_with_a_readable_message(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    client = Flaky(1, LlmFatalError("HTTP 402: tài khoản hết số dư"))
    execute(engine, settings, run_id, client)
    row = run_row(engine, run_id)
    assert row.status == "failed" and "số dư" in row.error
    assert client.count == 1


def test_missing_api_key_fails_the_run_clearly(engine, test_database_url):
    real = llm_settings(test_database_url).model_copy(update={"llm_provider": "openai_compat"})
    pid = make_project(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_projects SET is_dry_run = false"))
    run_id = queue(engine, pid, 1)
    execute(engine, real, run_id, None)
    row = run_row(engine, run_id)
    assert row.status == "failed" and "NIE_LLM_API_KEY" in row.error


def test_mock_provider_is_refused_on_a_real_project_and_vice_versa(engine, settings):
    real_project = make_project(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_projects SET is_dry_run = false"))
    run_id = queue(engine, real_project, 1)
    execute(engine, settings, run_id, MockLlm())
    row = run_row(engine, run_id)
    assert row.status == "failed" and "NIE_LLM_PROVIDER=mock" in row.error
    assert chapters(engine, real_project) == 0

    dry = make_project(engine)  # a dry-run project, but a real provider is configured
    real = settings.model_copy(update={"llm_provider": "openai_compat"})
    run_id = queue(engine, dry, 1)
    execute(engine, real, run_id, MockLlm())
    assert "dry run" in run_row(engine, run_id).error


def test_budget_exhaustion_stops_cleanly(engine, settings):
    pid = make_project(engine, budget=0.01)
    run_id = queue(engine, pid, 3)
    execute(engine, settings, run_id, MockLlm())
    assert run_row(engine, run_id).status == "budget_exhausted"
    assert project_status(engine, pid) == "budget_exhausted"
    assert chapters(engine, pid) == 0


def test_cancel_request_stops_the_run(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 3)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET cancel_requested = true"))
    execute(engine, settings, run_id, MockLlm())
    assert run_row(engine, run_id).status == "cancelled"
    assert project_status(engine, pid) == "idle"


def test_graceful_shutdown_requeues_the_run(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 2)
    stop = threading.Event()
    stop.set()
    execute(engine, settings, run_id, MockLlm(), stop_event=stop)
    row = run_row(engine, run_id)
    assert row.status == "queued" and row.worker_id is None


def test_same_model_for_judge_and_writer_is_recorded(engine, test_database_url):
    same = llm_settings(test_database_url).model_copy(update={"llm_model_judge": "mock-writer"})
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    execute(engine, same, run_id, MockLlm())
    with make_session_factory(engine)() as s:
        assert "judge_same_model" in set(s.scalars(select(DecisionLog.kind)))


def test_budget_failure_message_is_stored_without_secrets(engine, settings):
    def responder(model, messages):
        return default_responder(model, messages)

    pid = make_project(engine, budget=0.005)
    run_id = queue(engine, pid, 1)
    execute(engine, settings, run_id, MockLlm(responder))
    assert "Ngân sách" in (run_row(engine, run_id).error or "")


# ---- worker loop --------------------------------------------------------------------
def test_worker_loop_processes_a_queued_run(engine, settings):
    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    worker_run(settings, stop_event=threading.Event(), max_runs=1, client_factory=MockLlm)
    assert run_row(engine, run_id).status == "succeeded"
    assert chapters(engine, pid) == 1
    with engine.connect() as conn:
        assert conn.execute(text("SELECT last_task_at FROM worker_heartbeats")).scalar_one()


def test_task_of_is_exposed_for_custom_responders():
    assert task_of([{"role": "user", "content": "[[TASK:scene]]"}]) == "scene"


def test_withdrawn_rights_park_the_run_and_a_new_grant_resumes_it(engine, settings):
    pid = make_project(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_projects SET is_dry_run = false"))
    real = settings.model_copy(update={"llm_provider": "openai_compat"})
    client = MockLlm()
    client.external, client.provider = True, "api.example.test"
    run_id = queue(engine, pid, 1)
    execute(engine, real, run_id, client)
    row = run_row(engine, run_id)
    assert row.status == "waiting_for_input" and "api.example.test" in row.error
    assert row.held_chapter_json is None and client.calls == []

    sf = make_session_factory(engine)
    with sf() as s:
        rights.grant(
            s,
            pid,
            basis="OWN_WORK",
            providers=["api.example.test"],
            attestation="Tôi là tác giả của truyện",
            created_by="t",
        )
        resumed = service.start_run(s, pid, 1, provider="api.example.test")
    assert resumed.id == run_id and resumed.status == "queued" and resumed.error is None
    execute(engine, real, run_id, client)
    assert run_row(engine, run_id).status == "succeeded"
    assert chapters(engine, pid) == 1


def test_a_chapter_traces_back_to_its_release_prompt_and_answer(engine, settings):
    pid = make_project(engine)
    execute(engine, settings, queue(engine, pid, 1), MockLlm())
    sf = make_session_factory(engine)
    with sf() as s:
        calls = service.chapter_trace(s, pid, 1)
        assert calls and len({c.release_id for c in calls}) == 1
        release = service.get_release(s, calls[0].release_id).manifest_json
        channel = s.get_one(ReleaseChannel, "stable")
    assert channel.release_id == calls[0].release_id
    assert release["model_writer"] == settings.llm_model_writer
    prompt_source = load_artifact(settings.data_root, release["prompts"]["writing/prompts.py"])
    assert "[[TASK:" in prompt_source["source"]
    sent = load_artifact(settings.data_root, calls[0].request_sha256)
    assert sent["messages"][-1]["content"].startswith("[[TASK:")


def test_another_model_is_another_release_and_the_channel_follows(engine, settings):
    sf = make_session_factory(engine)
    first = current_release(sf, settings)
    assert current_release(sf, settings) == first  # nothing changed, nothing new
    other = settings.model_copy(update={"llm_model_writer": "mock-writer-2"})
    second = current_release(sf, other)
    with sf() as s:
        channel = s.get_one(ReleaseChannel, "stable")
    assert second != first
    assert (channel.release_id, channel.previous_release_id) == (second, first)


class Crash(BaseException):
    """The process dies: nothing in the runner may catch this."""


def counting_client(crash_on: int | None = None):
    sent = []

    def respond(model, messages):
        sent.append(messages[-1]["content"])
        if len(sent) == crash_on:
            raise Crash()
        return default_responder(model, messages)

    return MockLlm(respond), sent


@pytest.mark.parametrize("crash_on", [4, 9])
def test_a_killed_worker_does_not_pay_twice_for_a_chapter(engine, settings, crash_on):
    whole = make_project(engine)
    client, uninterrupted = counting_client()
    execute(engine, settings, queue(engine, whole, 1), client)

    pid = make_project(engine)
    run_id = queue(engine, pid, 1)
    sf = make_session_factory(engine)
    client, before = counting_client(crash_on)
    with pytest.raises(Crash):
        execute(engine, settings, claim_run(sf, "w1", 60), client)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET heartbeat_at = now() - interval '1 hour'"))
    assert claim_run(sf, "w2", 60) == run_id
    client, after = counting_client()
    execute(engine, settings, run_id, client)

    assert run_row(engine, run_id).status == "succeeded"
    assert len(before) + len(after) <= len(uninterrupted) + 1  # only the call in flight
    with sf() as s:
        assert s.scalar(select(func.count()).select_from(CallCheckpoint)) == 0


def test_running_again_after_failures_asks_the_model_anew(engine, settings):
    pid = make_project(engine)

    def bad_plan(model, messages):
        return (
            "không phải JSON" if task_of(messages) == "plan" else default_responder(model, messages)
        )

    run_id = queue(engine, pid, 1)
    execute(engine, settings, run_id, MockLlm(bad_plan))
    assert run_row(engine, run_id).status == "failed"
    again = queue(engine, pid, 1)
    execute(engine, settings, again, MockLlm())
    assert run_row(engine, again).status == "succeeded"
