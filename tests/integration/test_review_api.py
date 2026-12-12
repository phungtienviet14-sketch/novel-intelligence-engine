"""API hardening added by the code review."""

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from nie_core.db.session import make_session_factory
from nie_core.llm.budget import effective_budget
from nie_core.llm.mock import MockLlm
from nie_core.writing.runner import claim_run, execute_run
from tests.integration.test_writing_engine import counting_check, llm_settings

BASE = "/api/v1/writing"
READER = Path(__file__).resolve().parents[2] / "apps/api/src/nie_api/static/reader.html"


def create(client, **body):
    body.setdefault("title", "Truyện thử")
    return client.post(f"{BASE}/projects", json=body)


def test_unknown_host_header_is_refused(client):
    assert client.get("/api/v1/health", headers={"host": "evil.example"}).status_code == 400
    for host in ("localhost:8000", "127.0.0.1:8000"):
        assert client.get("/api/v1/health", headers={"host": host}).status_code == 200


def test_security_headers(client):
    api = client.get("/api/v1/health")
    assert api.headers["x-content-type-options"] == "nosniff"
    assert api.headers["x-frame-options"] == "DENY"
    assert api.headers["referrer-policy"] == "no-referrer"
    page = client.get("/reader")
    policy = page.headers["content-security-policy"]
    for part in ("default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'"):
        assert part in policy
    assert page.headers["cache-control"] == "no-store"


def test_reader_never_builds_html_from_data():
    source = READER.read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in source


def test_reader_offers_a_diff_against_earlier_texts_of_a_chapter():
    source = READER.read_text(encoding="utf-8")
    assert "/revisions" in source and "paragraphDiff" in source and "Bản cũ của chương" in source


def test_errors_carry_the_sanitised_request_id(client):
    url = f"{BASE}/projects/{uuid.uuid4()}"
    ok = client.get(url, headers={"X-Request-ID": "abc-123"})
    assert ok.status_code == 404 and ok.json()["error"]["request_id"] == "abc-123"

    evil = client.get(url, headers={"X-Request-ID": "<script>alert(1)</script>"})
    assert "<script>" not in evil.text
    assert re.fullmatch(r"[0-9a-f]{32}", evil.json()["error"]["request_id"])

    invalid = client.post(f"{BASE}/projects", json={}, headers={"X-Request-ID": "v-1"})
    assert invalid.json()["error"]["request_id"] == "v-1"


@pytest.mark.parametrize("number", [0, -1, 100_001, 99_999_999_999])
def test_chapter_number_is_bounded(client, number):
    pid = create(client).json()["id"]
    assert client.get(f"{BASE}/projects/{pid}/chapters/{number}").status_code == 422


@pytest.mark.parametrize("limit", [0, 501])
def test_decision_limit_is_bounded(client, limit):
    pid = create(client).json()["id"]
    response = client.get(f"{BASE}/projects/{pid}/decisions", params={"limit": limit})
    assert response.status_code == 422


def test_title_is_trimmed_and_must_not_be_blank(client):
    assert create(client, title="   ").status_code == 422
    assert create(client, title="  Cổ Chân  ").json()["title"] == "Cổ Chân"


def test_empty_project_endpoints(client):
    pid = create(client).json()["id"]
    root = f"{BASE}/projects/{pid}"
    assert client.get(f"{root}/chapters").json() == []
    assert client.get(f"{root}/decisions").json() == []
    usage = client.get(f"{root}/usage").json()
    assert usage["rows"] == [] and usage["total_usd"] == 0
    assert client.get(f"{root}/bible").json() == {"bible_md": None, "premise": None}


def test_flagged_chapter_is_reported(client, engine, test_database_url):
    pid = create(client).json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1})
    sf = make_session_factory(engine)
    execute_run(
        claim_run(sf, "w", 120),
        session_factory=sf,
        settings=llm_settings(test_database_url),
        client=MockLlm(counting_check(bad_checks=99)),
        sleep=lambda _s: None,
    )
    overview = client.get(f"{BASE}/projects/{pid}").json()
    assert overview["flagged_chapters"] == 0 and overview["chapters_written"] == 0
    assert overview["run"]["status"] == "waiting_for_input"
    assert "contradiction" in {i["code"] for i in overview["run"]["held_chapter"]["issues"]}
    assert client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1}).status_code == 409
    # The owner accepts it: only now does it enter the canon, flagged.
    assert (
        client.post(f"{BASE}/projects/{pid}/runs/held", json={"action": "accept"}).status_code
        == 200
    )
    item = client.get(f"{BASE}/projects/{pid}/chapters").json()[0]
    assert item["accepted_with_flags"] and item["issue_count"] >= 1
    # ... and can still be thrown out again, which removes its canon.
    assert client.post(f"{BASE}/projects/{pid}/runs/cancel").status_code == 200
    assert client.delete(f"{BASE}/projects/{pid}/chapters/1").status_code == 204
    assert client.get(f"{BASE}/projects/{pid}/chapters").json() == []


def test_cancel_of_an_abandoned_run_frees_the_project(client, engine):
    pid = create(client).json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 2})
    claim_run(make_session_factory(engine), "dead-worker", 120)

    live = client.post(f"{BASE}/projects/{pid}/runs/cancel").json()
    assert live["status"] == "running" and live["cancel_requested"] is True

    with engine.begin() as conn:
        conn.execute(text("UPDATE writing_runs SET heartbeat_at = now() - interval '10 minutes'"))
    gone = client.post(f"{BASE}/projects/{pid}/runs/cancel").json()
    assert gone["status"] == "cancelled"
    assert client.get(f"{BASE}/projects/{pid}").json()["status"] == "idle"
    assert client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1}).status_code == 201


@pytest.mark.parametrize(
    "own,ceiling,expected", [(None, 8.0, 8.0), (1.5, 8.0, 1.5), (4.0, 2.0, 2.0)]
)
def test_effective_budget(own, ceiling, expected):
    assert effective_budget(own, ceiling) == expected


def test_only_an_explicit_budget_is_stored(client, engine):
    create(client)
    create(client, title="Có hạn mức", budget_usd=1.5)
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT budget_usd FROM writing_projects ORDER BY created_at"))
        assert [None if r[0] is None else float(r[0]) for r in rows] == [None, 1.5]
    assert [p["budget_usd"] for p in client.get(f"{BASE}/projects").json()] == [1.5, 5.0]
