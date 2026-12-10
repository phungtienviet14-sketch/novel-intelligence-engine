import random

from nie_core.llm.mock import make_prose
from nie_core.writing.gates import GateConfig, hard_checks, metrics


def good_body(words: int = 1800) -> str:
    return make_prose(random.Random(7), words)


def codes(issues):
    return {i.code for i in issues}


def test_good_chapter_has_no_blocking_issue():
    issues = hard_checks(good_body())
    assert not [i for i in issues if i.blocking]


def test_too_short_is_blocking():
    issues = hard_checks(good_body(400))
    assert "too_short" in codes(issues)
    assert next(i for i in issues if i.code == "too_short").blocking


def test_too_long_is_only_a_warning():
    issues = hard_checks(good_body(1800), cfg=GateConfig(max_words=1000))
    long_issue = next(i for i in issues if i.code == "too_long")
    assert not long_issue.blocking


def test_missing_and_short_scenes():
    scenes = [good_body(600), good_body(100)]
    issues = hard_checks(
        "\n\n".join(scenes) + "\n\n" + good_body(900), scenes=scenes, expected_scenes=3
    )
    assert {"missing_scenes", "short_scene"} <= codes(issues)


def test_placeholder_and_meta_text():
    assert "placeholder" in codes(hard_checks(good_body() + "\n\n[Cảnh tiếp theo ở đây]"))
    assert "placeholder" in codes(hard_checks(good_body() + " TODO sửa lại."))
    assert "meta_text" in codes(hard_checks("Dưới đây là chương truyện:\n\n" + good_body()))


def test_truncated_ending_is_blocking():
    body = good_body().rstrip(".") + " và rồi hắn"
    assert "bad_ending" in codes(hard_checks(body))


def test_non_vietnamese_text_is_flagged():
    english = " ".join(["the quick brown fox jumps over the lazy dog"] * 200) + "."
    assert "not_vietnamese" in codes(hard_checks(english))


def test_cjk_is_flagged():
    body = good_body() + " " + "蛊真人修仙" * 40 + "."
    assert "cjk_text" in codes(hard_checks(body))


def test_cliche_overuse():
    body = good_body() + " " + " ".join(["Hắn không khỏi thở dài."] * 6)
    issues = hard_checks(body)
    assert "cliche_overuse" in codes(issues)


def test_repetition_is_flagged():
    phrases = [f"mây trắng bay qua núi {i} rồi tan" for i in range(10)]
    body = good_body() + "\n\n" + "\n\n".join(" ".join([p] * 3) + "." for p in phrases)
    assert "repetition" in codes(hard_checks(body))


def test_repeated_names_are_not_repetition():
    lines = [f"Tinh Túc Tiên Tôn nhìn Thiên Đình lần {i}." for i in range(12)]
    body = good_body() + "\n\n" + "\n\n".join(lines)
    assert "repetition" not in codes(hard_checks(body))


def test_repeated_sentence_is_reported_whole():
    sentence = "nàng là sợi xích duy nhất giữ nó khỏi tan rã"
    body = good_body() + "".join(f"\n\nHắn hiểu {sentence} rồi {i}." for i in ("a", "b", "c"))
    issue = next(i for i in hard_checks(body) if i.code == "repetition")
    assert f"{sentence} rồi” ×3" in issue.detail


def test_a_looping_model_is_flagged():
    body = good_body() + "\n\n" + "gió thổi qua đỉnh núi lạnh " * 80
    assert "repetition" in codes(hard_checks(body))


def test_metrics_reports_counts():
    m = metrics("Hắn không khỏi nhìn. Hắn không khỏi cười. Hắn đi.")
    assert m["words"] > 5
    assert m["cliches"] == {"không khỏi": 2}
