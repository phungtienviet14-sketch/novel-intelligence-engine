"""Engine and store behaviour added by the code review."""

import json
import random
import uuid
from collections import Counter

import pytest
from sqlalchemy import select

from nie_core.db.models import (
    CanonThread,
    Chapter,
    ChapterPlan,
    DecisionLog,
    SceneDraft,
    WritingProject,
)
from nie_core.db.session import make_session_factory, session_scope
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.mock import MockLlm, default_responder, make_prose, task_of
from nie_core.llm.types import LlmFormatError
from nie_core.writing import store
from nie_core.writing.engine import (
    REVISE_MAX_TOKENS,
    SCENE_MAX_TOKENS,
    ChapterHeld,
    WritingEngine,
)
from nie_core.writing.text import words
from tests.integration.test_writing_engine import (
    Env,
    build,
    count,
    counting_check,
    llm_settings,
    make_project,
)


@pytest.fixture
def settings(test_database_url):
    return llm_settings(test_database_url)


def cut_off(n: int = 600) -> str:
    return make_prose(random.Random(5), n).rstrip(".") + " và rồi hắn"


def on_scene_calls(overrides: dict[int, str]):
    """Replace the answer of the n-th scene call (0-based)."""
    state = {"n": 0}

    def responder(model, messages):
        if task_of(messages) == "scene":
            index, state["n"] = state["n"], state["n"] + 1
            if index in overrides:
                return overrides[index]
        return default_responder(model, messages)

    return responder


def on_task(task: str, answer: str):
    def responder(model, messages):
        return answer if task_of(messages) == task else default_responder(model, messages)

    return responder


def decisions(env: Env) -> list[tuple[str, str]]:
    with env.sf() as s:
        rows = s.execute(select(DecisionLog.kind, DecisionLog.detail).order_by(DecisionLog.id))
        return [(kind, detail) for kind, detail in rows]


# ---- drafts -------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["", cut_off()], ids=["empty", "cut-off"])
def test_unusable_draft_skips_the_judge(engine, settings, bad):
    env = build(engine, settings, responder=on_scene_calls({0: bad}))
    result = env.engine.write_chapter(1)
    assert result.created
    assert env.mock.tasks("pair") == 2  # scene 1 needed no judge
    assert any("chỉ một bản" in detail for kind, detail in decisions(env) if kind == "scene_pick")


def test_two_cut_off_drafts_are_still_judged(engine, settings):
    env = build(engine, settings, responder=on_scene_calls({0: cut_off(), 1: cut_off()}))
    assert env.engine.write_chapter(1).created
    assert env.mock.tasks("pair") == 3


def test_two_empty_drafts_are_a_format_error_and_nothing_is_saved(engine, settings):
    env = build(engine, settings, responder=on_scene_calls({0: "", 1: "  "}))
    with pytest.raises(LlmFormatError):
        env.engine.write_chapter(1)
    assert count(env, Chapter) == 0 and count(env, SceneDraft) == 0


@pytest.mark.parametrize("winner,shown", [("1", 1), (2, 2), ("2", 2)])
def test_judge_winner_is_honoured(engine, settings, winner, shown):
    env = build(engine, settings, responder=on_task("pair", json.dumps({"winner": winner})))
    env.engine.write_chapter(1)
    first = next(detail for kind, detail in decisions(env) if kind == "scene_pick")
    assert first.startswith(f"Cảnh 1: chọn bản {shown}/2")


def test_unclear_verdict_is_logged_as_a_fallback(engine, settings):
    env = build(engine, settings, responder=on_task("pair", '{"winner": "cả hai"}'))
    assert env.engine.write_chapter(1).created
    assert Counter(kind for kind, _ in decisions(env))["format_fallback"] == 3


def test_cut_off_edit_keeps_the_original_scene(engine, settings):
    env = build(engine, settings, responder=on_task("edit", cut_off()))
    result = env.engine.write_chapter(1)
    assert result.words >= 1500 and not result.flags["accepted_with_flags"]
    assert Counter(kind for kind, _ in decisions(env))["edit_rejected"] == 3


@pytest.mark.parametrize("rewrite", ["Quá ngắn.", cut_off(2000)], ids=["short", "cut-off"])
def test_unusable_rewrite_is_discarded(engine, settings, rewrite):
    bad_check = counting_check(bad_checks=99)

    def responder(model, messages):
        return rewrite if task_of(messages) == "revise" else bad_check(model, messages)

    env = build(engine, settings, responder=responder)
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(1)
    assert env.mock.tasks("revise") == 1
    assert held.value.payload["flags"]["evaluations"] == 1
    assert rewrite not in held.value.payload["body"]
    with env.sf() as s:
        assert s.scalar(select(Chapter.body)) is None


def test_short_scenes_are_rewritten_then_flagged(engine, settings):
    env = build(engine, settings, responder=on_task("scene", make_prose(random.Random(1), 80)))
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(1)
    flags = held.value.payload["flags"]
    assert flags["evaluations"] == 3
    assert "too_short" in {i["code"] for i in flags["issues"]}


def test_token_ceilings_leave_room_for_long_vietnamese_text(engine, settings):
    class Recording(MockLlm):
        def __init__(self, responder):
            super().__init__(responder)
            self.limits: dict[str, set[int]] = {}

        def complete(self, **kwargs):
            self.limits.setdefault(task_of(kwargs["messages"]), set()).add(kwargs["max_tokens"])
            return super().complete(**kwargs)

    pid = make_project(engine)
    sf = make_session_factory(engine)
    client = Recording(counting_check(bad_checks=1))
    llm = BudgetedLlm(client, sf, settings, pid, budget_usd=5.0)
    WritingEngine(sf, llm, pid, rng=random.Random(3)).write_chapter(1)

    assert client.limits["scene"] == {SCENE_MAX_TOKENS} and SCENE_MAX_TOKENS >= 4000
    assert client.limits["edit"] == {SCENE_MAX_TOKENS}
    assert client.limits["revise"] == {REVISE_MAX_TOKENS} and REVISE_MAX_TOKENS >= 12000


def test_decision_log_never_stores_a_key(engine, settings):
    env = build(engine, settings)
    env.engine.log("note", "khóa sk-abcdefgh12345678 bị từ chối")
    ((_, detail),) = decisions(env)
    assert "sk-abcdefgh12345678" not in detail and "REDACTED" in detail


# ---- story threads ------------------------------------------------------------------
def test_threads_open_and_close_through_the_judge_numbers(engine, settings):
    prompts: list[str] = []

    def responder(model, messages):
        if task_of(messages) == "check":
            prompts.append(messages[-1]["content"])
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    for number in (1, 2, 3):
        env.engine.write_chapter(number)

    assert "TUYẾN ĐANG MỞ" not in prompts[0]
    assert "0. Tuyến giả lập" in prompts[1]
    with env.sf() as s:
        rows = s.execute(
            select(CanonThread.opened_chapter, CanonThread.closed_chapter).order_by(
                CanonThread.opened_chapter
            )
        ).all()
    assert [tuple(r) for r in rows] == [(1, 2), (2, 3), (3, None)]


def commit(env, number, *, opened=(), closed=(), facts=(), body="một hai ba bốn năm."):
    with env.sf() as s:
        return store.commit_chapter(
            s,
            project_id=env.pid,
            number=number,
            title="T",
            body=body,
            summary=f"tóm tắt {number}",
            facts=list(facts),
            threads_opened=list(opened),
            threads_closed=list(closed),
            flags={},
        )


def open_threads(env) -> set[str]:
    with env.sf() as s:
        return set(
            s.scalars(select(CanonThread.thread).where(CanonThread.closed_chapter.is_(None)))
        )


MYSTERY = "Bí ẩn thân thế của nhân vật chính"
ENEMY = "Kẻ thù trong tông môn"


def test_reannounced_thread_is_not_duplicated(engine, settings):
    env = build(engine, settings)
    commit(env, 1, opened=[MYSTERY])
    commit(env, 2, opened=[MYSTERY.upper(), ENEMY])
    assert count(env, CanonThread) == 2


def test_a_stray_word_does_not_close_everything(engine, settings):
    env = build(engine, settings)
    commit(env, 1, opened=[MYSTERY, ENEMY])
    commit(env, 2, closed=["bí"])
    assert open_threads(env) == {MYSTERY, ENEMY}


def test_threads_close_by_exact_text_or_long_fragment(engine, settings):
    env = build(engine, settings)
    commit(env, 1, opened=[MYSTERY, ENEMY])
    commit(env, 2, closed=[ENEMY.upper()])
    assert open_threads(env) == {MYSTERY}
    commit(env, 3, closed=["thân thế của nhân vật"])
    assert open_threads(env) == set()


def test_a_chapter_cannot_close_the_thread_it_opens(engine, settings):
    env = build(engine, settings)
    commit(env, 1, opened=[MYSTERY], closed=[MYSTERY])
    assert open_threads(env) == {MYSTERY}


def test_word_count_follows_the_gate_rule(engine, settings):
    env = build(engine, settings)
    commit(env, 1, body="Hắn — lặng lẽ — bước đi.")
    with env.sf() as s:
        chapter = s.scalar(select(Chapter))
    assert chapter.word_count == len(words(chapter.body)) == 5


def test_canon_deltas_are_bounded_per_chapter(engine, settings):
    env = build(engine, settings)
    commit(
        env,
        1,
        facts=["x" * 900] + [f"sự thật {i}" for i in range(50)],
        opened=[f"tuyến số {i}" for i in range(25)],
    )
    with env.sf() as s:
        canon = store.canon_snapshot(s, env.pid, 2)
    assert len(canon.facts) == store.MAX_FACTS_PER_CHAPTER
    assert max(len(f) for f in canon.facts) == 400
    assert len(canon.threads) == store.MAX_THREADS_PER_CHAPTER


def test_canon_snapshot_limits_and_order(engine, settings):
    env = build(engine, settings)
    for n in range(1, 31):
        commit(env, n, facts=[f"sự thật {n}"], opened=[f"tuyến {n}"], body=f"thân bài {n}.")
    with env.sf() as s:
        canon = store.canon_snapshot(s, env.pid, 31, max_summaries=25, max_facts=10, max_threads=5)
        early = store.canon_snapshot(s, env.pid, 3)
        empty = store.canon_snapshot(s, env.pid, 1)
    assert [n for n, _ in canon.summaries] == list(range(6, 31))
    assert canon.facts == [f"sự thật {n}" for n in range(21, 31)]
    assert canon.threads == [f"tuyến {n}" for n in range(26, 31)]
    assert canon.tail == "thân bài 30."
    assert [n for n, _ in early.summaries] == [1, 2]
    assert (empty.summaries, empty.facts, empty.threads, empty.tail) == ([], [], [], "")


# ---- bible and plan -----------------------------------------------------------------
def test_bible_is_created_once(engine, settings):
    env = build(engine, settings)
    first = env.engine.ensure_bible()
    calls = len(env.mock.calls)
    assert env.engine.ensure_bible() == first and len(env.mock.calls) == calls


def test_out_of_range_premise_pick_uses_the_first(engine, settings):
    env = build(engine, settings, responder=on_task("pick_premise", '{"pick": 9}'))
    env.engine.ensure_bible()
    with env.sf() as s:
        project = s.get(WritingProject, env.pid)
    assert project.chosen_premise_json["logline"] == "Premise giả lập 0"


@pytest.mark.parametrize(
    "answer", ['{"premises": []}', '{"premises": "x"}', '{"premises": [1, 2]}', "{}"]
)
def test_bad_premise_list_is_rejected(engine, settings, answer):
    env = build(engine, settings, responder=on_task("premises", answer))
    with pytest.raises(LlmFormatError):
        env.engine.ensure_bible()


def test_empty_bible_is_rejected(engine, settings):
    env = build(engine, settings, responder=on_task("bible", "   "))
    with pytest.raises(LlmFormatError):
        env.engine.ensure_bible()


def test_invalid_json_is_asked_for_once_more(engine, settings):
    env = build(engine, settings, responder=on_task("premises", "không phải json"))
    with pytest.raises(LlmFormatError):
        env.engine.ensure_bible()
    assert len(env.mock.calls) == 2


def test_missing_project_is_reported(engine, settings):
    sf = make_session_factory(engine)
    pid = uuid.uuid4()
    llm = BudgetedLlm(MockLlm(), sf, settings, pid, budget_usd=5.0)
    with pytest.raises(LookupError):
        WritingEngine(sf, llm, pid).ensure_bible()


def test_plans_are_made_in_rolling_batches(engine, settings):
    env = build(engine, settings)
    env.engine.ensure_bible()
    env.engine.ensure_plan(1)
    assert count(env, ChapterPlan) == 5
    env.engine.ensure_plan(6)
    assert count(env, ChapterPlan) == 10 and env.mock.tasks("plan") == 2


def test_plan_that_never_reaches_the_chapter_fails_cleanly(engine, settings):
    one = json.dumps({"chapters": [{"scenes": [{"goal": "a"}, {"goal": "b"}]}]})
    env = build(engine, settings, responder=on_task("plan", one))
    env.engine.ensure_bible()
    with pytest.raises(LlmFormatError):
        env.engine.ensure_plan(10)
    assert env.mock.tasks("plan") == 4


# ---- session helper -----------------------------------------------------------------
def test_session_scope_commits_or_rolls_back(engine, monkeypatch):
    sf = make_session_factory(engine)
    project = {"title": "t", "budget_usd": 1}
    with session_scope(sf) as s:
        s.add(WritingProject(slug="giu-lai", **project))
    with pytest.raises(RuntimeError), session_scope(sf) as s:
        s.add(WritingProject(slug="bo-di", **project))
        s.flush()
        raise RuntimeError("hỏng giữa chừng")
    monkeypatch.setattr("nie_core.db.session.get_engine", lambda: engine)
    with session_scope() as s:
        assert list(s.scalars(select(WritingProject.slug))) == ["giu-lai"]
