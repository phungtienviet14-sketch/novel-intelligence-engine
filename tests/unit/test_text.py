import pytest

from nie_core.writing.text import clean_model_text, ends_cleanly, words


def test_words_counts_syllables_and_ignores_punctuation():
    assert len(words("Hắn — lặng lẽ — bước đi.")) == 5
    assert words("") == [] and words("  \n ") == []


def test_words_is_the_same_rule_the_gates_use():
    from nie_core.writing import gates

    assert gates.words is words


@pytest.mark.parametrize(
    "text",
    [
        "Hắn cười.",
        "Hắn hỏi?",
        "Thật sao!",
        "Hắn im lặng…",
        'Hắn nói: "Đi thôi."',
        "“Đi thôi”",
        "(xong)",
        "Hắn ừ.\n\n  ",
    ],
)
def test_sentence_endings_are_clean(text):
    assert ends_cleanly(text)


@pytest.mark.parametrize("text", ["Hắn bước vào và", "Hắn nói,", "", "Hắn đi —", "   "])
def test_cut_off_text_is_not_clean(text):
    assert not ends_cleanly(text)


def test_nul_bytes_are_removed():
    assert clean_model_text("a\x00b\x00") == "ab"
    assert clean_model_text("không có gì") == "không có gì"
