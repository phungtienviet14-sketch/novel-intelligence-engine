import json
import random
import uuid
from dataclasses import dataclass
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import (
    CanonFact,
    Chapter,
    DecisionLog,
    ModelInvocation,
    SceneDraft,
    WritingProject,
)
from nie_core.db.session import make_session_factory
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.mock import MockLlm, default_responder, make_prose, task_of
from nie_core.llm.types import BudgetExceeded, LlmTruncated
from nie_core.writing import store
from nie_core.writing.engine import MAX_REVISIONS, ChapterHeld, WritingEngine


def llm_settings(url: str, **kw) -> Settings:
    return Settings(
        _env_file=None,
        database_url=url,
        env="test",
        log_level="WARNING",
        llm_provider="mock",
        llm_model_writer="mock-writer",
        llm_model_judge="mock-judge",
        llm_budget_usd=5.0,
        **kw,
    )


def make_project(engine, *, budget: float = 5.0) -> uuid.UUID:
    sf = make_session_factory(engine)
    with sf() as session:
        project = WritingProject(
            slug=f"thu-{uuid.uuid4().hex[:6]}",
            title="Thử",
            brief_json={"idea": "tu sĩ nhỏ bé"},
            budget_usd=Decimal(str(budget)),
            is_dry_run=True,
        )
        session.add(project)
        session.commit()
        return project.id


@dataclass
class Env:
    sf: sessionmaker[Session]
    mock: MockLlm
    llm: BudgetedLlm
    engine: WritingEngine
    pid: uuid.UUID


def build(engine, settings: Settings, *, responder=None, budget: float = 5.0) -> Env:
    pid = make_project(engine, budget=budget)
    sf = make_session_factory(engine)
    mock = MockLlm(responder)
    llm = BudgetedLlm(mock, sf, settings, pid, budget_usd=budget)
    return Env(sf, mock, llm, WritingEngine(sf, llm, pid, rng=random.Random(3)), pid)


def counting_check(bad_checks: int):
    """Judge reports a heavy contradiction in the first ``bad_checks`` chapter checks."""
    state = {"n": 0}

    def responder(model, messages):
        if task_of(messages) == "check":
            state["n"] += 1
            if state["n"] <= bad_checks:
                return json.dumps(
                    {
                        "contradictions": [
                            {"mo_ta": "Người đã chết lại lên tiếng", "muc_do": "nặng"}
                        ],
                        "summary": "tóm tắt",
                        "new_facts": ["Sự thật A"],
                        "threads_opened": [],
                        "threads_closed": [],
                        "hook": True,
                    },
                    ensure_ascii=False,
                )
        return default_responder(model, messages)

    return responder


@pytest.fixture
def settings(test_database_url) -> Settings:
    return llm_settings(test_database_url)


def count(env: Env, model) -> int:
    with env.sf() as s:
        return s.scalars(select(func.count()).select_from(model)).one()


def test_writes_one_chapter_end_to_end(engine, settings):
    env = build(engine, settings)
    result = env.engine.write_chapter(1)

    assert result.created and result.words >= 1500
    assert not result.flags["accepted_with_flags"]
    with env.sf() as s:
        chapter = s.scalar(select(Chapter))
        assert chapter.title == "Chương giả lập 1" and chapter.summary
        project = s.get(WritingProject, env.pid)
        assert project.bible_md and project.chosen_premise_json
    assert count(env, CanonFact) >= 1
    assert count(env, SceneDraft) == 0
    assert count(env, ModelInvocation) > 10
    assert count(env, DecisionLog) > 3


def test_chapter_two_sees_canon_from_chapter_one(engine, settings):
    env = build(engine, settings)
    env.engine.write_chapter(1)
    env.engine.write_chapter(2)
    with env.sf() as s:
        canon = store.canon_snapshot(s, env.pid, 3)
    assert [n for n, _ in canon.summaries] == [1, 2]
    assert len(canon.facts) == 2 and canon.tail


def test_is_idempotent(engine, settings):
    env = build(engine, settings)
    env.engine.write_chapter(1)
    calls = len(env.mock.calls)
    again = env.engine.write_chapter(1)
    assert not again.created
    assert len(env.mock.calls) == calls
    assert count(env, Chapter) == 1


def test_a_cut_off_bible_is_asked_again_shorter_without_paying_for_the_premises_twice(
    engine, settings
):
    state = {"bible": 0}

    def responder(model, messages):
        if task_of(messages) == "bible":
            state["bible"] += 1
            if state["bible"] == 1:
                raise LlmTruncated("length", "# Bible chưa xong")
            assert "NGẮN GỌN" in messages[-1]["content"]
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    bible = env.engine.ensure_bible()

    assert bible and state["bible"] == 2
    assert env.mock.tasks("premises") == 1 and env.mock.tasks("pick_premise") == 1
    with env.sf() as s:
        assert s.get(WritingProject, env.pid).bible_md == bible


def test_a_bible_cut_off_twice_fails_instead_of_looping(engine, settings):
    def responder(model, messages):
        if task_of(messages) == "bible":
            raise LlmTruncated("length", "# Bible chưa xong")
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    with pytest.raises(LlmTruncated):
        env.engine.ensure_bible()
    assert env.mock.tasks("bible") == 2
    # the chosen premise was kept: asking again does not pay for the premises or the pick again
    with pytest.raises(LlmTruncated):
        env.engine.ensure_bible()
    assert env.mock.tasks("premises") == 1 and env.mock.tasks("pick_premise") == 1
    assert env.mock.tasks("bible") == 4


def test_extraction_cut_off_once_is_asked_again_shorter(engine, settings):
    state = {"n": 0}

    def responder(model, messages):
        if task_of(messages) == "extract":
            state["n"] += 1
            if state["n"] == 1:
                raise LlmTruncated("length", '{"entities": [{"name": "Lan"')
            assert "TỐI ĐA 20" in messages[-1]["content"]
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    result = env.engine.write_chapter(1)

    assert state["n"] == 2
    assert not result.flags["accepted_with_flags"]
    assert "extract.schema_invalid" not in {i["code"] for i in result.flags["issues"]}


def test_extraction_cut_off_twice_still_blocks_the_chapter(engine, settings):
    def responder(model, messages):
        if task_of(messages) == "extract":
            raise LlmTruncated("length", "{")
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(1)
    assert env.mock.tasks("extract") == 2
    assert "extract.schema_invalid" in {i["code"] for i in held.value.payload["flags"]["issues"]}


def test_a_cut_off_judge_is_asked_for_a_shorter_answer_not_the_same_question(engine, settings):
    seen = []

    def responder(model, messages):
        if task_of(messages) == "check":
            seen.append("TỐI ĐA" in messages[-1]["content"])
            if len(seen) == 1:
                raise LlmTruncated("length", '{"contradictions": [{"mo_ta": "')
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    result = env.engine.write_chapter(1)

    assert seen[:2] == [False, True]  # the retry is the compact form, not a repeat
    assert "judge_failed" not in {i["code"] for i in result.flags["issues"]}


def test_judge_uses_a_different_model_than_the_writer(engine, settings):
    env = build(engine, settings)
    env.engine.write_chapter(1)
    judge_tasks = {t for t, m in env.mock.calls if m == "mock-judge"}
    writer_tasks = {t for t, m in env.mock.calls if m == "mock-writer"}
    assert judge_tasks == {"pick_premise", "pair", "check", "extract"}
    assert {"premises", "bible", "plan", "scene", "edit"} <= writer_tasks
    assert not judge_tasks & {"scene", "revise"}


def test_scene_drafts_are_reused_after_a_crash(engine, settings):
    env = build(engine, settings)
    # a first scene was accepted before the previous process died
    env.engine.ensure_bible()
    env.engine.ensure_plan(1)
    with env.sf() as s:
        store.save_scene_draft(s, env.pid, 1, 0, make_prose(random.Random(1), 600))
        s.commit()
    before = env.mock.tasks("scene")
    env.engine.write_chapter(1)
    assert env.mock.tasks("scene") - before == 4  # scenes 2 and 3, two drafts each
    assert count(env, SceneDraft) == 0


def test_heavy_contradiction_triggers_rewrite_then_passes(engine, settings):
    env = build(engine, settings, responder=counting_check(bad_checks=1))
    result = env.engine.write_chapter(1)
    assert env.mock.tasks("revise") == 1
    assert result.flags["evaluations"] == 2
    assert not result.flags["accepted_with_flags"]


def test_runs_out_of_rewrites_then_holds_the_chapter_out_of_canon(engine, settings):
    env = build(engine, settings, responder=counting_check(bad_checks=99))
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(1)
    flags = held.value.payload["flags"]
    assert env.mock.tasks("revise") == MAX_REVISIONS
    assert flags["evaluations"] == MAX_REVISIONS + 1
    assert any(i["code"] == "contradiction" for i in flags["issues"])
    assert count(env, Chapter) == 0 and count(env, CanonFact) == 0
    with env.sf() as s:
        kinds = set(s.scalars(select(DecisionLog.kind)))
    assert {"revision", "chapter_held"} <= kinds


def test_garbage_chapter_judge_blocks_the_chapter(engine, settings):
    def responder(model, messages):
        if task_of(messages) in {"pair", "pick_premise", "check"}:
            return "tôi không biết trả lời JSON"
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(1)
    assert "judge_failed" in {i["code"] for i in held.value.payload["flags"]["issues"]}
    assert env.mock.tasks("revise") == 0  # rewriting cannot fix a missing judge
    assert count(env, Chapter) == 0 and count(env, CanonFact) == 0


@pytest.mark.parametrize(
    "reply",
    ['{}', '{"note": "ok"}', '{"contradictions": "không có"}', '{"contradictions": null}'],
)
def test_a_judge_reply_of_the_wrong_shape_is_a_failed_review_not_a_pass(engine, settings, reply):
    def responder(model, messages):
        if task_of(messages) == "check":
            return reply
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(1)
    assert "judge_failed" in {i["code"] for i in held.value.payload["flags"]["issues"]}
    assert count(env, Chapter) == 0


def test_canon_commit_is_atomic(engine, settings, monkeypatch):
    env = build(engine, settings)

    def explode(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(store, "clear_drafts", explode)
    with pytest.raises(RuntimeError):
        env.engine.write_chapter(1)
    assert count(env, Chapter) == 0
    assert count(env, CanonFact) == 0
    assert count(env, SceneDraft) == 3  # drafts survive, so a retry resumes


def test_commit_chapter_directly_is_idempotent(engine, settings):
    env = build(engine, settings)
    kwargs = dict(
        project_id=env.pid,
        number=1,
        title="T",
        body="một hai ba",
        summary="s",
        facts=["f1", "F1", " ", 5],
        threads_opened=["t1"],
        threads_closed=[],
        flags={},
    )
    with env.sf() as s:
        assert store.commit_chapter(s, **kwargs) is True
    with env.sf() as s:
        assert store.commit_chapter(s, **kwargs) is False
    assert count(env, Chapter) == 1
    assert count(env, CanonFact) == 1  # "F1" duplicate, blank and non-string dropped


def test_budget_is_a_hard_stop(engine, settings):
    env = build(engine, settings, budget=0.01)
    with pytest.raises(BudgetExceeded):
        env.engine.write_chapter(1)
    assert env.llm.spent_usd() <= 0.01
    assert env.llm.spent_usd() == pytest.approx(float(sum(u for u in _usage(env))), abs=1e-9)


def _usage(env: Env):
    with env.sf() as s:
        return list(s.scalars(select(ModelInvocation.cost_usd)))
