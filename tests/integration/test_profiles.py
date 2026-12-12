import threading
import time
import uuid

import pytest
from sqlalchemy import select

from nie_core.db.models import CanonFact, EntityMerge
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


def test_a_one_syllable_name_matches_whole_words_only(engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("An", "bến cá", "a"))
    with make_session_factory(engine)() as s:
        s.add_all(
            [
                CanonFact(project_id=pid, source_chapter=1, fact="An sợ nước"),
                CanonFact(project_id=pid, source_chapter=1, fact="Chợ ban đêm lan tỏa mùi cá"),
                *[
                    CanonFact(project_id=pid, source_chapter=n, fact=f"Chuyện vặt số {n}")
                    for n in range(2, 8)
                ],
            ]
        )
        s.commit()
        # "bàn", "lan tỏa", "ban" contain the letters of "an" but are other words
        assert store.pinned_facts(s, pid, 20, "ban đêm lan tỏa", window=3) == []
        assert store.pinned_facts(s, pid, 20, "An ra bến", window=3) == ["(cũ, ch.1) An sợ nước"]
        assert store.character_notes(s, pid, 20, "ban đêm") == []
        assert store.character_notes(s, pid, 20, "An ra bến") == ["Hồ sơ An: ở: bến cá (ch.1)"]


def test_pinned_facts_skip_flagged_chapters_and_stop_at_the_limit(engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "a"))
    commit(engine, pid, 2, knowledge("Hùng", "núi", "b"), flags={"accepted_with_flags": True})
    with make_session_factory(engine)() as s:
        s.add_all(
            [
                CanonFact(project_id=pid, source_chapter=2, fact="Lan bị thương (chương gắn cờ)"),
                *[
                    CanonFact(project_id=pid, source_chapter=1, fact=f"Lan nhớ chuyện {n}")
                    for n in range(10)
                ],
                *[
                    CanonFact(project_id=pid, source_chapter=n, fact=f"Chuyện vặt số {n}")
                    for n in range(3, 8)
                ],
            ]
        )
        s.commit()
        got = store.pinned_facts(s, pid, 20, "Lan", window=5, limit=4)
        assert len(got) == 4 and all("gắn cờ" not in line for line in got)
        assert all(line.startswith("(cũ, ch.1) Lan nhớ chuyện") for line in got)


def test_the_window_and_the_pins_never_overlap_or_leave_a_gap(engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "a"))
    with make_session_factory(engine)() as s:
        # one chapter, many facts: they all share one created_at
        s.add_all(
            [
                CanonFact(project_id=pid, source_chapter=1, fact=f"Lan có điều {n}")
                for n in range(30)
            ]
        )
        s.commit()
        recent = store.canon_snapshot(s, pid, 5, max_facts=10).facts
        pinned = store.pinned_facts(s, pid, 5, "Lan", window=10, limit=100)
    stripped = [line.split(") ", 1)[1] for line in pinned]
    assert len(recent) == 10 and len(stripped) == 20
    assert not set(recent) & set(stripped)


def lines(profile):
    return [(f["predicate"], f["value"]) for f in profile["facts"]]


def test_a_state_that_goes_back_is_recorded_and_is_the_latest(client, engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "Lan ở làng Vân"))
    commit(engine, pid, 2, knowledge("Lan", "kinh thành", "Lan tới kinh thành"))
    commit(engine, pid, 3, knowledge("Lan", "làng Vân", "Lan về lại làng Vân"))
    commit(engine, pid, 4, knowledge("Lan", "làng Vân", "Lan vẫn ở làng Vân"))  # nothing changed
    [lan] = client.get(f"{BASE}/{pid}/entities").json()
    assert [f["value"] for f in lan["facts"]] == ["làng Vân", "kinh thành", "làng Vân"]
    with make_session_factory(engine)() as s:
        assert store.character_notes(s, pid, 5, "Lan") == ["Hồ sơ Lan: ở: làng Vân (ch.3)"]


def test_the_last_thing_a_chapter_says_is_the_latest_state(engine):
    pid = make_project(engine)
    places = [f"nơi số {n}" for n in range(12)]
    delta = {
        "entities": [{"name": "Lan", "type": "CHARACTER", "aliases": []}],
        "assertions": [
            {"subject": "Lan", "predicate": "ở", "value": place, "quote": place} for place in places
        ],
    }
    commit(engine, pid, 1, delta)
    with make_session_factory(engine)() as s:
        [lan] = store.profiles(s, pid)
        assert [f.value for f in lan.facts] == places
        assert store.character_notes(s, pid, 2, "Lan") == [f"Hồ sơ Lan: ở: {places[-1]} (ch.1)"]


def test_a_merged_entity_is_not_given_the_same_fact_twice(client, engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "kinh thành", "a"))
    older = knowledge("Cô Út", "9", "b")
    older["assertions"][0]["predicate"] = "tuổi"
    commit(engine, pid, 2, older)
    url = f"{BASE}/{pid}/entities"
    first, second = client.get(url).json()
    assert (
        client.post(f"{url}/{first['id']}/merge", json={"into_id": second["id"]}).status_code == 200
    )
    restated = {
        "entities": [],
        "assertions": [{"subject": "Lan", "predicate": "ở", "value": "kinh thành", "quote": "c"}],
    }
    commit(engine, pid, 3, restated)
    [only] = client.get(url).json()
    assert [(f["predicate"], f["value"]) for f in only["facts"]] == [
        ("ở", "kinh thành"),
        ("tuổi", "9"),
    ]


def test_names_added_by_a_rejected_chapter_are_forgotten(client, engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "Lan ở làng Vân"))
    nickname = {
        "entities": [{"name": "Lan", "type": "CHARACTER", "aliases": ["Cô Út"]}],
        "assertions": [{"subject": "Cô Út", "predicate": "tuổi", "value": "9", "quote": "Cô Út"}],
    }
    commit(engine, pid, 2, nickname)
    url = f"{BASE}/{pid}"
    [lan] = client.get(f"{url}/entities").json()
    assert lan["aliases"] == ["Cô Út"]
    assert client.delete(f"{url}/chapters/2").status_code == 204
    [lan] = client.get(f"{url}/entities").json()
    assert lan["aliases"] == []
    with make_session_factory(engine)() as s:
        assert store.character_notes(s, pid, 3, "Cô Út bước vào") == []
    # the rewritten chapter brings a different person of that name
    commit(engine, pid, 2, knowledge("Cô Út", "kinh thành", "Cô Út ở kinh thành"))
    people = {p["name"]: p for p in client.get(f"{url}/entities").json()}
    assert set(people) == {"Lan", "Cô Út"}
    assert [f["value"] for f in people["Lan"]["facts"]] == ["làng Vân"]


def test_names_of_a_chapter_that_stays_are_kept_after_another_is_rejected(client, engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "Lan ở làng Vân"))
    commit(engine, pid, 2, knowledge("Hùng", "núi", "Hùng ở núi"))
    commit(engine, pid, 3, knowledge("Mai", "biển", "Mai ở biển"))
    assert client.delete(f"{BASE}/{pid}/chapters/3").status_code == 204
    assert {p["name"] for p in client.get(f"{BASE}/{pid}/entities").json()} == {"Lan", "Hùng"}


def entity_ids(engine, pid):
    with make_session_factory(engine)() as s:
        return [p.id for p in store.profiles(s, pid)]


def test_two_merges_that_would_make_a_loop_cannot_both_go_through(engine):
    pid = make_project(engine)
    commit(engine, pid, 1, knowledge("Lan", "làng Vân", "a"))
    commit(engine, pid, 2, knowledge("Hùng", "núi", "b"))
    a, b = entity_ids(engine, pid)
    sf = make_session_factory(engine)
    outcome: dict[str, object] = {}

    first = sf()
    store.merge_entities(first, pid, a, b)  # not committed yet: holds the lock

    def second_merge() -> None:
        with sf() as s:
            try:
                store.merge_entities(s, pid, b, a)
                s.commit()
                outcome["second"] = "merged"
            except store.MergeRefused:
                s.rollback()
                outcome["second"] = "refused"

    worker = threading.Thread(target=second_merge)
    worker.start()
    time.sleep(1.0)
    first.commit()
    first.close()
    worker.join(timeout=20)
    assert outcome == {"second": "refused"}
    with sf() as s:
        assert len(s.scalars(select(EntityMerge)).all()) == 1


def test_resolving_a_merge_loop_ends():
    x, y, z = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert store._resolve(x, {x: y, y: x}) in {x, y}
    assert store._resolve(x, {x: y, y: z}) == z
    assert store._resolve(z, {}) == z


def test_a_draft_another_request_already_decided_cannot_be_committed(engine):
    pid = make_project(engine)
    sf = make_session_factory(engine)
    payload = {"title": "Chương 1", "body": "thân bài", "summary": "x", "flags": {}}
    with sf() as s:
        draft_id = store.save_draft(s, pid, 1, payload, status="HUMAN_REVIEW")
        s.commit()
    mine = sf()
    stale = mine.get(store.Draft, draft_id)
    assert stale is not None and stale.status == "HUMAN_REVIEW"  # loaded, now out of date
    with sf() as other:
        store.reject_draft(other, other.get(store.Draft, draft_id))
        other.commit()
    with pytest.raises(store.ReviewBlocked, match="không còn mở"):
        store.approve_draft(mine, stale)
    mine.close()
