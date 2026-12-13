import uuid

from sqlalchemy import select

from nie_core.db.models import ChapterPlan, PlanningArtifact, WritingProject
from nie_core.db.session import make_session_factory
from nie_core.llm.mock import MockLlm
from nie_core.writing import store
from nie_core.writing.runner import claim_run, execute_run
from tests.integration.test_writing_api import BASE, create
from tests.integration.test_writing_engine import llm_settings


def run_once(engine, url):
    sf = make_session_factory(engine)
    mock = MockLlm()
    execute_run(
        claim_run(sf, "w", 120),
        session_factory=sf,
        settings=llm_settings(url),
        client=mock,
        sleep=lambda _s: None,
    )
    return mock


def test_the_story_waits_for_the_owner_to_pick_a_direction(client, engine, test_database_url):
    pid = create(client, brief={"idea": "x", "choose_direction": True}).json()["id"]
    url = f"{BASE}/projects/{pid}"
    assert client.post(f"{url}/runs", json={"chapters": 1}).status_code in (200, 201, 202)
    first = run_once(engine, test_database_url)
    run = client.get(url).json()["run"]
    assert run["status"] == "waiting_for_input" and run["held_chapter"] is None
    assert [o["title"] for o in run["directions"]] == ["Hướng 1", "Hướng 2", "Hướng 3"]
    assert first.tasks("scene") == 0 and first.tasks("plan") == 0
    assert client.post(f"{url}/runs/held", json={"action": "accept"}).status_code == 404
    assert client.post(f"{url}/runs", json={"chapters": 1}).status_code == 409

    picked = client.post(f"{url}/runs/direction", json={"pick": 1, "note": "thêm hài"})
    assert picked.status_code == 200 and picked.json()["status"] == "queued"
    second = run_once(engine, test_database_url)
    assert client.get(url).json()["run"]["status"] == "succeeded"
    assert second.tasks("directions") == 0
    with make_session_factory(engine)() as s:
        project = s.scalar(select(WritingProject))
        assert "Hướng 2" in project.bible_md and "thêm hài" in project.bible_md
        assert "choose_direction" not in project.brief_json
        kinds = sorted(a.kind for a in s.scalars(select(PlanningArtifact)))
        assert kinds == ["CHOSEN_DIRECTION", "DIRECTIONS", "OUTLINE"]
        assert s.scalars(select(ChapterPlan)).first() is not None
    assert client.post(f"{url}/runs/direction", json={"pick": 0}).status_code == 404


def test_a_wrong_fact_can_be_removed_from_a_profile(client, engine, test_database_url):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    client.post(f"{url}/runs", json={"chapters": 1})
    run_once(engine, test_database_url)
    [profile] = client.get(f"{url}/entities").json()
    fact = profile["facts"][0]["id"]
    assert client.post(f"{url}/assertions/{fact}/retract").json() == []
    assert client.post(f"{url}/assertions/{fact}/retract").status_code == 404


def test_a_wish_for_the_rewrite_goes_into_that_chapters_plan(client, engine, test_database_url):
    pid = create(client).json()["id"]
    run_once_chapter = client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1})
    assert run_once_chapter.status_code == 201
    run_once(engine, test_database_url)
    with make_session_factory(engine)() as s:
        store.add_plan_note(s, uuid.UUID(pid), 1, "ít đối thoại hơn")
        s.commit()
        plan = s.scalar(select(ChapterPlan).where(ChapterPlan.number == 1))
        assert plan.purpose.endswith("Yêu cầu của chủ truyện: ít đối thoại hơn")
