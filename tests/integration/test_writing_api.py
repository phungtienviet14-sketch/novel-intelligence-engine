import uuid

from nie_core.db.session import make_session_factory
from nie_core.llm.mock import MockLlm
from nie_core.writing import store
from nie_core.writing.runner import claim_run, execute_run
from tests.integration.test_writing_engine import llm_settings, make_project

BASE = "/api/v1/writing"


def create(client, **body):
    body.setdefault("title", "Cổ Chân Nhân")
    return client.post(f"{BASE}/projects", json=body)


def run_queued(engine, test_database_url):
    sf = make_session_factory(engine)
    run_id = claim_run(sf, "test-worker", 120)
    execute_run(
        run_id,
        session_factory=sf,
        settings=llm_settings(test_database_url),
        client=MockLlm(),
        sleep=lambda _s: None,
    )


def test_create_project_clamps_budget_to_server_cap(client):
    data = create(client, budget_usd=500, brief={"idea": "tu sĩ nhỏ bé"}).json()
    assert data["slug"] == "co-chan-nhan"
    assert data["status"] == "created"
    assert data["budget_usd"] == 5.0
    assert data["spent_usd"] == 0 and data["chapters_written"] == 0 and not data["bible_ready"]
    lower = create(client, title="Rẻ", budget_usd=1.5).json()
    assert lower["budget_usd"] == 1.5


def test_validation_does_not_echo_input(client):
    response = client.post(f"{BASE}/projects", json={"title": "", "secret": "xyz-12345"})
    assert response.status_code == 422
    assert "xyz-12345" not in response.text


def test_unknown_project_is_404(client):
    assert client.get(f"{BASE}/projects/{uuid.uuid4()}").status_code == 404
    assert (
        client.post(f"{BASE}/projects/{uuid.uuid4()}/runs", json={"chapters": 1}).status_code == 404
    )


def test_only_one_active_run_and_cancel_queued(client):
    pid = create(client).json()["id"]
    first = client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 3})
    assert first.status_code == 201 and first.json()["status"] == "queued"
    second = client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 5})
    assert second.status_code == 409
    cancelled = client.post(f"{BASE}/projects/{pid}/runs/cancel").json()
    assert cancelled["status"] == "cancelled"
    assert client.post(f"{BASE}/projects/{pid}/runs/cancel").status_code == 404
    assert client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1}).status_code == 201


def test_run_bounds_are_validated(client):
    pid = create(client).json()["id"]
    assert client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 0}).status_code == 422
    assert client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 9999}).status_code == 409
    assert client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 100_001}).status_code == 422


def test_full_flow_write_then_read_and_monitor(client, engine, test_database_url):
    pid = create(client).json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 2})
    run_queued(engine, test_database_url)

    project = client.get(f"{BASE}/projects/{pid}").json()
    assert project["status"] == "idle"
    assert project["chapters_written"] == 2 and project["words_total"] > 3000
    assert project["bible_ready"] and project["spent_usd"] > 0
    assert project["run"]["status"] == "succeeded"

    chapters = client.get(f"{BASE}/projects/{pid}/chapters").json()
    assert [c["number"] for c in chapters] == [1, 2]

    chapter = client.get(f"{BASE}/projects/{pid}/chapters/1").json()
    assert chapter["title"] == "Chương giả lập 1" and len(chapter["body"]) > 5000
    assert client.get(f"{BASE}/projects/{pid}/chapters/9").status_code == 404

    decisions = client.get(f"{BASE}/projects/{pid}/decisions", params={"limit": 5}).json()
    assert 0 < len(decisions) <= 5

    usage = client.get(f"{BASE}/projects/{pid}/usage").json()
    assert {r["role"] for r in usage["rows"]} == {"writer", "judge", "editor"}
    assert usage["total_usd"] == project["spent_usd"]
    assert usage["total_usd"] < usage["budget_usd"]

    bible = client.get(f"{BASE}/projects/{pid}/bible").json()
    assert bible["bible_md"] and bible["premise"]

    listing = client.get(f"{BASE}/projects").json()
    assert [p["id"] for p in listing] == [pid]


def test_reader_page_is_served(client):
    page = client.get("/reader")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "Novel Intelligence Engine" in page.text
    assert client.get("/", follow_redirects=False).status_code in (302, 307)


def test_a_correction_keeps_the_earlier_text(client, engine):
    pid = make_project(engine)
    with make_session_factory(engine)() as s:
        store.commit_chapter(
            s,
            project_id=pid,
            number=1,
            title="Một",
            body="Chữ cũ ở đây.",
            summary="x",
            facts=["Lan còn sống"],
            threads_opened=[],
            threads_closed=[],
            flags={},
        )
    url = f"/api/v1/writing/projects/{pid}/chapters/1"
    assert client.put(url, json={"body": "Chữ cũ ở đây."}).status_code == 409
    changed = client.put(url, json={"body": "Chữ mới ở đây nhé.", "reason": "sửa câu"})
    assert changed.status_code == 200 and changed.json()["word_count"] == 5
    assert client.get(url).json()["body"] == "Chữ mới ở đây nhé."
    revisions = client.get(f"{url}/revisions").json()
    assert [(r["revision"], r["body"], r["reason"]) for r in revisions] == [
        (1, "Chữ cũ ở đây.", "sửa câu")
    ]
    foreign = {"Origin": "https://evil.example"}
    assert client.put(url, json={"body": "x"}, headers=foreign).status_code == 403
    assert client.put(url.replace("/1", "/9"), json={"body": "x"}).status_code == 404
