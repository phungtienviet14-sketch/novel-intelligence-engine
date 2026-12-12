import uuid

from nie_core.db.models import CanonFact
from nie_core.db.session import make_session_factory
from nie_core.writing import store
from tests.integration.test_writing_engine import make_project

BASE = "/api/v1/writing/projects"


def knowledge(name, value, quote):
    return {
        "entities": [{"name": name, "type": "CHARACTER", "aliases": []}],
        "assertions": [{"subject": name, "predicate": "ở", "value": value, "quote": quote}],
    }


def commit(engine, pid, number, delta, **extra):
    with make_session_factory(engine)() as s:
        assert store.commit_chapter(
            s,
            project_id=pid,
            number=number,
            title=f"Chương {number}",
            body="x",
            summary="x",
            facts=[],
            threads_opened=[],
            threads_closed=[],
            flags=extra.get("flags", {}),
            knowledge=delta,
        )


def test_facts_come_with_their_quote_and_go_with_their_chapter(client, engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "Lan ở làng Vân"))
    commit(engine, pid, 2, knowledge("lan", "kinh thành", "Lan tới kinh thành"))
    url = f"{BASE}/{pid}"
    [lan] = client.get(f"{url}/entities").json()
    assert lan["name"] == "Lan"
    assert [(f["value"], f["quote"]) for f in lan["facts"]] == [
        ("làng Vân", "Lan ở làng Vân"),
        ("kinh thành", "Lan tới kinh thành"),
    ]
    assert client.delete(f"{url}/chapters/2").status_code == 204
    [lan] = client.get(f"{url}/entities").json()
    assert [f["value"] for f in lan["facts"]] == ["làng Vân"]


def test_two_names_for_one_person_can_be_merged(client, engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "a"))
    commit(engine, pid, 2, knowledge("Cô Út", "kinh thành", "b"))
    url = f"{BASE}/{pid}/entities"
    first, second = client.get(url).json()
    merged = client.post(f"{url}/{second['id']}/merge", json={"into_id": first["id"]})
    assert merged.status_code == 200
    [only] = merged.json()
    assert only["name"] == "Lan" and only["aliases"] == ["Cô Út"] and len(only["facts"]) == 2
    again = client.post(f"{url}/{first['id']}/merge", json={"into_id": second["id"]})
    assert again.status_code == 409  # would make a loop
    unknown = client.post(f"{url}/{first['id']}/merge", json={"into_id": str(uuid.uuid4())})
    assert unknown.status_code == 409


def test_the_prompt_gets_the_latest_state_of_whoever_the_plan_names(engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "a"))
    commit(engine, pid, 2, knowledge("Lan", "kinh thành", "b"))
    commit(engine, pid, 3, knowledge("Hùng", "núi", "c"), flags={"accepted_with_flags": True})
    with make_session_factory(engine)() as s:
        notes = store.character_notes(s, pid, 4, "Lan gặp lại Hùng")
        assert notes == ["Hồ sơ Lan: ở: kinh thành (ch.2)"]
        assert store.character_notes(s, pid, 2, "Lan") == ["Hồ sơ Lan: ở: làng Vân (ch.1)"]
        assert store.character_notes(s, pid, 4, "không ai cả") == []


def test_old_facts_about_whoever_the_plan_names_are_pinned_past_the_recent_window(engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "a"))
    with make_session_factory(engine)() as s:
        s.add_all(
            [
                CanonFact(project_id=pid, source_chapter=1, fact="Lan có vết sẹo ở vai"),
                CanonFact(project_id=pid, source_chapter=1, fact="Hùng nợ tiền một lão chủ"),
                *[
                    CanonFact(project_id=pid, source_chapter=n, fact=f"Chuyện vặt số {n}")
                    for n in range(2, 12)
                ],
            ]
        )
        s.commit()
        # a window of 5 leaves the first two facts outside it
        pinned = store.pinned_facts(s, pid, 20, "Lan gặp lại Hùng", window=5)
        assert pinned == ["(cũ, ch.1) Lan có vết sẹo ở vai"]  # Hùng has no profile: not matched
        assert store.pinned_facts(s, pid, 20, "không ai cả", window=5) == []
        assert store.pinned_facts(s, pid, 20, "Lan", window=5, limit=0) == []
        # facts inside the window are not repeated
        assert store.pinned_facts(s, pid, 20, "Lan", window=500) == []
