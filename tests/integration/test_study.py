import uuid

from sqlalchemy import select

from nie_core.db.models import EvaluationPair
from nie_core.db.session import make_session_factory
from tests.integration.test_directions import run_once
from tests.integration.test_writing_api import BASE, create


def pair(client, url, label="c1", a="cũ", b="mới"):
    return client.post(
        f"{url}/study/pairs",
        json={
            "case_label": label,
            "arm_a": a,
            "arm_b": b,
            "text_a": "Văn bản cũ",
            "text_b": "Văn bản mới",
        },
    )


def test_the_reader_sees_two_texts_and_no_labels(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    assert client.get(f"{url}/study/next").json() is None
    assert pair(client, url).status_code == 201
    shown = client.get(f"{url}/study/next").json()
    assert set(shown) == {"id", "first", "second"}
    assert {shown["first"], shown["second"]} == {"Văn bản cũ", "Văn bản mới"}
    assert pair(client, url, a="x", b="x").status_code == 409


def test_a_choice_is_scored_for_the_arm_picked_wherever_it_was_shown(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    for n in range(6):
        assert pair(client, url, label=f"c{n}").status_code == 201
    for _ in range(6):
        shown = client.get(f"{url}/study/next").json()
        choice = "FIRST" if shown["first"] == "Văn bản mới" else "SECOND"  # always the new text
        rating = f"{url}/study/pairs/{shown['id']}/rating"
        assert client.post(rating, json={"choice": choice}).status_code == 204
        assert client.post(rating, json={"choice": "TIE"}).status_code == 409
    report = client.get(f"{url}/study/report").json()
    [row] = report["rows"]
    assert (row["arm"], row["wins"], row["losses"], row["ties"]) == ("mới", 6, 0, 0)
    assert row["win_rate"] == 1.0
    assert report["rated"] == 6 and report["waiting"] == 0 and "chưa kết luận" in report["note"]
    with make_session_factory(engine)() as s:
        assert {p.first_shown for p in s.scalars(select(EvaluationPair))} <= {"A", "B"}
    unknown = client.post(f"{url}/study/pairs/{uuid.uuid4()}/rating", json={"choice": "TIE"})
    assert unknown.status_code == 404


def test_quality_numbers_come_from_what_was_recorded(client, engine, test_database_url):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    assert client.get(f"{url}/quality").json()["first_pass_blocker_rate"] is None
    client.post(f"{url}/runs", json={"chapters": 1})
    run_once(engine, test_database_url)
    quality = client.get(f"{url}/quality").json()
    assert quality["chapters_written"] == 1 and quality["drafts"] == 1
    assert quality["calls"] > 0 and quality["cost_per_chapter_usd"] is not None
    assert quality["first_pass_blocker_rate"] == 0.0
