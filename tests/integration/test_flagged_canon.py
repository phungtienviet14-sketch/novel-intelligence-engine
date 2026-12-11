"""Roadmap 1.10: canon from a chapter accepted with flags never reaches a prompt."""

import json
import random
import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import sessionmaker

from nie_core.db.models import (
    CanonFact,
    CanonThread,
    ChapterPlan,
    WritingProject,
    WritingRun,
)
from nie_core.llm.mock import default_responder, task_of
from nie_core.services import writing as service
from nie_core.writing import store
from nie_core.writing.engine import ChapterHeld, WritingEngine
from tests.integration.test_writing_engine import build, llm_settings

FLAGGED = {"accepted_with_flags": True}
OLD = "Bí ẩn thân thế của nhân vật chính"
NEW = "Kẻ thù mới trong tông môn"


@pytest.fixture
def settings(test_database_url):
    return llm_settings(test_database_url)


@pytest.fixture
def sf(engine):
    return sessionmaker(engine, expire_on_commit=False)


def _project(s) -> uuid.UUID:
    project = WritingProject(slug=f"co-{uuid.uuid4().hex[:6]}", title="Cờ")
    s.add(project)
    s.commit()
    return project.id


def _commit(s, pid, number, *, facts=(), opened=(), closed=(), flags=None):
    assert store.commit_chapter(
        s,
        project_id=pid,
        number=number,
        title="T",
        body=f"thân bài {number}.",
        summary=f"tóm tắt {number}",
        facts=list(facts),
        threads_opened=list(opened),
        threads_closed=list(closed),
        flags=flags if flags is not None else {"accepted_with_flags": False},
    )


def test_flagged_chapter_adds_no_facts_or_threads_but_keeps_its_summary(sf):
    with sf() as s:
        pid = _project(s)
        _commit(s, pid, 1, facts=["sự thật sạch"], opened=[OLD])
        _commit(s, pid, 2, facts=["sự thật bẩn"], opened=[NEW], flags=FLAGGED)
        canon = store.canon_snapshot(s, pid, 3)
    assert canon.facts == ["sự thật sạch"]
    assert canon.threads == [OLD]
    assert canon.summaries == [(1, "tóm tắt 1"), (2, "tóm tắt 2")]
    assert canon.tail == "thân bài 2."


def test_thread_closed_by_a_flagged_chapter_stays_open(sf):
    with sf() as s:
        pid = _project(s)
        _commit(s, pid, 1, opened=[OLD])
        _commit(s, pid, 2, closed=[OLD], flags=FLAGGED)
        assert store.canon_snapshot(s, pid, 3).threads == [OLD]
        # A later clean chapter can still close it.
        _commit(s, pid, 3, closed=[OLD])
        assert store.canon_snapshot(s, pid, 4).threads == []


def test_a_clean_chapter_can_establish_what_a_flagged_one_claimed(sf):
    with sf() as s:
        pid = _project(s)
        _commit(s, pid, 1, facts=["Lão tổ còn sống"], opened=[NEW], flags=FLAGGED)
        _commit(s, pid, 2, facts=["Lão tổ còn sống"], opened=[NEW])
        canon = store.canon_snapshot(s, pid, 3)
    assert canon.facts == ["Lão tổ còn sống"]
    assert canon.threads == [NEW]


def test_limits_count_only_clean_canon(sf):
    with sf() as s:
        pid = _project(s)
        _commit(s, pid, 1, facts=["sạch"], opened=[OLD])
        _commit(s, pid, 2, facts=["bẩn 1", "bẩn 2"], opened=[NEW], flags=FLAGGED)
        canon = store.canon_snapshot(s, pid, 3, max_facts=1, max_threads=1)
    assert (canon.facts, canon.threads) == (["sạch"], [OLD])


def test_canon_from_the_source_book_is_kept(sf):
    """Source facts point at chapter first-1, which has no row in ``chapters``."""
    with sf() as s:
        pid = _project(s)
        s.add(CanonFact(project_id=pid, fact="từ truyện gốc", source_chapter=60))
        s.add(CanonThread(project_id=pid, thread=OLD, opened_chapter=60))
        s.commit()
        _commit(s, pid, 61, closed=[OLD], flags=FLAGGED)
        canon = store.canon_snapshot(s, pid, 62)
    assert (canon.facts, canon.threads) == (["từ truyện gốc"], [OLD])


def test_rejecting_the_flagged_chapter_still_removes_its_rows(sf):
    with sf() as s:
        pid = _project(s)
        _commit(s, pid, 1, opened=[OLD])
        _commit(s, pid, 2, facts=["bẩn"], opened=[NEW], closed=[OLD], flags=FLAGGED)
        store.reject_chapter(s, pid, 2)
        s.commit()
        canon = store.canon_snapshot(s, pid, 3)
    assert (canon.facts, canon.threads) == ([], [OLD])


def test_no_prompt_after_an_accepted_flagged_chapter_carries_its_canon(engine, settings):
    bad_fact, bad_thread = "Sự thật bẩn của chương gắn cờ", "Tuyến bẩn của chương gắn cờ"
    state = {"chapter": 1, "checks": 0}
    prompts: dict[str, list[str]] = {}

    def verdict(*, heavy: bool, fact: str, thread: str) -> str:
        issue = {"mo_ta": "Người đã chết lại lên tiếng", "muc_do": "nặng"}
        return json.dumps(
            {
                "contradictions": [issue] if heavy else [],
                "summary": "tóm tắt",
                "new_facts": [fact],
                "threads_opened": [thread],
                "threads_closed": [],
                "hook": True,
            },
            ensure_ascii=False,
        )

    def responder(model, messages):
        task = task_of(messages)
        if state["chapter"] == 2:
            prompts.setdefault(task, []).append(messages[-1]["content"])
        if task != "check":
            return default_responder(model, messages)
        if state["chapter"] == 1:
            return verdict(heavy=True, fact=bad_fact, thread=bad_thread)
        state["checks"] += 1  # the first check of chapter 2 fails, so a revision is asked for
        return verdict(heavy=state["checks"] == 1, fact="Sự thật sạch", thread="Tuyến sạch")

    env = build(engine, settings, responder=responder)
    writer = WritingEngine(env.sf, env.llm, env.pid, rng=random.Random(3))
    with pytest.raises(ChapterHeld) as held:
        writer.write_chapter(1)
    with env.sf() as s:
        s.add(
            WritingRun(
                project_id=env.pid,
                target_chapters=2,
                status="waiting_for_input",
                held_chapter_json={"number": 1, **held.value.payload},
            )
        )
        s.commit()
        service.resolve_held(s, env.pid, "accept")
        s.execute(delete(ChapterPlan))  # chapter 2 is planned again, from the canon after ch. 1
        s.commit()

    state["chapter"] = 2
    assert writer.write_chapter(2).created

    assert {"plan", "scene", "pair", "check", "revise"} <= set(prompts)
    for task, sent in prompts.items():
        for prompt in sent:
            assert bad_fact not in prompt, task
            assert bad_thread not in prompt, task
