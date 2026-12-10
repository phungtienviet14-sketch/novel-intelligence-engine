from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from nie_core.db.models import (
    CanonFact,
    CanonThread,
    Chapter,
    SceneDraft,
    WritingProject,
    WritingRun,
)
from nie_core.errors import ConflictError
from nie_core.services import writing as service
from nie_core.writing import store


def _commit(s, pid, n, **kw):
    base = dict(
        project_id=pid,
        number=n,
        title="T",
        body="một hai ba",
        summary="s",
        facts=[],
        threads_opened=[],
        threads_closed=[],
        flags={},
    )
    base.update(kw)
    assert store.commit_chapter(s, **base)


def test_rejecting_a_chapter_restores_canon_and_reopens_threads(engine):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="h1", title="H")
        s.add(p)
        s.commit()
        _commit(s, p.id, 1, facts=["a"], threads_opened=["bí mật"])
        _commit(s, p.id, 2, facts=["b"], threads_opened=["mới"], threads_closed=["bí mật"])
        service.reject_chapter(s, p.id, 2)
        assert [c.number for c in s.scalars(select(Chapter))] == [1]
        assert [f.fact for f in s.scalars(select(CanonFact))] == ["a"]
        threads = {t.thread: t.closed_chapter for t in s.scalars(select(CanonThread))}
        assert threads == {"bí mật": None}
        with pytest.raises(ConflictError):
            service.reject_chapter(s, p.id, 5)


def test_rewrite_discards_drafts_and_requeues(engine):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="h2", title="H2")
        s.add(p)
        s.commit()
        store.save_scene_draft(s, p.id, 1, 0, "nháp")
        s.add(
            WritingRun(
                project_id=p.id,
                target_chapters=1,
                status="waiting_for_input",
                held_chapter_json={
                    "number": 1,
                    "title": "T",
                    "body": "x",
                    "summary": "",
                    "flags": {"issues": []},
                },
            )
        )
        s.commit()
        out = service.resolve_held(s, p.id, "rewrite")
        assert out.status == "queued" and out.held_chapter is None
        assert s.scalars(select(SceneDraft)).first() is None
        assert s.scalars(select(Chapter)).first() is None
