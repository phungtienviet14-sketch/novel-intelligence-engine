"""Small text helpers shared by the gates, the engine and the store."""

from __future__ import annotations

import re

from nie_core.llm.types import clean_model_text

__all__ = ["clean_model_text", "ends_cleanly", "words"]

_WORD = re.compile(r"\w+", re.UNICODE)
_TERMINAL = (".", "!", "?", "…", '"', "”", "»", ")", "’", "'")


def words(text: str) -> list[str]:
    """Vietnamese syllables count as words, so this is the one counting rule everywhere."""
    return _WORD.findall(text)


def ends_cleanly(text: str) -> bool:
    """False when the text stops mid-sentence, the usual sign of a truncated model answer."""
    return text.rstrip().endswith(_TERMINAL)
