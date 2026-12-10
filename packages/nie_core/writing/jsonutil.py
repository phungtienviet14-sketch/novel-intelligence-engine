"""Extract a JSON object from model output."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_MAX_START_POSITIONS = 25


def extract_json(text: str) -> dict[str, Any]:
    """The first parsable JSON object in the text, ignoring code fences and trailing prose.

    Tries each ``{`` in turn so a brace in the model's preamble or afterword does not hide the
    real object. Raises ValueError if there is none.
    """
    fenced = _FENCE.search(text)
    candidate = fenced.group(1) if fenced else text
    decoder = json.JSONDecoder()
    start = candidate.find("{")
    for _ in range(_MAX_START_POSITIONS):
        if start == -1:
            break
        try:
            data, _end = decoder.raw_decode(candidate, start)
        except json.JSONDecodeError:
            start = candidate.find("{", start + 1)
            continue
        return data  # a document that starts with "{" can only be an object
    raise ValueError("no JSON object found")
