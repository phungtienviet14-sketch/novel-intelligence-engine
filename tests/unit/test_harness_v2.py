"""Pure parts of the second writing harness: genres, state checks, outline, pricing, export."""

import io
import json
import typing
import zipfile
from datetime import UTC, datetime

import pytest

from nie_core.config import Settings
from nie_core.llm.pricing import actual_cost, is_peak, peak_windows
from nie_core.schemas.writing import ExportFormat, GenreKey
from nie_core.writing.engine import _scene_index, _scores, _threads_opened
from nie_core.writing.export import (
    AI_NOTE,
    FORMATS,
    ExportBook,
    ExportChapter,
    render,
    to_md,
    to_txt,
    to_web_json,
)
from nie_core.writing.gates import GateConfig, hard_checks, metrics
from nie_core.writing.genres import DEFAULT_GENRE, GENERAL_CLICHES, genre_keys, get_genre
from nie_core.writing.outline import normalize_outline, position_for
from nie_core.writing.prompts import CRITERIA, plan_messages, scene_messages
from nie_core.writing.state import (
    Claim,
    canonical_predicate,
    check_states,
    is_dead,
    ladder_from_bible,
    latest_states,
    rank_of,
)
from nie_core.writing.store import Canon

LADDER = ["Luyện Khí", "Trúc Cơ", "Kết Đan", "Nguyên Anh"]


# --- genres --------------------------------------------------------------------------------------


def test_the_api_offers_exactly_the_known_genres():
    assert sorted(typing.get_args(GenreKey)) == sorted(genre_keys())
    assert DEFAULT_GENRE in genre_keys()


def test_every_genre_is_complete():
    for key in genre_keys():
        genre = get_genre(key)
        assert genre.key == key and genre.name and genre.writer
        assert len(genre.ranks) >= 3 and genre.payoff and genre.opening and genre.judge
        assert set(GENERAL_CLICHES) <= set(genre.all_cliches())


def test_an_unknown_genre_falls_back_to_the_default():
    assert get_genre("khong-co").key == DEFAULT_GENRE
    assert get_genre(None).key == DEFAULT_GENRE


def test_genre_reaches_the_writing_prompts():
    city = get_genre("do_thi_he_thong")
    bible = "Bible thử.\nCẤP_BẬC: F | E | D"
    canon = Canon(summaries=[], facts=[], threads=[], tail="")
    plan = plan_messages(bible, canon, 1, 5, genre=city, position="", due=[])
    assert city.name in " ".join(m["content"] for m in plan)
    scenes = [{"goal": "g", "conflict": "c", "turn": "t"}]
    chapter = {"number": 1, "title": "C1", "purpose": "p", "ending_hook": "h", "scenes": scenes}
    scene = scene_messages(bible, canon, chapter, 0, "", genre=city)
    assert city.writer in " ".join(m["content"] for m in scene)


def test_common_phrases_are_not_counted_as_cliches():
    text = ("Hắn khẽ gật đầu. Ngay lúc này, chỉ thấy bầu trời tựa như mực. " * 40).strip()
    assert metrics(text)["cliches"] == {}


def test_cliche_allowance_grows_with_chapter_length():
    config = GateConfig()
    used = " ".join(f"{c}." for c in GENERAL_CLICHES[:4] for _ in range(config.max_per_cliche))
    short = used + " chữ" * config.min_words
    long = used + " chữ" * (config.min_words * 4)
    assert "cliche_overuse" in {i.code for i in hard_checks(short, cfg=config)}
    assert "cliche_overuse" not in {i.code for i in hard_checks(long, cfg=config)}


# --- state checks --------------------------------------------------------------------------------


def test_predicates_fold_to_one_name():
    assert canonical_predicate("Cảnh giới") == canonical_predicate("tu vi")
    assert canonical_predicate("đang ở") == canonical_predicate("vị trí")


@pytest.mark.parametrize(
    ("value", "dead"),
    [
        ("đã chết", True),
        ("bỏ mạng dưới kiếm", True),
        ("sống lại sau khi chết", False),
        ("chưa chết", False),
        ("khỏe mạnh", False),
    ],
)
def test_is_dead(value, dead):
    assert is_dead(value) is dead


def test_ladder_comes_from_the_bible_or_the_default():
    assert ladder_from_bible("x\nCẤP_BẬC: A | B | C\n", ["z"]) == ["A", "B", "C"]
    assert ladder_from_bible("không có dòng cấp bậc", ["z", "y"]) == ["z", "y"]


def test_longer_rank_names_win():
    ladder = ["Võ Sư", "Đại Võ Sư", "Võ Vương"]
    assert rank_of("đã là Đại Võ Sư", ladder) == 1
    assert rank_of("Võ Sư tầng ba", ladder) == 0
    assert rank_of("phàm nhân", ladder) is None


def _before(*claims: Claim):
    return latest_states(claims)


def test_the_dead_do_not_act():
    before = _before(Claim("Lâm Phong", "tình trạng", "đã chết", chapter=3))
    found = check_states(before, [Claim("Lâm Phong", "ở", "Thanh Vân Tông")], LADDER)
    assert [f.code for f in found] == ["state.dead_active"]


@pytest.mark.parametrize(
    "claim",
    [
        Claim("Lâm Phong", "tình trạng", "sống lại nhờ đan dược"),
        Claim("Lâm Phong", "biết", "được nhớ lại trong hồi ức của sư muội"),
        Claim("Lâm Phong", "tình trạng", "đã chết"),
    ],
)
def test_revival_memory_and_still_dead_are_not_findings(claim):
    before = _before(Claim("Lâm Phong", "tình trạng", "đã chết", chapter=3))
    assert check_states(before, [claim], LADDER) == []


def test_aliases_point_to_one_person():
    before = _before(Claim("lâm phong", "tình trạng", "đã chết", chapter=3))
    found = check_states(
        before, [Claim("Phong ca", "ở", "chợ")], LADDER, names={"phong ca": "lâm phong"}
    )
    assert len(found) == 1


def test_rank_may_not_fall_without_a_reason():
    before = _before(Claim("Lâm Phong", "cảnh giới", "Kết Đan sơ kỳ", chapter=9))
    fell = check_states(before, [Claim("Lâm Phong", "tu vi", "Trúc Cơ")], LADDER)
    assert [f.code for f in fell] == ["state.rank_regression"]
    explained = Claim("Lâm Phong", "cảnh giới", "Trúc Cơ", quote="tu vi bị phế")
    assert check_states(before, [explained], LADDER) == []
    rose = Claim("Lâm Phong", "cảnh giới", "Nguyên Anh")
    assert check_states(before, [rose], LADDER) == []


# --- outline -------------------------------------------------------------------------------------


def test_outline_ranges_run_on_and_are_clamped():
    data = {
        "volumes": [
            {
                "title": "Một",
                "stage": 1,
                "arcs": [{"title": "a", "chapters": 1}, {"chapters": 500}],
            },
            {"title": "Hai", "arcs": [{"title": "c", "chapters": "x"}]},
            "rác",
            {"title": "Rỗng", "arcs": []},
        ]
    }
    outline = normalize_outline(data, 300)
    assert outline is not None and len(outline["volumes"]) == 2
    arcs = [a for v in outline["volumes"] for a in v["arcs"]]
    assert [(a["first"], a["last"]) for a in arcs] == [(1, 3), (4, 123), (124, 143)]
    assert arcs[1]["title"] == "Arc 2"


def test_outline_with_nothing_usable_is_none():
    assert normalize_outline({}, 300) is None
    assert normalize_outline({"volumes": [{"arcs": []}]}, 300) is None


def test_position_names_the_arc_and_warns_near_its_end():
    outline = normalize_outline(
        {"volumes": [{"title": "T", "arcs": [{"title": "A", "chapters": 10}, {"title": "B"}]}]},
        300,
    )
    middle = position_for(outline, 3)
    assert "«A»" in middle and "còn 7 chương" in middle and "«B»" in middle
    assert "sắp kết thúc" in position_for(outline, 8)
    assert "Đã đi hết dàn ý" in position_for(outline, 99)
    assert position_for(None, 1) == ""


# --- pricing -------------------------------------------------------------------------------------


def _settings(**kw) -> Settings:
    return Settings(_env_file=None, database_url="postgresql+psycopg://x@y/z", **kw)  # type: ignore[call-arg]


def test_peak_windows_parse_and_reject_nonsense():
    assert peak_windows("01-04, 06-10") == [(1, 4), (6, 10)]
    with pytest.raises(ValueError):
        peak_windows("10-02")
    with pytest.raises(ValueError):
        _settings(llm_peak_hours_utc="25-26")


def test_peak_is_weekdays_only_and_edges_count_as_peak():
    spec = "01-04,06-10"
    monday = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
    saturday = datetime(2026, 12, 12, 2, 0, tzinfo=UTC)
    assert is_peak(monday, spec)
    assert not is_peak(saturday, spec)
    assert not is_peak(monday.replace(hour=12), spec)
    assert is_peak(monday.replace(hour=0, minute=58), spec)  # two minutes before 01:00
    assert is_peak(monday.replace(hour=4, minute=1), spec)  # one minute after 04:00


def test_actual_cost_uses_cache_hits_and_the_offpeak_discount():
    settings = _settings()
    peak = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
    quiet = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    full = actual_cost("deepseek-flash", 1_000_000, 0, 0, settings, peak)
    assert full == pytest.approx(0.30)
    cached = actual_cost("deepseek-flash", 1_000_000, 0, 1_000_000, settings, peak)
    assert cached == pytest.approx(0.006)
    assert actual_cost("deepseek-flash", 1_000_000, 1_000_000, 0, settings, quiet) == pytest.approx(
        (0.30 + 1.20) / 2
    )
    # A cached count larger than the input is clamped, never a negative cost.
    assert actual_cost("deepseek-flash", 10, 0, 999, settings, peak) >= 0


def test_unlisted_models_and_switched_off_discounts_bill_the_full_price():
    quiet = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    off = _settings(llm_offpeak_pricing=False)
    assert actual_cost("deepseek-flash", 1_000_000, 0, 500_000, off, quiet) == pytest.approx(0.30)
    assert actual_cost("mock-writer", 1_000_000, 0, 1_000_000, _settings(), quiet) == pytest.approx(
        1.0
    )


# --- engine helpers ------------------------------------------------------------------------------


def test_scores_keep_only_known_criteria_in_range():
    raw = {key: 7 for key in CRITERIA} | {"la": 9, "suc_hut": "8.4", "moc_cuoi": 42}
    scores = _scores(raw)
    assert "la" not in scores and "moc_cuoi" not in scores
    assert scores["suc_hut"] == 8
    assert _scores("không phải dict") == {}


def test_threads_opened_accepts_both_shapes():
    texts, due = _threads_opened(
        ["Bí mật thanh kiếm", {"tuyen": "Kẻ thù cũ", "han": 12}, {"tuyen": ""}, 5, {"han": 3}]
    )
    assert texts == ["Bí mật thanh kiếm", "Kẻ thù cũ"]
    assert due == {"Kẻ thù cũ": 12}
    assert _threads_opened(None) == ([], {})


def test_scene_index_must_name_a_real_scene():
    assert _scene_index("2", 3) == 2
    assert (
        _scene_index(0, 3) is None and _scene_index(4, 3) is None and _scene_index("x", 3) is None
    )


# --- export --------------------------------------------------------------------------------------


def _book() -> ExportBook:
    return ExportBook(
        id="11111111-1111-1111-1111-111111111111",
        slug="thu",
        title="Kiếm <Đạo> & Tâm",
        genre="tien_hiep",
        genre_name="Tiên hiệp",
        description="Một câu chuyện.",
        chapters=[
            ExportChapter(
                1, "Khởi đầu", "Đoạn một <b>.\n\n# không phải tiêu đề\n\n1. không phải danh sách"
            ),
            ExportChapter(2, "Chương 2: Gặp gỡ", "Đoạn hai.", flagged=True),
        ],
    )


def test_api_formats_match_the_exporter():
    assert sorted(typing.get_args(ExportFormat)) == sorted(FORMATS)


def test_txt_and_md_label_the_story_as_ai_written():
    book = _book()
    txt = to_txt(book)
    assert AI_NOTE in txt and "Chương 1: Khởi đầu" in txt and "Chương 2: Gặp gỡ" in txt
    assert "Chương 2: Chương 2" not in txt
    md = to_md(book)
    assert AI_NOTE in md
    assert "\\# không phải tiêu đề" in md and "1\\. không phải danh sách" in md


def test_web_json_marks_flagged_chapters():
    data = to_web_json(_book())
    assert data["ai_generated"] is True and data["novel"]["chapter_count"] == 2
    assert [c["needs_review"] for c in data["chapters"]] == [False, True]
    content, media, ext = render(_book(), "json")
    assert ext == "json" and media == "application/json"
    assert json.loads(content)["format"] == "nie-web-export/1"


def test_epub_is_a_valid_container_and_escapes_text():
    content, media, ext = render(_book(), "epub")
    assert media == "application/epub+zip" and ext == "epub"
    archive = zipfile.ZipFile(io.BytesIO(content))
    first = archive.infolist()[0]
    assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
    assert archive.read("mimetype") == b"application/epub+zip"
    names = set(archive.namelist())
    assert {"META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml"} <= names
    assert {"OEBPS/ch00001.xhtml", "OEBPS/ch00002.xhtml"} <= names
    chapter = archive.read("OEBPS/ch00001.xhtml").decode()
    assert "&lt;b&gt;" in chapter and "<b>" not in chapter
    opf = archive.read("OEBPS/content.opf").decode()
    assert "Kiếm &lt;Đạo&gt; &amp; Tâm" in opf


def test_unknown_format_is_refused():
    with pytest.raises(ValueError):
        render(_book(), "pdf")
