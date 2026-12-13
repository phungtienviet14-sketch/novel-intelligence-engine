"""The second writing harness against a real database: genre, outline, long memory, threads with
due dates, scene patches, state checks, and the owner's new controls (edit, archive, export)."""

import io
import json
import uuid
import zipfile

import pytest
from sqlalchemy import select

from nie_core.db.models import CanonThread, Chapter, ChapterPlan, WritingProject
from nie_core.llm.mock import default_responder, task_of
from nie_core.writing import store
from nie_core.writing.engine import ChapterHeld
from tests.integration.test_writing_api import BASE, create, run_queued
from tests.integration.test_writing_engine import build, llm_settings


@pytest.fixture
def settings(test_database_url):
    return llm_settings(test_database_url)


# ------------------------------------------------------------------ engine


def test_first_chapter_saves_an_outline_and_due_dates(engine, settings):
    env = build(engine, settings)
    result = env.engine.write_chapter(1)
    assert env.mock.tasks("outline") == 1
    assert set(result.flags["scores"]) >= {"bam_dan_y", "suc_hut"}
    with env.sf() as s:
        outline = store.load_outline(s, env.pid)
        assert outline and outline["volumes"][0]["arcs"][0]["first"] == 1
        thread = s.scalar(select(CanonThread))
        assert thread.due_chapter == 1 + 8 and thread.importance is None
        assert store.due_threads(s, env.pid, 2, 9) and not store.due_threads(s, env.pid, 2, 8)
    env.engine.write_chapter(2)
    assert env.mock.tasks("outline") == 1  # asked once per story


def test_plan_prompt_carries_genre_and_outline_position(engine, settings):
    seen: list[str] = []

    def responder(model, messages):
        if task_of(messages) == "plan":
            seen.append(" ".join(m["content"] for m in messages))
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    with env.sf() as s:
        s.get(WritingProject, env.pid).genre = "do_thi_he_thong"
        s.commit()
    env.engine.write_chapter(1)
    assert seen and "đô thị hệ thống" in seen[0] and "Arc 1.1" in seen[0]


def test_a_contradiction_in_one_scene_rewrites_only_that_scene(engine, settings):
    state = {"n": 0}

    def responder(model, messages):
        if task_of(messages) == "check":
            state["n"] += 1
            if state["n"] == 1:
                reply = json.loads(default_responder(model, messages))
                reply["contradictions"] = [
                    {"mo_ta": "Nhân vật đổi tên giữa cảnh", "muc_do": "nặng", "canh": 2}
                ]
                return json.dumps(reply, ensure_ascii=False)
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    result = env.engine.write_chapter(1)
    assert env.mock.tasks("patch") == 1 and env.mock.tasks("revise") == 0
    assert not result.flags["accepted_with_flags"]


def test_a_dead_character_who_acts_holds_the_chapter(engine, settings):
    state = {"n": 0}

    def responder(model, messages):
        if task_of(messages) == "extract":
            state["n"] += 1
            reply = json.loads(default_responder(model, messages))
            if state["n"] == 1:
                reply["assertions"][0]["value"] = "đã chết"
            return json.dumps(reply, ensure_ascii=False)
        return default_responder(model, messages)

    env = build(engine, settings, responder=responder)
    env.engine.write_chapter(1)
    with pytest.raises(ChapterHeld) as held:
        env.engine.write_chapter(2)
    codes = {i["code"] for i in held.value.payload["flags"]["issues"]}
    assert "state.dead_active" in codes


def _chapters(env, count: int) -> None:
    with env.sf() as s:
        for n in range(1, count + 1):
            s.add(
                Chapter(
                    project_id=env.pid,
                    number=n,
                    title=f"C{n}",
                    body="x",
                    word_count=1,
                    summary=f"Tóm tắt {n}",
                )
            )
        s.commit()


def test_long_memory_summarises_old_arcs_then_folds_them_into_a_volume(engine, settings):
    env = build(engine, settings)
    _chapters(env, 130)
    env.engine.ensure_memory(131)
    with env.sf() as s:
        canon = store.canon_snapshot(s, env.pid, 131)
    assert canon.history, "old chapters must be summarised"
    assert canon.history[0].startswith("Chương 1-50:")  # a volume replaced its five arcs
    first_recent = canon.summaries[0][0]
    covered = int(canon.history[-1].split("-")[1].split(":")[0])
    assert first_recent == covered + 1  # history and recent summaries meet without a gap
    calls = env.mock.tasks("arc_summary")
    env.engine.ensure_memory(131)
    assert env.mock.tasks("arc_summary") == calls  # nothing asked twice


def test_a_corrected_chapter_makes_its_arc_summary_stale(engine, settings):
    env = build(engine, settings)
    _chapters(env, 40)
    env.engine.ensure_memory(41)
    with env.sf() as s:
        assert not store.memory_todo(s, env.pid, 41)
        s.scalar(select(Chapter).where(Chapter.number == 3)).summary = "Đã sửa"
        s.commit()
        assert [(m.first, m.last) for m in store.memory_todo(s, env.pid, 41)] == [(1, 10)]


# --------------------------------------------------------------------- API


def test_genre_is_chosen_at_creation_and_validated(client):
    data = create(client, genre="trong_sinh").json()
    assert data["genre"] == "trong_sinh" and data["archived_at"] is None
    assert create(client, title="Sai", genre="kiem-hiep").status_code == 422
    assert create(client, title="Mặc định").json()["genre"] == "tien_hiep"


def test_owner_edits_the_story_until_the_bible_exists(client, engine, test_database_url):
    pid = create(client, brief={"idea": "a"}).json()["id"]
    changed = client.patch(f"{BASE}/projects/{pid}", json={"genre": "huyen_huyen", "title": "Mới"})
    assert changed.status_code == 200
    assert changed.json()["genre"] == "huyen_huyen" and changed.json()["title"] == "Mới"
    assert client.patch(f"{BASE}/projects/{pid}", json={"oops": 1}).status_code == 422

    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1})
    run_queued(engine, test_database_url)
    late = client.patch(f"{BASE}/projects/{pid}", json={"genre": "tien_hiep"})
    assert late.status_code == 409
    assert client.patch(f"{BASE}/projects/{pid}", json={"brief": {"idea": "b"}}).status_code == 409
    assert client.patch(f"{BASE}/projects/{pid}", json={"budget_usd": 2}).json()["budget_usd"] == 2


def test_archive_hides_the_story_and_refuses_while_running(client):
    pid = create(client).json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1})
    assert client.post(f"{BASE}/projects/{pid}/archive").status_code == 409
    client.post(f"{BASE}/projects/{pid}/runs/cancel")
    archived = client.post(f"{BASE}/projects/{pid}/archive").json()
    assert archived["archived_at"] is not None
    assert pid not in [p["id"] for p in client.get(f"{BASE}/projects").json()]
    assert pid in [p["id"] for p in client.get(f"{BASE}/projects?archived=true").json()]
    client.post(f"{BASE}/projects/{pid}/unarchive")
    assert pid in [p["id"] for p in client.get(f"{BASE}/projects").json()]


def test_replacing_the_bible_drops_plans_for_unwritten_chapters(client, engine, test_database_url):
    pid = create(client).json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 1})
    run_queued(engine, test_database_url)
    with engine.connect() as conn:
        plans = (
            conn.execute(select(ChapterPlan.number).where(ChapterPlan.project_id == uuid.UUID(pid)))
            .scalars()
            .all()
        )
    assert max(plans) > 1  # the batch planned ahead

    new_bible = "Bible mới do chủ truyện viết lại.\nCẤP_BẬC: Một | Hai | Ba"
    reply = client.put(f"{BASE}/projects/{pid}/bible", json={"bible_md": new_bible})
    assert reply.status_code == 200 and reply.json()["bible_md"] == new_bible
    with engine.connect() as conn:
        left = (
            conn.execute(select(ChapterPlan.number).where(ChapterPlan.project_id == uuid.UUID(pid)))
            .scalars()
            .all()
        )
    assert left == [1]
    again = client.put(f"{BASE}/projects/{pid}/bible", json={"bible_md": new_bible})
    assert again.status_code == 409
    assert client.put(f"{BASE}/projects/{pid}/bible", json={"bible_md": "ngắn"}).status_code == 422


def test_overview_reports_scores_and_export_downloads_every_format(
    client, engine, test_database_url
):
    pid = create(client, title="Kiếm Tâm").json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 2})
    run_queued(engine, test_database_url)
    project = client.get(f"{BASE}/projects/{pid}").json()
    assert project["avg_scores"]["bam_dan_y"] == 8 and project["overdue_threads"] == 0

    txt = client.get(f"{BASE}/projects/{pid}/export?format=txt")
    assert txt.status_code == 200 and txt.headers["content-type"].startswith("text/plain")
    assert 'filename="kiem-tam.txt"' in txt.headers["content-disposition"]
    assert "Chương 1" in txt.text and "AI" in txt.text
    epub = client.get(f"{BASE}/projects/{pid}/export?format=epub")
    assert zipfile.ZipFile(io.BytesIO(epub.content)).namelist()[0] == "mimetype"
    web = client.get(f"{BASE}/projects/{pid}/export?format=json").json()
    assert web["ai_generated"] and len(web["chapters"]) == 2
    assert client.get(f"{BASE}/projects/{pid}/export?format=pdf").status_code == 422
    assert client.get(f"{BASE}/projects/{uuid.uuid4()}/export").status_code == 404


def test_trial_report_measures_cost_quality_and_consistency(client, engine, test_database_url):
    from nie_core.db.session import make_session_factory
    from nie_core.trial import build_report

    pid = create(client, title="Thử báo cáo").json()["id"]
    client.post(f"{BASE}/projects/{pid}/runs", json={"chapters": 2})
    run_queued(engine, test_database_url)
    with make_session_factory(engine)() as session:
        text = build_report(session, uuid.UUID(pid), llm_settings(test_database_url))
    assert "## Chi phí theo bước" in text and "| chapter_check | judge |" in text
    assert "Chương đã viết: 2" in text and "Ước tính thô" in text
    assert "Điểm trung bình của giám khảo" in text and "Dàn ý: 2 tập, 6 arc" in text
