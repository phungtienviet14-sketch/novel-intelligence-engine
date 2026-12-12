import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from nie_core.db.models import Draft, EvaluationPair, Finding, ModelInvocation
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


def _pair(client, url, label, a, b, text_a, text_b):
    body = {"case_label": label, "arm_a": a, "arm_b": b, "text_a": text_a, "text_b": text_b}
    assert client.post(f"{url}/study/pairs", json=body).status_code == 201


def _rate_all(client, url, prefers):
    """Rate every waiting pair; `prefers(text)` says whether the shown text is the one to pick."""
    while (shown := client.get(f"{url}/study/next").json()) is not None:
        choice = "FIRST" if prefers(shown["first"]) else "SECOND"
        rating = f"{url}/study/pairs/{shown['id']}/rating"
        assert client.post(rating, json={"choice": choice}).status_code == 204


def test_the_report_shows_no_arm_results_until_every_pair_is_rated(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    for n in range(2):
        assert pair(client, url, label=f"c{n}").status_code == 201
    shown = client.get(f"{url}/study/next").json()
    assert client.post(f"{url}/study/pairs/{shown['id']}/rating", json={"choice": "FIRST"})
    report = client.get(f"{url}/study/report").json()
    assert report["rated"] == 1 and report["waiting"] == 1
    assert report["rows"] == []
    assert "cũ" not in report["note"] and "mới" not in report["note"]
    _rate_all(client, url, lambda text: text == "Văn bản mới")
    report = client.get(f"{url}/study/report").json()
    assert report["waiting"] == 0 and len(report["rows"]) == 1


def test_one_case_judged_many_times_is_one_cluster(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    for label in ("x", "y"):
        for _ in range(10):
            _pair(client, url, label, "cũ", "mới", f"cũ {label}", f"mới {label}")
    # case x always prefers the new text, case y always the old one
    _rate_all(client, url, lambda text: text in ("mới x", "cũ y"))
    [row] = client.get(f"{url}/study/report").json()["rows"]
    assert (row["wins"], row["losses"]) == (10, 10)
    # two cases that disagree completely: resampling cases reaches both extremes
    assert (row["low"], row["high"]) == (0.0, 1.0)


def test_many_ratings_of_a_few_cases_still_count_as_a_small_sample(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    for _ in range(31):
        _pair(client, url, "only-case", "cũ", "mới", "cũ", "mới")
    _rate_all(client, url, lambda text: text == "mới")
    report = client.get(f"{url}/study/report").json()
    assert report["rows"][0]["wins"] == 31
    assert "chưa kết luận" in report["note"]


def test_the_same_comparison_in_either_orientation_is_one_row(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    for n in range(3):
        _pair(client, url, f"a{n}", "cũ", "mới", "bản cũ", "bản mới")
        _pair(client, url, f"b{n}", "mới", "cũ", "bản mới", "bản cũ")
    _rate_all(client, url, lambda text: text == "bản mới")
    [row] = client.get(f"{url}/study/report").json()["rows"]
    assert (row["arm"], row["against"]) == ("mới", "cũ")
    assert (row["wins"], row["losses"], row["ties"]) == (6, 0, 0)


def _ledger(sf, pid, rows):
    with sf() as s:
        for call, attempt, status in rows:
            s.add(
                ModelInvocation(
                    project_id=pid,
                    call_id=call,
                    attempt_no=attempt,
                    role="writer",
                    provider="mock",
                    model_requested="mock-writer",
                    reserved_usd=Decimal("0.01"),
                    cost_usd=None if status == "RESERVED" else Decimal("0.01"),
                    status=status,
                )
            )
        s.commit()


def test_retry_rate_counts_calls_not_attempts(client, engine):
    pid = create(client).json()["id"]
    url = f"{BASE}/projects/{pid}"
    retried, plain, failed, in_flight = (uuid.uuid4() for _ in range(4))
    _ledger(
        make_session_factory(engine),
        uuid.UUID(pid),
        [
            (retried, 1, "ERROR"),
            (retried, 2, "ERROR"),
            (retried, 3, "OK"),
            (plain, 1, "OK"),
            (failed, 1, "ERROR"),  # fatal, never retried
            (in_flight, 1, "RESERVED"),
        ],
    )
    quality = client.get(f"{url}/quality").json()
    assert quality["calls"] == 3
    assert quality["retry_rate"] == 1 / 3


def test_first_pass_blocker_rate_looks_only_at_the_first_draft_of_each_chapter(client, engine):
    pid = uuid.UUID(create(client).json()["id"])
    url = f"{BASE}/projects/{pid}"
    sf = make_session_factory(engine)
    start = datetime(2026, 1, 1, tzinfo=UTC)

    def draft(chapter, status, minutes, blocker):
        d = Draft(
            project_id=pid,
            chapter_number=chapter,
            status=status,
            payload_json={},
            draft_sha256="0" * 64,
            delta_sha256="0" * 64,
            created_at=start + timedelta(minutes=minutes),
        )
        s.add(d)
        s.flush()
        if blocker:
            s.add(Finding(draft_id=d.id, code="x", severity="BLOCKER"))

    with sf() as s:
        draft(3, "REJECTED", 0, True)  # held with a blocker, then rewritten
        draft(3, "SUPERSEDED", 1, False)
        draft(3, "ACCEPTED", 2, False)
        draft(4, "ACCEPTED", 3, False)
        s.commit()
    quality = client.get(f"{url}/quality").json()
    assert quality["first_pass_blocker_rate"] == 0.5
    assert (quality["drafts"], quality["drafts_with_blocker"]) == (2, 1)
