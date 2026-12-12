"""What rights.grant refuses before it writes anything. A stub session proves nothing is added."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import get_args

import pytest

from nie_core.errors import ValidationFailed
from nie_core.schemas.writing import RightsBasis
from nie_core.services import rights


class StubSession:
    def __init__(self, project: object) -> None:
        self.project = project
        self.added: list[object] = []
        self.commits = 0

    def get(self, _model: object, _id: object) -> object:
        return self.project

    def add(self, row: object) -> None:
        self.added.append(row)

    def commit(self) -> None:
        self.commits += 1

    def refresh(self, _row: object) -> None:
        pass


def own_story() -> StubSession:
    return StubSession(SimpleNamespace(source_revision_id=None, data_class="USER_OWNED"))


def grant(session: StubSession, **change):
    args = {
        "basis": "OWN_WORK",
        "providers": ["api.deepseek.com"],
        "attestation": "Tôi là tác giả của truyện này",
        "created_by": "test",
    } | change
    return rights.grant(session, uuid.uuid4(), **args)  # type: ignore[arg-type]


def test_the_basis_enum_matches_the_service():
    assert get_args(RightsBasis) == rights.BASES


def test_research_exception_cannot_open_the_gate():
    """One EXTERNAL_PROCESSING op also covers generation, which that basis never allows."""
    assert "RESEARCH_EXCEPTION" not in rights.BASES
    session = StubSession(
        SimpleNamespace(source_revision_id=uuid.uuid4(), data_class="UNVERIFIED_SOURCE")
    )
    for story in (own_story(), session):
        with pytest.raises(ValidationFailed, match="RESEARCH_EXCEPTION"):
            grant(story, basis="RESEARCH_EXCEPTION", attestation="nghien cuu ca nhan")
        assert story.added == [] and story.commits == 0


@pytest.mark.parametrize("days", [0, -1, -30])
def test_a_grant_cannot_expire_at_once_or_never_through_zero(days):
    session = own_story()
    with pytest.raises(ValidationFailed, match="expires"):
        grant(session, expires_days=days)
    assert session.added == []


@pytest.mark.parametrize(
    "provider",
    [
        "https://api.deepseek.com",
        "api.deepseek.com/v1",
        "api.deepseek.com:443",
        "*.deepseek.com",
        "",
        "api deepseek",
    ],
)
def test_a_provider_must_be_a_bare_host_name(provider):
    session = own_story()
    with pytest.raises(ValidationFailed, match="Nhà cung cấp"):
        grant(session, providers=[provider])
    assert session.added == []


def test_provider_names_are_stored_the_way_the_gate_compares_them():
    session = own_story()
    row = grant(session, providers=["  API.DeepSeek.com ", "api.deepseek.com"], expires_days=30)
    assert row.allowed_providers == ["api.deepseek.com"]
    assert row.expires_at is not None
