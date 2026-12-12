from __future__ import annotations

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from nie_core.db.models import Chapter, Draft, WritingProject, WritingRun
from nie_core.llm.types import LeaseLost
from nie_core.writing import store
from nie_core.writing.runner import _heartbeat_hook, claim_lease


def _queued_run(engine):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="l1", title="L")
        s.add(p)
        s.commit()
        run = WritingRun(project_id=p.id, target_chapters=1)
        s.add(run)
        s.commit()
        return sf, p.id, run.id


def test_each_claim_bumps_the_epoch_and_the_old_worker_is_fenced(engine):
    sf, pid, rid = _queued_run(engine)
    first = claim_lease(sf, "w1", 120)
    assert first == (rid, 1)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET heartbeat_at = now() - interval '10 minutes'"))
    second = claim_lease(sf, "w2", 120)
    assert second == (rid, 2)

    # The old worker's heartbeat hook must refuse instead of keeping the run alive.
    with pytest.raises(LeaseLost):
        _heartbeat_hook(sf, rid, 1)()
    _heartbeat_hook(sf, rid, 2)()  # the current owner is fine

    # ... and a late commit from the old worker is rejected and writes nothing.
    with sf() as s, pytest.raises(LeaseLost):
        store.commit_chapter(
            s,
            project_id=pid,
            number=1,
            title="T",
            body="a b c",
            summary="",
            facts=[],
            threads_opened=[],
            threads_closed=[],
            flags={},
            lease=(rid, 1),
        )
    with sf() as s:
        assert s.scalars(select(Chapter)).first() is None
        assert store.commit_chapter(
            s,
            project_id=pid,
            number=1,
            title="T",
            body="a b c",
            summary="",
            facts=[],
            threads_opened=[],
            threads_closed=[],
            flags={},
            lease=(rid, 2),
        )


def test_a_worker_that_lost_its_lease_cannot_overwrite_scenes_or_drafts(engine):
    sf, pid, rid = _queued_run(engine)
    assert claim_lease(sf, "w1", 120) == (rid, 1)
    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET heartbeat_at = now() - interval '10 minutes'"))
    assert claim_lease(sf, "w2", 120) == (rid, 2)  # the new owner
    payload = {"title": "T", "body": "a b c", "summary": ""}

    with sf() as s:
        store.save_scene_draft(s, pid, 1, 0, "của chủ mới", lease=(rid, 2))
        draft_id = store.save_draft(s, pid, 1, payload, status="REVIEWING", lease=(rid, 2))
        s.commit()

    with sf() as s, pytest.raises(LeaseLost):
        store.save_scene_draft(s, pid, 1, 0, "của chủ cũ", lease=(rid, 1))
    with sf() as s, pytest.raises(LeaseLost):
        store.save_draft(s, pid, 1, payload, status="REVIEWING", lease=(rid, 1))

    with sf() as s:
        assert store.scene_drafts(s, pid, 1) == {0: "của chủ mới"}
        statuses = {d.id: d.status for d in s.scalars(select(Draft))}
    assert statuses == {draft_id: "REVIEWING"}  # not superseded, no second draft
