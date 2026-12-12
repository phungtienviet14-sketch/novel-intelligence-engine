"""Rights endpoints. A grant lets content leave the machine, so most of this is what is refused."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import get_args

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from nie_api.main import create_app
from nie_core import rights_cli
from nie_core.db.models import RightsGrant, WritingProject
from nie_core.db.session import make_session_factory
from nie_core.llm.rights import has_active_grant
from nie_core.schemas.writing import RightsBasis
from nie_core.services import rights
from tests.integration.test_writing_engine import llm_settings, make_project

BASE = "/api/v1/writing/projects"
GRANT = {
    "basis": "OWN_WORK",
    "providers": ["api.deepseek.com"],
    "attestation": "Tôi là tác giả của truyện này",
}
# The test client's own origin, i.e. a page served by the API itself.
SAME_ORIGIN = "http://testserver"
FOREIGN_ORIGINS = [
    "https://evil.example",
    "null",  # sandboxed frames, file:// pages and no-referrer form posts
    "http://testserver:5173",  # same host, another port
    "https://testserver",  # same host, another scheme
    "http://localhost:5173",  # on the CORS allow list, which does not cover grants
]


def url(project_id) -> str:
    return f"{BASE}/{project_id}/rights"


def allowed(engine, project_id, provider="api.deepseek.com") -> bool:
    with make_session_factory(engine)() as s:
        return has_active_grant(s, project_id, provider)


def grants(engine) -> int:
    with make_session_factory(engine)() as s:
        return s.scalars(select(func.count()).select_from(RightsGrant)).one()


def test_the_basis_enum_matches_the_service():
    assert get_args(RightsBasis) == rights.BASES


def test_grant_list_and_revoke(client, engine):
    pid = make_project(engine)
    assert client.get(url(pid)).json() == []

    created = client.post(url(pid), json=GRANT)
    assert created.status_code == 201
    body = created.json()
    assert body["basis"] == "OWN_WORK" and body["created_by"] == "api"
    assert body["allowed_providers"] == ["api.deepseek.com"]
    assert body["permitted_ops"] == ["EXTERNAL_PROCESSING"]
    assert body["attestation_text"] == GRANT["attestation"]
    assert body["expires_at"] is None and body["revoked_at"] is None and body["active"]
    assert allowed(engine, pid)

    assert client.get(url(pid)).json() == [body]

    revoked = client.delete(url(pid))
    assert revoked.status_code == 200 and revoked.json() == {"revoked": 1}
    assert not allowed(engine, pid)
    [listed] = client.get(url(pid)).json()
    assert listed["id"] == body["id"] and listed["revoked_at"] and not listed["active"]
    assert client.delete(url(pid)).json() == {"revoked": 0}


def test_revoking_one_story_leaves_the_others(client, engine):
    mine, other = make_project(engine), make_project(engine)
    client.post(url(mine), json=GRANT)
    client.post(url(other), json=GRANT)
    assert client.delete(url(mine)).json() == {"revoked": 1}
    assert not allowed(engine, mine) and allowed(engine, other)


def test_expiry_and_provider_normalisation(client, engine):
    pid = make_project(engine)
    body = client.post(
        url(pid),
        json=GRANT | {"expires_days": 30, "providers": ["API.DeepSeek.com", "api.deepseek.com"]},
    ).json()
    assert body["allowed_providers"] == ["api.deepseek.com"]
    created, expires = (datetime.fromisoformat(body[k]) for k in ("created_at", "expires_at"))
    assert abs(expires - created - timedelta(days=30)) < timedelta(minutes=1)
    assert body["active"] and allowed(engine, pid)


def test_an_expired_grant_is_listed_as_inactive(client, engine):
    pid = make_project(engine)
    client.post(url(pid), json=GRANT | {"expires_days": 1})
    with make_session_factory(engine)() as s:
        s.query(RightsGrant).update({"expires_at": func.now() - timedelta(minutes=1)})
        s.commit()
    [listed] = client.get(url(pid)).json()
    assert not listed["active"] and not allowed(engine, pid)


def test_unknown_project_is_404(client):
    missing = url(uuid.uuid4())
    for response in (client.get(missing), client.post(missing, json=GRANT), client.delete(missing)):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_a_continuation_cannot_be_granted_as_own_work(client, engine):
    with make_session_factory(engine)() as s:
        project = WritingProject(slug="c1", title="C", data_class="UNVERIFIED_SOURCE")
        s.add(project)
        s.commit()
        pid = project.id
    refused = client.post(url(pid), json=GRANT)
    assert refused.status_code == 422 and grants(engine) == 0
    assert "LICENSE" in refused.json()["error"]["message"]
    licence = GRANT | {"basis": "LICENSE"}
    unproven = client.post(url(pid), json=licence | {"evidence_ref": "  "})
    assert unproven.status_code == 422 and grants(engine) == 0
    proven = client.post(url(pid), json=licence | {"evidence_ref": "thu/2026-12-01.eml"})
    assert proven.status_code == 201 and proven.json()["evidence_ref"] == "thu/2026-12-01.eml"


@pytest.mark.parametrize(
    "change",
    [
        {"basis": "FAIR_USE"},
        {"basis": "own_work"},
        {"basis": "RESEARCH_EXCEPTION"},
        {"providers": []},
        {"providers": "api.deepseek.com"},
        {"providers": [""]},
        {"providers": ["https://api.deepseek.com"]},
        {"providers": ["api.deepseek.com/v1"]},
        {"providers": ["api.deepseek.com:443"]},
        {"providers": ["*.deepseek.com"]},
        {"providers": ["*"]},
        {"providers": [" api.deepseek.com"]},
        {"providers": ["api.deepseek.com\n"]},
        {"providers": ["api..deepseek.com"]},
        {"providers": ["-api.deepseek.com"]},
        {"providers": ["a" * 64 + ".com"]},
        {"providers": [".".join(["a" * 60] * 5)]},
        {"providers": [f"p{i}.example" for i in range(11)]},
        {"attestation": "ngắn quá"},
        {"attestation": "   abc      "},
        {"attestation": "a b c d e"},
        {"attestation": "​" * 20},
        {"attestation": "Tôi là tác giả\x00 của truyện"},
        {"attestation": "x" * 2001},
        {"expires_days": 0},
        {"expires_days": -1},
        {"expires_days": 3651},
        {"expires_days": "30"},
        {"expires_days": 1.5},
        {"expires_days": True},
        {"created_by": "someone else"},
        {"permitted_ops": ["EXTERNAL_PROCESSING"]},
    ],
)
def test_invalid_grants_are_refused(client, engine, change):
    pid = make_project(engine)
    response = client.post(url(pid), json=GRANT | change)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_failed"
    assert grants(engine) == 0


@pytest.mark.parametrize("missing", ["basis", "providers", "attestation"])
def test_required_fields(client, engine, missing):
    pid = make_project(engine)
    body = {k: v for k, v in GRANT.items() if k != missing}
    assert client.post(url(pid), json=body).status_code == 422
    assert grants(engine) == 0


# ---- a web page the owner visits -----------------------------------------------------
@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
@pytest.mark.parametrize(
    "content_type", ["application/json", "text/plain", "application/x-www-form-urlencoded", None]
)
def test_another_origin_cannot_create_a_grant(client, engine, origin, content_type):
    pid = make_project(engine)
    headers = {"Origin": origin} | ({"Content-Type": content_type} if content_type else {})
    response = client.post(url(pid), content=json.dumps(GRANT).encode(), headers=headers)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "forbidden"
    assert grants(engine) == 0


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
def test_another_origin_cannot_revoke(client, engine, origin):
    pid = make_project(engine)
    assert client.post(url(pid), json=GRANT).status_code == 201
    assert client.delete(url(pid), headers={"Origin": origin}).status_code == 403
    assert allowed(engine, pid)


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_the_preflight_of_a_foreign_page_is_refused(client, method):
    response = client.options(
        url(uuid.uuid4()),
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": method},
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_a_foreign_page_cannot_read_the_grants(client, engine):
    pid = make_project(engine)
    response = client.get(url(pid), headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_a_rebound_host_name_is_refused(client, engine):
    pid = make_project(engine)
    headers = {"Host": "evil.example", "Origin": "http://evil.example"}
    assert client.post(url(pid), json=GRANT, headers=headers).status_code == 400
    assert grants(engine) == 0


@pytest.mark.parametrize(
    "content_type",
    [None, "text/plain", "text/json", "application/x-www-form-urlencoded", "application/ld+json"],
)
def test_a_grant_must_be_sent_as_json(client, engine, content_type):
    """FastAPI's own strictness is a default of recent versions; the route does not rely on it."""
    pid = make_project(engine)
    response = client.post(
        url(pid),
        content=json.dumps(GRANT).encode(),
        headers={"Content-Type": content_type} if content_type else {},
    )
    assert response.status_code == 415, response.text
    assert response.json()["error"]["code"] == "unsupported_media_type"
    assert grants(engine) == 0


@pytest.mark.parametrize("host", ["testserver", "127.0.0.1:8000", "localhost:8000"])
def test_the_api_s_own_pages_and_scripts_are_accepted(client, engine, host):
    """Pages the API serves send their own origin; curl and PowerShell send none."""
    pid = make_project(engine)
    own = {"Host": host, "Origin": f"http://{host}"}
    headers = own | {"Content-Type": "application/json; charset=utf-8"}
    content = json.dumps(GRANT).encode()
    assert client.post(url(pid), content=content, headers=headers).status_code == 201
    assert client.delete(url(pid), headers=own).json() == {"revoked": 1}
    assert client.post(url(pid), json=GRANT, headers={"Host": host}).status_code == 201
    assert client.delete(url(pid), headers={"Host": host}).json() == {"revoked": 1}


def test_same_origin_is_the_test_client_default(client, engine):
    pid = make_project(engine)
    response = client.post(url(pid), json=GRANT, headers={"Origin": SAME_ORIGIN})
    assert response.status_code == 201


def test_the_reader_can_ask_which_provider_a_grant_must_name(client):
    # The test app uses the mock provider: nothing leaves the machine, so there is nothing to grant.
    assert client.get("/api/v1/writing/provider").json() == {
        "host": "api.deepseek.com",
        "external": False,
    }


def test_a_real_provider_is_reported_as_external(api_settings, engine):
    settings = api_settings.model_copy(
        update={"llm_provider": "openai_compat", "llm_base_url": "https://API.Example.test/v1"}
    )
    with TestClient(create_app(settings, engine)) as real:
        assert real.get("/api/v1/writing/provider").json() == {
            "host": "api.example.test",
            "external": True,
        }


def test_a_real_provider_run_is_not_queued_without_a_grant(api_settings, engine):
    settings = api_settings.model_copy(update={"llm_provider": "openai_compat"})
    pid = make_project(engine)
    runs = f"{BASE}/{pid}/runs"
    with TestClient(create_app(settings, engine)) as real:
        refused = real.post(runs, json={"chapters": 1})
        assert refused.status_code == 409 and "api.deepseek.com" in refused.text
        assert real.post(url(pid), json=GRANT).status_code == 201
        assert real.post(runs, json={"chapters": 1}).status_code == 201


def test_the_status_command_lists_every_grant(engine, test_database_url, monkeypatch, capsys):
    pid = make_project(engine)
    monkeypatch.setattr(rights_cli, "get_settings", lambda: llm_settings(test_database_url))
    assert rights_cli.main(["status", str(pid)]) == 0
    assert "Chưa có quyền" in capsys.readouterr().out
    grant = ["grant", str(pid), "--provider", "x.test", "--basis", "LICENSE"]
    grant += ["--attest", "Có giấy phép của chủ sách"]
    assert rights_cli.main(grant) == 1  # a licence without its evidence
    assert rights_cli.main([*grant, "--evidence", "hop-dong.pdf"]) == 0
    assert rights_cli.main(["revoke", str(pid)]) == 0
    capsys.readouterr()
    assert rights_cli.main(["status", str(pid)]) == 0
    out = capsys.readouterr().out
    assert "đã thu hồi" in out and "x.test" in out and "hop-dong.pdf" in out


@pytest.mark.parametrize(
    "extra",
    [
        ["--expires-days", "0"],
        ["--expires-days", "-3"],
        ["--provider", "https://api.deepseek.com"],
    ],
)
def test_the_command_refuses_what_could_never_match_or_never_expire(
    engine, test_database_url, monkeypatch, extra
):
    pid = make_project(engine)
    monkeypatch.setattr(rights_cli, "get_settings", lambda: llm_settings(test_database_url))
    grant = ["grant", str(pid), "--provider", "api.deepseek.com", "--basis", "OWN_WORK"]
    grant += ["--attest", "Tôi là tác giả của truyện này", *extra]
    assert rights_cli.main(grant) == 1
    assert grants(engine) == 0


def test_the_command_stores_the_host_name_the_gate_compares(engine, test_database_url, monkeypatch):
    pid = make_project(engine)
    monkeypatch.setattr(rights_cli, "get_settings", lambda: llm_settings(test_database_url))
    grant = ["grant", str(pid), "--provider", "API.DeepSeek.com", "--basis", "OWN_WORK"]
    assert rights_cli.main([*grant, "--attest", "Tôi là tác giả của truyện này"]) == 0
    assert allowed(engine, pid)
