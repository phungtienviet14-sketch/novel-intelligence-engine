from __future__ import annotations

import httpx
import pytest
from sqlalchemy.orm import sessionmaker

from nie_core.config import Settings
from nie_core.db.models import (
    EgressEvent,
    NovelProject,
    NovelSource,
    SourceRevision,
    WritingProject,
)
from nie_core.errors import ValidationFailed
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.openai_compat import OpenAICompatClient
from nie_core.llm.rights import RightsDenied
from nie_core.services import rights

MSG = [{"role": "user", "content": "xin chào"}]
OK = {
    "choices": [{"message": {"content": "ok"}}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 1},
}


def _setup(engine, settings: Settings, handler, **kw):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="r1", title="R")
        s.add(p)
        s.commit()
        pid = p.id
    client = OpenAICompatClient(
        "https://api.example.test/v1",
        "k",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _: None,
        **kw,
    )
    return sf, pid, BudgetedLlm(client, sf, settings, pid, budget_usd=5.0)


def test_no_grant_means_zero_requests(engine, api_settings):
    hits = []
    sf, pid, llm = _setup(
        engine, api_settings, lambda r: hits.append(r) or httpx.Response(200, json=OK)
    )
    with pytest.raises(RightsDenied):
        llm.complete(role="writer", messages=MSG)
    assert hits == []
    with sf() as s:
        assert s.query(EgressEvent).filter_by(decision="DENY").count() == 1


def test_grant_allows_then_revocation_stops_retry(engine, api_settings):
    sf = None
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            with sf() as s:
                rights.revoke(s, pid)  # revoked while the first attempt is failing
            return httpx.Response(503)
        return httpx.Response(200, json=OK)

    sf, pid, llm = _setup(engine, api_settings, handler)
    with sf() as s:
        rights.grant(
            s,
            pid,
            basis="OWN_WORK",
            providers=["api.example.test"],
            attestation="Tôi là tác giả của truyện",
            created_by="t",
        )
    with pytest.raises(RightsDenied):
        llm.complete(role="writer", messages=MSG)
    assert len(calls) == 1


def test_grant_for_other_provider_is_not_enough(engine, api_settings):
    sf, pid, llm = _setup(engine, api_settings, lambda r: httpx.Response(200, json=OK))
    with sf() as s:
        rights.grant(
            s,
            pid,
            basis="OWN_WORK",
            providers=["other.test"],
            attestation="Tôi là tác giả của truyện",
            created_by="t",
        )
    with pytest.raises(RightsDenied):
        llm.complete(role="writer", messages=MSG)


def test_unverified_source_cannot_claim_own_work(engine):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="r2", title="R2", data_class="UNVERIFIED_SOURCE")
        s.add(p)
        s.commit()
        with pytest.raises(ValidationFailed):
            rights.grant(
                s,
                p.id,
                basis="OWN_WORK",
                providers=["x"],
                attestation="Tôi là tác giả của truyện",
                created_by="t",
            )


def test_continuation_marked_own_work_still_cannot_claim_it(engine):
    """Rows written before 0005 kept data_class OWN_WORK; the source link must still count."""
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        revision = _source_revision(s)
        p = WritingProject(slug="r3", title="R3", source_revision_id=revision.id)
        s.add(p)
        s.commit()
        with pytest.raises(ValidationFailed):
            rights.grant(
                s,
                p.id,
                basis="OWN_WORK",
                providers=["x"],
                attestation="Tôi là tác giả của truyện",
                created_by="t",
            )


def _source_revision(session):
    novel = NovelProject(slug="n1", title="N", primary_language="vi")
    source = NovelSource(project=novel, source_name="a.epub", source_type="translation")
    revision = SourceRevision(
        source=source,
        revision_label="aaaa",
        file_path="originals/a.epub",
        file_sha256="a" * 64,
        file_size_bytes=1,
        ingestion_status="completed",
    )
    session.add(novel)
    session.flush()
    return revision
