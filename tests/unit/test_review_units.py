import json
import random

import pytest

from nie_core.llm.mock import default_responder, make_prose, task_of
from nie_core.writing.engine import resolve_closed_threads
from nie_core.writing.gates import hard_checks
from nie_core.writing.jsonutil import extract_json
from nie_core.writing.prompts import check_messages, edit_messages
from nie_core.writing.store import _same_thread

THREADS = ["Bí ẩn thân thế", "Kẻ thù trong tông môn", "Lời thề trả thù"]


def body(words: int = 1800) -> str:
    return make_prose(random.Random(7), words)


def codes(issues) -> set[str]:
    return {i.code for i in issues}


# ---- gates: no false alarms on natural prose ----------------------------------------
@pytest.mark.parametrize(
    "opening",
    [
        "Đây là lần đầu tiên hắn thấy tuyết rơi trên núi.",
        "Chắc chắn là có người đã đến đây trước.",
        "Tất nhiên hắn không tin lời lão.",
        "Dưới chân núi, một con suối nhỏ chảy qua.",
    ],
)
def test_natural_chapter_openers_are_not_meta_text(opening):
    assert "meta_text" not in codes(hard_checks(opening + "\n\n" + body()))


@pytest.mark.parametrize(
    "lead",
    [
        "Dưới đây là chương 3 của truyện:",
        "Đây là chương 3 mà bạn yêu cầu.",
        "Đây là bản viết lại:",
        "Here is the chapter:",
        "Sure, đây là:",
        "Chắc chắn rồi! ",
        "Certainly! Below",
    ],
)
def test_assistant_lead_ins_are_still_meta_text(lead):
    assert "meta_text" in codes(hard_checks(lead + "\n\n" + body()))


def test_short_but_complete_last_line_is_a_valid_ending():
    text = body() + '\n\n"Ngươi chết chắc rồi!"'
    assert "bad_ending" not in codes(hard_checks(text))


def test_tiny_last_line_is_still_flagged():
    assert "bad_ending" in codes(hard_checks(body() + "\n\nXong."))


# ---- JSON extraction ----------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ('{"a": 1} và sau đó {ghi chú}', {"a": 1}),
        ('Kết quả {tạm}: {"a": 2}', {"a": 2}),
        ('```json\n{"a": 3}\n```\nGhi chú: {x}', {"a": 3}),
        ('```json\n{"a": 4}', {"a": 4}),
        ('{"a": {"b": [1, 2, {"c": 3}]}} xong', {"a": {"b": [1, 2, {"c": 3}]}}),
        ('{"a": 1}{"a": 2}', {"a": 1}),
    ],
)
def test_extract_json_finds_the_first_real_object(text, expected):
    assert extract_json(text) == expected


@pytest.mark.parametrize("bad", ['{"a": 1', "{" * 60, "chỉ là lời văn"])
def test_extract_json_gives_up_cleanly(bad):
    with pytest.raises(ValueError):
        extract_json(bad)


# ---- closing story threads ----------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ([0, 2], [THREADS[0], THREADS[2]]),
        (["1", " 2 "], [THREADS[1], THREADS[2]]),
        ([1.0], [THREADS[1]]),
        ([5, -1, 99, 1.5], []),
        ([True, False, None, [], {}], []),
        (["Lời thề trả thù"], ["Lời thề trả thù"]),
        (["  ", ""], []),
        (None, []),
        ("0", []),
        ({"0": 1}, []),
    ],
)
def test_resolve_closed_threads(raw, expected):
    assert resolve_closed_threads(raw, THREADS) == expected


@pytest.mark.parametrize(
    "closed,thread,expected",
    [
        ("Bí ẩn thân thế", "bí ẩn thân thế", True),
        ("BÍ ẨN THÂN THẾ", "Bí ẩn thân thế", True),
        ("bí ẩn thân thế đã được giải đáp", "Bí ẩn thân thế", True),
        ("thân thế", "Bí ẩn thân thế của nhân vật chính", True),
        ("bí", "Bí ẩn thân thế", False),
        ("thân", "Bí ẩn thân thế", False),
        ("Lời thề", "Bí ẩn thân thế", False),
    ],
)
def test_same_thread_needs_a_real_match(closed, thread, expected):
    assert _same_thread(closed, thread) is expected


# ---- prompts and the mock judge -----------------------------------------------------
def test_check_prompt_numbers_open_threads_from_zero():
    text = check_messages(["f"], "thân bài", ["Tuyến A", "Tuyến B"])[-1]["content"]
    assert "TUYẾN ĐANG MỞ" in text and "0. Tuyến A" in text and "1. Tuyến B" in text


@pytest.mark.parametrize("threads", [None, []])
def test_check_prompt_without_threads_has_no_thread_block(threads):
    assert "TUYẾN ĐANG MỞ" not in check_messages(["f"], "b", threads)[-1]["content"]


def test_mock_judge_closes_thread_zero_only_when_one_is_listed():
    listed = json.loads(default_responder("m", check_messages([], "b", ["T"])))
    unlisted = json.loads(default_responder("m", check_messages([], "b")))
    assert listed["threads_closed"] == [0]
    assert unlisted["threads_closed"] == [] and unlisted["threads_opened"]


def test_edit_prompt_wraps_text_in_delimiters_and_keeps_its_task():
    messages = edit_messages("văn bản gốc")
    assert task_of(messages) == "edit"
    assert "<<<VĂN BẢN>>>\nvăn bản gốc\n<<<HẾT>>>" in messages[-1]["content"]
