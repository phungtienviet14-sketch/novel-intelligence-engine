import uuid

import pytest
from sqlalchemy import select

from nie_core.db.models import Approval, CanonBranch, CanonCommit, WritingRun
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


def test_earlier_texts_of_a_removed_chapter_do_not_follow_its_number(client, engine):
    pid = make_project(engine)

    def commit(body):
        with make_session_factory(engine)() as s:
            store.commit_chapter(
                s,
                project_id=pid,
                number=1,
                title="Một",
                body=body,
                summary="x",
                facts=[],
                threads_opened=[],
                threads_closed=[],
                flags={},
            )

    url = f"/api/v1/writing/projects/{pid}/chapters/1"

    def earlier_texts():
        return [(r["revision"], r["body"]) for r in client.get(f"{url}/revisions").json()]

    commit("Bản đầu của chương bỏ.")
    assert client.put(url, json={"body": "Sửa chương sẽ bỏ."}).status_code == 200
    assert client.delete(url).status_code == 204
    assert earlier_texts() == []

    commit("Chương viết lại.")
    assert earlier_texts() == []
    assert client.put(url, json={"body": "Chương viết lại, đã sửa."}).status_code == 200
    assert earlier_texts() == [(1, "Chương viết lại.")]
    assert client.put(url, json={"body": "Sửa thêm lần nữa."}).status_code == 200
    assert earlier_texts() == [(2, "Chương viết lại, đã sửa."), (1, "Chương viết lại.")]


def test_every_canon_change_is_a_commit_that_says_who_approved_it(client, engine):
    pid = make_project(engine)
    with make_session_factory(engine)() as s:
        store.commit_chapter(
            s,
            project_id=pid,
            number=1,
            title="Một",
            body="Chữ cũ.",
            summary="x",
            facts=["Lan còn sống"],
            threads_opened=[],
            threads_closed=[],
            flags={},
        )
    url = f"/api/v1/writing/projects/{pid}"
    assert client.put(f"{url}/chapters/1", json={"body": "Chữ mới."}).status_code == 200
    assert client.delete(f"{url}/chapters/1").status_code == 204
    commits = client.get(f"{url}/canon/commits").json()
    assert [(c["seq"], c["kind"], c["approval_mode"], c["approved_by"]) for c in commits] == [
        (3, "RETCON", "HUMAN", "owner"),
        (2, "CORRECTION", "HUMAN", "owner"),
        (1, "CHAPTER", "AUTO_GATED", None),
    ]
    with make_session_factory(engine)() as s:
        rows = s.scalars(select(CanonCommit).order_by(CanonCommit.seq)).all()
        assert [r.parent_commit_id for r in rows] == [None, rows[0].id, rows[1].id]
        assert s.scalar(select(CanonBranch.head_seq)) == 3


def test_accepting_a_held_chapter_is_recorded_as_the_owners_decision(client, engine):
    pid = make_project(engine)
    held = {"number": 1, "title": "Một", "body": "Quá ngắn.", "summary": "x", "flags": {}}
    with make_session_factory(engine)() as s:
        s.add(
            WritingRun(
                project_id=uuid.UUID(str(pid)),
                target_chapters=1,
                status="waiting_for_input",
                held_chapter_json=held,
            )
        )
        s.commit()
    url = f"/api/v1/writing/projects/{pid}"
    accepted = client.post(f"{url}/runs/held", json={"action": "accept"})
    assert accepted.status_code == 200, accepted.text
    [commit] = client.get(f"{url}/canon/commits").json()
    assert (commit["kind"], commit["approval_mode"], commit["approved_by"]) == (
        "CHAPTER",
        "HUMAN",
        "owner",
    )


def _held(client, engine, *, code: str = "contradiction"):
    pid = make_project(engine)
    held = {
        "number": 1,
        "title": "Một",
        "body": "Lan đã chết.",
        "summary": "x",
        "facts": ["Lan đã chết"],
        "threads_opened": [],
        "threads_closed": [],
        "flags": {
            "accepted_with_flags": True,
            "issues": [{"code": code, "detail": "d", "blocking": True}],
        },
    }
    with make_session_factory(engine)() as s:
        s.add(
            WritingRun(
                project_id=uuid.UUID(str(pid)),
                target_chapters=1,
                status="waiting_for_input",
                held_chapter_json=held,
            )
        )
        s.commit()
    return pid, f"/api/v1/writing/projects/{pid}"


def _canon_facts(engine, pid):
    with make_session_factory(engine)() as s:
        return store.canon_snapshot(s, uuid.UUID(str(pid)), 2).facts


@pytest.mark.parametrize("code", ["judge_failed", "review.unavailable"])
def test_a_chapter_the_judge_never_reviewed_cannot_be_accepted(client, engine, code):
    pid, url = _held(client, engine, code=code)
    assert client.get(url).json()["run"]["held_chapter"]["can_accept"] is False
    assert client.post(f"{url}/runs/held", json={"action": "accept"}).status_code == 409
    assert client.get(f"{url}/chapters").json() == []
    assert client.get(url).json()["run"]["status"] == "waiting_for_input"
    again = client.post(f"{url}/runs/held", json={"action": "recheck"})
    assert again.status_code == 200 and again.json()["status"] == "queued"


def test_an_accepted_draft_becomes_canon_with_its_findings_dismissed(client, engine):
    pid, url = _held(client, engine)
    assert client.post(f"{url}/runs/held", json={"action": "accept"}).status_code == 200
    [draft] = client.get(f"{url}/drafts").json()
    assert draft["status"] == "ACCEPTED"
    assert [f["status"] for f in draft["findings"]] == ["DISMISSED_BY_USER"]
    assert _canon_facts(engine, pid) == ["Lan đã chết"]
    with make_session_factory(engine)() as s:
        [commit] = s.scalars(select(CanonCommit)).all()
        [approval] = s.scalars(select(Approval)).all()
        assert commit.draft_id == approval.draft_id and commit.approval_mode == "HUMAN"
        assert approval.decision == "APPROVE" and approval.actor == "owner"


def test_a_legacy_flagged_chapter_counts_once_the_owner_acknowledges_it(client, engine):
    pid = make_project(engine)
    with make_session_factory(engine)() as s:
        store.commit_chapter(
            s,
            project_id=pid,
            number=1,
            title="Một",
            body="Lan đã chết.",
            summary="x",
            facts=["Lan đã chết"],
            threads_opened=[],
            threads_closed=[],
            flags={"accepted_with_flags": True},
        )
    url = f"/api/v1/writing/projects/{pid}"
    assert client.get(f"{url}/chapters/1").json()["canon_excluded"] is True
    assert _canon_facts(engine, pid) == []
    done = client.post(f"{url}/chapters/1/acknowledge")
    assert done.status_code == 200 and done.json()["canon_excluded"] is False
    assert _canon_facts(engine, pid) == ["Lan đã chết"]
    assert client.post(f"{url}/chapters/1/acknowledge").status_code == 409
    assert client.get(f"{url}/canon/commits").json()[0]["kind"] == "DECISION"


def test_the_same_origin_reader_can_still_write(client):
    own = {"Origin": "http://testserver"}
    assert create(client, title="Từ trang đọc").status_code == 201
    assert client.post(f"{BASE}/projects", json={"title": "Tôi"}, headers=own).status_code == 201
    assert client.post("/api/v1/projects", json={"title": "Dự án"}, headers=own).status_code == 201


def test_a_foreign_origin_creates_nothing(client, engine):
    foreign = {"Origin": "http://localhost:5173"}
    before = len(client.get(f"{BASE}/projects").json())
    assert (
        client.post(f"{BASE}/projects", json={"title": "Ngoài"}, headers=foreign).status_code == 403
    )
    assert len(client.get(f"{BASE}/projects").json()) == before
