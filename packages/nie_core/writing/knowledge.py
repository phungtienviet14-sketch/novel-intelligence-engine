"""What a chapter establishes about people and places, kept only with a verbatim quote.

Pure functions: the model proposes, this code throws away whatever the text does not back.
"""

from __future__ import annotations

import unicodedata
from typing import Any

ENTITY_TYPES = ("CHARACTER", "LOCATION", "FACTION", "ARTIFACT", "CONCEPT", "RULE")
MAX_ENTITIES = 40
MAX_ASSERTIONS = 60
MAX_ALIASES = 8
MIN_QUOTE_CHARS = 12  # shorter than this is found in any chapter and proves nothing
MAX_QUOTE_CHARS = 400  # longer is the chapter pasted back, not a quote


def norm(text: str) -> str:
    """Compare names and quotes by this: NFC, single spaces, case folded. Diacritics stay."""
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", "").split())[:limit]


def _items(value: Any, limit: int) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)][:limit]


def verify_delta(
    raw: dict[str, Any], body: str, known: list[str]
) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Return the part of ``raw`` the chapter text supports, and how many claims were dropped.

    A claim needs a quote found in ``body`` (12 to 400 characters once :func:`norm`-ed) and a
    subject that is a listed or known entity.
    """
    entities: dict[str, dict[str, Any]] = {}
    for item in _items(raw.get("entities"), MAX_ENTITIES):
        name = _text(item.get("name"), 120)
        if not name:
            continue
        kind = str(item.get("type", "")).upper()
        given = item.get("aliases")
        raw_aliases = given if isinstance(given, list) else []
        aliases = [a for a in (_text(x, 120) for x in raw_aliases) if a and norm(a) != norm(name)]
        entities[norm(name)] = {
            "name": name,
            "type": kind if kind in ENTITY_TYPES else "CHARACTER",
            "aliases": aliases[:MAX_ALIASES],
        }
    names = {norm(name) for name in known}
    for key, entity in entities.items():
        names.add(key)
        names.update(norm(a) for a in entity["aliases"])

    haystack = norm(body)
    assertions: list[dict[str, Any]] = []
    dropped = 0
    for item in _items(raw.get("assertions"), MAX_ASSERTIONS):
        subject = _text(item.get("subject"), 120)
        predicate = _text(item.get("predicate"), 80)
        value = _text(item.get("value"), 500)
        quote = _text(item.get("quote"), 500).strip("\"'“”‘’ ")
        if (
            not (subject and predicate and value and quote)
            or norm(subject) not in names
            or not MIN_QUOTE_CHARS <= len(norm(quote)) <= MAX_QUOTE_CHARS
            or norm(quote) not in haystack
        ):
            dropped += 1
        else:
            assertions.append(
                {"subject": subject, "predicate": predicate, "value": value, "quote": quote}
            )

    used = {norm(a["subject"]) for a in assertions}
    kept = [
        entity
        for key, entity in entities.items()
        if key in haystack or any(norm(n) in used for n in [entity["name"], *entity["aliases"]])
    ]
    return {"entities": kept, "assertions": assertions}, dropped
