from nie_core.writing.knowledge import verify_delta

BODY = "Lan rời làng Vân lúc sớm.  Cô   mang theo thanh kiếm gỉ."


def claim(subject="Lan", quote="Lan rời làng Vân", value="đã đi"):
    return {"subject": subject, "predicate": "tình trạng", "value": value, "quote": quote}


def test_only_claims_the_text_says_are_kept():
    raw = {
        "entities": [{"name": "Lan", "type": "CHARACTER"}, {"name": "Ma Tôn", "type": "x"}],
        "assertions": [
            claim(),
            claim(quote="cô MANG theo thanh kiếm gỉ", value="có kiếm"),  # spacing and case differ
            claim(quote="Lan đã chết"),  # not in the chapter
            claim(subject="Hùng"),  # nobody by that name
            {"subject": "Lan"},
        ],
    }
    delta, dropped = verify_delta(raw, BODY, [])
    assert [a["value"] for a in delta["assertions"]] == ["đã đi", "có kiếm"]
    assert dropped == 3
    assert [e["name"] for e in delta["entities"]] == ["Lan"]  # Ma Tôn is neither named nor used


def test_a_known_name_needs_no_new_entry_and_garbage_is_ignored():
    delta, dropped = verify_delta({"entities": "x", "assertions": [claim()]}, BODY, ["lan"])
    assert delta["entities"] == [] and len(delta["assertions"]) == 1 and dropped == 0
    assert verify_delta({}, BODY, []) == ({"entities": [], "assertions": []}, 0)


def test_a_quote_too_short_or_too_long_to_be_evidence_is_dropped():
    body = "Lan rời làng Vân lúc sớm. " + "đi " * 300
    long_quote = body.strip()
    raw = {
        "entities": [{"name": "Lan", "type": "CHARACTER"}],
        "assertions": [
            claim(quote="là", value="a"),  # in every chapter, proves nothing
            claim(quote="Lan rời làng", value="b"),  # 12 characters: enough
            claim(quote="Lan rời làn", value="c"),  # 11 characters
            claim(quote=long_quote, value="d"),  # the whole chapter is not a quote
        ],
    }
    delta, dropped = verify_delta(raw, body, [])
    assert [a["value"] for a in delta["assertions"]] == ["b"]
    assert dropped == 3
