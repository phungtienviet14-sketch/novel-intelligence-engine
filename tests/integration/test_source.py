"""Continuing an imported book: EPUB reading, import, study and the first written chapter.

Every book here is synthetic.
"""

import unicodedata
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import func, select

from nie_core.db.models import (
    CanonFact,
    CanonThread,
    ChapterPlan,
    DecisionLog,
    SourceChapter,
    SourceNote,
    WritingProject,
    WritingRun,
)
from nie_core.db.session import make_session_factory
from nie_core.llm.mock import MockLlm, default_responder, task_of
from nie_core.llm.types import LlmFatalError, LlmTransientError
from nie_core.services import writing as service
from nie_core.source import cli, epub
from nie_core.source.epub import EpubError, read_epub
from nie_core.source.importer import create_continuation, import_epub
from nie_core.source.study import arc_groups, reading_order
from nie_core.writing import store
from tests.integration.test_writing_engine import llm_settings
from tests.integration.test_writing_runner import (
    chapters,
    execute,
    project_status,
    queue,
    run_row,
)


def make_epub(path: Path, documents: list[str], title: str = "Truyện Thử") -> Path:
    items = "".join(
        f'<item id="d{i}" href="Text/c{i}.xhtml" media-type="application/xhtml+xml"/>'
        for i in range(len(documents))
    )
    spine = "".join(f'<itemref idref="d{i}"/>' for i in range(len(documents)))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "OEBPS/content.opf",
            f"<package><metadata><dc:title>{title}</dc:title></metadata>"
            f"<manifest>{items}</manifest><spine>{spine}</spine></package>",
        )
        for i, body in enumerate(documents):
            archive.writestr(
                f"OEBPS/Text/c{i}.xhtml",
                f"<html><head><title>Chương 999</title></head><body>{body}</body></html>",
            )
    return path


def book(path: Path, count: int) -> Path:
    return make_epub(
        path,
        [
            f"<h2>Chương {n}: Hồi {n}</h2><p>Nội dung riêng của chương {n}.</p>"
            f"<p>Đoạn kết chương {n}.</p>"
            for n in range(1, count + 1)
        ],
    )


@pytest.fixture
def settings(test_database_url, tmp_path):
    return llm_settings(test_database_url, data_root=tmp_path / "data")


def continuation(engine, settings, path: Path, title: str = "Viết tiếp", **kw):
    with make_session_factory(engine)() as session:
        revision_id, _ = import_epub(session, settings, path)
        kw.setdefault("dry_run", settings.llm_provider == "mock")
        return create_continuation(session, revision_id, title, **kw)


def write_one(engine, settings, project, client) -> WritingRun:
    run_id = queue(engine, project.id, project.first_chapter)
    execute(engine, settings, run_id, client)
    return run_row(engine, run_id)


def kinds(engine, pid) -> list[str]:
    with make_session_factory(engine)() as s:
        return list(s.scalars(select(DecisionLog.kind).where(DecisionLog.project_id == pid)))


def failing_study(error: Exception, only: str = ""):
    def responder(model, messages):
        if task_of(messages) == "study" and only in messages[-1]["content"]:
            raise error
        return default_responder(model, messages)

    return responder


# ---- reading the EPUB ---------------------------------------------------------------
def test_read_epub_extracts_clean_chapters(tmp_path):
    toc = "".join(f"<p>Chương {n}: Mục lục</p>" for n in range(1, 26))
    documents = [
        toc,
        "<p>Lời nói đầu không phải chương.</p>",
        "<p>Quyển 1: Khởi đầu</p><h2>Chương 1: Mở mắt</h2><p>Dịch: Một Người</p>"
        "<p>Chương 1: Mở mắt</p><p>Ph­ương Nguyên mở mắt &amp; nhìn.</p><p>***</p>"
        "<p>Đọc thêm tại www.trang-la.com</p>",
        unicodedata.normalize("NFD", "<h2>Chương 2</h2><p>Trời vẫn mưa.</p>"),
        "<p>Quyển 2: Rời núi</p><h2>Chương 3: Đi xa</h2>"
        "<p>Bản đầy đủ của chương ba, dài hơn hẳn.</p>",
        "<h2>Chương 3: Đi xa</h2><p>Bản cụt.</p>",
    ]
    title, found = read_epub(make_epub(tmp_path / "a.epub", documents))

    assert title == "Truyện Thử"
    assert [c.number for c in found] == [1, 2, 3]
    assert [c.title for c in found] == ["Mở mắt", "Chương 2", "Đi xa"]
    assert [c.volume for c in found] == ["Quyển 1: Khởi đầu"] * 2 + ["Quyển 2: Rời núi"]
    assert found[0].body == "Phương Nguyên mở mắt & nhìn."
    assert found[1].body == "Trời vẫn mưa."
    assert found[2].body.startswith("Bản đầy đủ")


def test_read_epub_rejects_unusable_files(tmp_path, monkeypatch):
    not_zip = tmp_path / "x.epub"
    not_zip.write_text("không phải zip", encoding="utf-8")
    with pytest.raises(EpubError, match="Không mở được"):
        read_epub(not_zip)

    no_package = tmp_path / "y.epub"
    with zipfile.ZipFile(no_package, "w") as archive:
        archive.writestr("a.txt", "a")
    with pytest.raises(EpubError, match="opf"):
        read_epub(no_package)

    with pytest.raises(EpubError, match="Không tìm thấy chương"):
        read_epub(make_epub(tmp_path / "z.epub", ["<p>Chỉ có lời tựa.</p>"]))

    good = book(tmp_path / "b.epub", 2)
    monkeypatch.setattr(epub, "MAX_ENTRY_BYTES", 10)
    with pytest.raises(EpubError, match="quá lớn"):
        read_epub(good)
    monkeypatch.setattr(epub, "MAX_TOTAL_BYTES", 10)
    with pytest.raises(EpubError, match="giải nén"):
        read_epub(good)


# ---- reading order ------------------------------------------------------------------
def test_reading_order_takes_latest_then_opening_then_backwards():
    batches = reading_order(list(range(1, 201)))
    assert [b[0] for b in batches[:4]] == [191, 181, 171, 161]
    assert [b[0] for b in batches[4:9]] == [1, 11, 21, 31, 41]
    assert [b[0] for b in batches[9:11]] == [151, 141]
    assert batches[-1][0] == 51
    assert sorted(n for b in batches for n in b) == list(range(1, 201))
    assert sorted(n for b in reading_order(list(range(1, 26))) for n in b) == list(range(1, 26))


def test_scene_length_follows_the_book():
    assert store.scene_length_for(1500) == "400-600"
    assert store.scene_length_for(2300) == "600-800"
    assert store.scene_length_for(9000) == "900-1100"


def test_arc_groups_break_at_gaps_and_length():
    def note(first: int) -> SourceNote:
        return SourceNote(first_chapter=first, last_chapter=first + 9)

    notes = [note(1), note(11), *[note(n) for n in range(101, 351, 10)]]
    groups = arc_groups(notes)
    assert [(g[0].first_chapter, g[-1].last_chapter) for g in groups] == [
        (1, 20),
        (101, 300),
        (301, 350),
    ]


# ---- import -------------------------------------------------------------------------
def test_import_is_once_per_file_and_keeps_a_copy(engine, settings, tmp_path):
    path = book(tmp_path / "truyen.epub", 12)
    with make_session_factory(engine)() as session:
        revision_id, count = import_epub(session, settings, path)
        assert count == 12
        assert import_epub(session, settings, path) == (revision_id, 12)
        total = session.scalar(select(func.count()).select_from(SourceChapter))
        assert total == 12
        project = create_continuation(session, revision_id, "Tiếp", idea="đi xa")
        assert project.first_chapter == 13
        assert project.brief_json == {"idea": "đi xa"}
        assert create_continuation(session, revision_id, "Tiếp").id == project.id
    assert len(list(settings.originals_dir.glob("*.epub"))) == 1


def test_a_dry_run_and_a_real_continuation_are_separate_stories(engine, settings, tmp_path):
    """The same book and title under another provider must not hand back the old dry-run story."""
    path = book(tmp_path / "hai.epub", 12)
    with make_session_factory(engine)() as session:
        revision_id, _ = import_epub(session, settings, path)
        dry = create_continuation(session, revision_id, "Tiếp", dry_run=True)
        real = create_continuation(session, revision_id, "Tiếp", dry_run=False)
        assert dry.is_dry_run and not real.is_dry_run and dry.id != real.id
        assert create_continuation(session, revision_id, "Tiếp", dry_run=True).id == dry.id
        assert create_continuation(session, revision_id, "Tiếp", dry_run=False).id == real.id


# ---- study and write ----------------------------------------------------------------
def test_study_builds_canon_and_writes_the_next_chapter(engine, settings, tmp_path):
    project = continuation(engine, settings, book(tmp_path / "t.epub", 60))
    mock = MockLlm()
    run = write_one(engine, settings, project, mock)

    assert run.status == "succeeded", run.error
    assert chapters(engine, project.id) == 1
    assert (mock.tasks("study"), mock.tasks("study_tail"), mock.tasks("arc")) == (6, 4, 1)
    assert mock.tasks("source_bible") == 1 and mock.tasks("premises") == 0

    with make_session_factory(engine)() as s:
        stored = s.get(WritingProject, project.id)
        assert stored.bible_md.startswith("# Bible giả lập từ truyện gốc")
        fact = s.scalar(select(CanonFact).where(CanonFact.fact == "Sự thật từ truyện gốc."))
        assert fact.source_chapter == 60
        thread = s.scalar(select(CanonThread).where(CanonThread.thread == "Tuyến từ truyện gốc"))
        assert thread.opened_chapter == 60
        planned = s.scalars(select(ChapterPlan.number).order_by(ChapterPlan.number)).all()
        assert planned == [61, 62, 63, 64, 65]

        before = store.canon_snapshot(s, project.id, 61)
        assert before.summaries[0] == (41, "Tóm tắt chương 41.")
        assert before.summaries[-1] == (60, "Tóm tắt chương 60.")
        assert before.tail.endswith("Đoạn kết chương 60.")
        assert before.scene_length == "400-600"  # a book of very short chapters
        after = store.canon_snapshot(s, project.id, 62)
        assert [n for n, _ in after.summaries][-2:] == [60, 61]
        assert "chương 60" not in after.tail

        out = service.project_overview(s, project.id, 5.0)
    assert (out.first_chapter, out.source_chapters, out.source_read) == (61, 60, 60)


def test_second_story_reuses_the_notes(engine, settings, tmp_path):
    path = book(tmp_path / "t.epub", 60)
    write_one(engine, settings, continuation(engine, settings, path, "Một"), MockLlm())
    mock = MockLlm()
    run = write_one(engine, settings, continuation(engine, settings, path, "Hai"), mock)

    assert run.status == "succeeded", run.error
    assert (mock.tasks("study"), mock.tasks("study_tail"), mock.tasks("arc")) == (0, 0, 0)
    assert mock.tasks("source_bible") == 1


def test_dry_run_notes_are_not_used_by_a_real_model(engine, settings, tmp_path):
    path = book(tmp_path / "t.epub", 30)
    write_one(engine, settings, continuation(engine, settings, path, "Thử"), MockLlm())
    other = settings.model_copy(update={"llm_model_writer": "mock-writer-2"})
    mock = MockLlm()
    write_one(engine, other, continuation(engine, other, path, "Thật"), mock)
    assert mock.tasks("study") == 3 and mock.tasks("study_tail") == 4


def test_small_reading_budget_still_reads_the_latest_chapters(engine, settings, tmp_path):
    path = book(tmp_path / "t.epub", 100)
    project = continuation(engine, settings, path, read_budget_usd=0.000001)
    mock = MockLlm()
    run = write_one(engine, settings, project, mock)

    assert run.status == "succeeded", run.error
    assert mock.tasks("study") == 2  # one wave
    assert "study_budget" in kinds(engine, project.id)
    with make_session_factory(engine)() as s:
        read = s.scalars(
            select(SourceNote.first_chapter)
            .where(SourceNote.level == 0)
            .order_by(SourceNote.first_chapter)
        ).all()
    assert read == [81, 91]


def test_batch_refused_by_the_provider_is_skipped(engine, settings, tmp_path):
    project = continuation(engine, settings, book(tmp_path / "t.epub", 60))
    responder = failing_study(LlmFatalError("HTTP 400: content filter"), "=== Chương 11:")
    run = write_one(engine, settings, project, MockLlm(responder))

    assert run.status == "succeeded", run.error
    assert "study_skip" in kinds(engine, project.id)
    with make_session_factory(engine)() as s:
        assert service.project_overview(s, project.id, 5.0).source_read == 50


def test_repeated_failures_stop_the_run(engine, settings, tmp_path):
    project = continuation(engine, settings, book(tmp_path / "t.epub", 60))
    run = write_one(
        engine, settings, project, MockLlm(failing_study(LlmTransientError("mất mạng")))
    )
    assert run.status == "failed"
    assert chapters(engine, project.id) == 0
    assert project_status(engine, project.id) == "failed"


def test_wrong_key_stops_at_once(engine, settings, tmp_path):
    project = continuation(engine, settings, book(tmp_path / "t.epub", 60))
    mock = MockLlm(failing_study(LlmFatalError("HTTP 401: unauthorized")))
    run = write_one(engine, settings, project, mock)

    assert run.status == "failed" and "401" in run.error
    assert mock.tasks("study") <= 2
    assert mock.tasks("source_bible") == 0


# ---- API and command line -----------------------------------------------------------
def test_run_target_must_follow_the_book(client, engine, settings, tmp_path):
    project = continuation(engine, settings, book(tmp_path / "t.epub", 12))
    url = f"/api/v1/writing/projects/{project.id}/runs"
    assert client.post(url, json={"chapters": 1}).status_code == 409
    assert client.post(url, json={"chapters": 13 + 500}).status_code == 409
    assert client.post(url, json={"chapters": 13}).status_code == 201


def test_cli_imports_and_queues(engine, settings, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    path = book(tmp_path / "Truyện.epub", 12)

    assert cli.main([str(path), "--chapters", "2"]) == 0
    assert "viết tiếp từ chương 13" in capsys.readouterr().out
    with make_session_factory(engine)() as s:
        assert s.scalar(select(WritingRun.target_chapters)) == 14
        assert s.scalar(select(WritingProject.title)) == "Truyện - viết tiếp"

    assert cli.main([str(path), "--chapters", "2"]) == 1  # a run is already queued
    assert cli.main([str(tmp_path / "không-có.epub")]) == 2
    bad = tmp_path / "hỏng.epub"
    bad.write_text("x", encoding="utf-8")
    assert cli.main([str(bad)]) == 1


def two_volume_book(path: Path, restart: bool) -> Path:
    docs = []
    for vol in (1, 2):
        for n in range(1, 4):
            shown = n if restart else (vol - 1) * 3 + n
            docs.append(
                (f"<p>Quyển {vol}</p>" if n == 1 else "")
                + f"<h2>Chương {shown}: Hồi {vol}.{n}</h2><p>Nội dung quyển {vol} chương {n}.</p>"
                f"<p>Đoạn kết {vol}.{n}.</p>"
            )
    return make_epub(path, docs)


def test_volumes_restarting_at_one_keep_every_chapter(tmp_path, engine, settings):
    path = two_volume_book(tmp_path / "v.epub", restart=True)
    _, chapters_read = read_epub(path)
    assert [c.number for c in chapters_read] == [1, 2, 3, 4, 5, 6]
    assert [c.source_number for c in chapters_read] == [1, 2, 3, 1, 2, 3]
    assert [c.volume_index for c in chapters_read] == [1, 1, 1, 2, 2, 2]
    project = continuation(engine, settings, path)
    assert project.first_chapter == 7
    with make_session_factory(engine)() as s:
        rows = s.execute(
            select(SourceChapter.number, SourceChapter.source_number, SourceChapter.body)
            .where(SourceChapter.revision_id == project.source_revision_id)
            .order_by(SourceChapter.number)
        ).all()
    assert len(rows) == 6 and "quyển 2 chương 1" in rows[3].body


def test_continuous_numbering_across_volumes_is_left_alone(tmp_path):
    _, chapters_read = read_epub(two_volume_book(tmp_path / "c.epub", restart=False))
    assert [c.number for c in chapters_read] == [1, 2, 3, 4, 5, 6]
    assert all(c.source_number is None for c in chapters_read)
