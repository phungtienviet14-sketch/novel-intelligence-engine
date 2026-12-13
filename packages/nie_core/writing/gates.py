"""Hard, code-only quality gates for a chapter. No LLM is involved here."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from nie_core.writing.genres import GENERAL_CLICHES
from nie_core.writing.text import ends_cleanly, words

_CJK = re.compile(r"[㐀-鿿豈-﫿]")
_PLACEHOLDER = re.compile(
    r"\b(?:TODO|TBD|lorem ipsum)\b"
    r"|\[(?:cảnh|scene|tiếp tục|đoạn|insert|placeholder)[^\]]*\]"
    r"|\(\s*tiếp\s+tục[^)]*\)"
    r"|<<<|>>>|\[\[TASK",
    re.IGNORECASE,
)
# Only assistant-style lead-ins. "Đây là lần đầu tiên..." or "Chắc chắn là hắn..." are normal
# ways to open a chapter and must not be flagged.
_META_START = re.compile(
    r"^\s*(?:dưới đây là"
    r"|đây là (?:chương \d+|chương (?:mới|đã|tiếp theo)"
    r"|bản (?:viết|sửa|nháp|chỉnh sửa|biên tập)|phiên bản|nội dung|văn bản|kết quả)"
    r"|chắc chắn rồi|tất nhiên rồi|here is|here's|sure[,!]|certainly[,!])",
    re.IGNORECASE,
)
_MIN_ENDING_CHARS = 15


# Findings an owner may not wave through: the review they stand for never happened.
NOT_DISMISSABLE = frozenset({"judge_failed", "review.unavailable", "review.schema_invalid"})


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    detail: str
    blocking: bool = True
    scene: int | None = None  # 1-based scene the judge found it in; None when unknown

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "detail": self.detail, "blocking": self.blocking}
        if self.scene is not None:
            out["scene"] = self.scene
        return out


@dataclass(frozen=True, slots=True)
class GateConfig:
    min_words: int = 1500
    max_words: int = 9000
    min_scene_words: int = 250
    max_per_cliche: int = 3
    max_total_cliches: int = 10
    max_repeated_4grams: int = 4  # repeated phrases allowed per min_words of text
    max_repeated_share: float = 0.12
    long_repeat_words: int = 8  # one sentence this long used 3+ times is already too much
    min_vietnamese_ratio: float = 0.25
    max_cjk_ratio: float = 0.005
    # The genre's list (general plus its own); None is the general list.
    cliches: tuple[str, ...] | None = None
    # A weak ending hook holds the chapter only when the owner asked for it.
    block_weak_hook: bool = False
    # A judge score at or under this holds the chapter (criteria in prompts.CRITERIA).
    min_score: int = 3

    def cliche_list(self) -> tuple[str, ...]:
        return self.cliches if self.cliches is not None else GENERAL_CLICHES


__all__ = ["GateConfig", "Issue", "hard_checks", "metrics", "words"]


def metrics(text: str, cliches: tuple[str, ...] | None = None) -> dict[str, Any]:
    tokens = [t.lower() for t in words(text)]
    lowered = text.lower()
    grams = Counter(" ".join(tokens[i : i + 4]) for i in range(max(len(tokens) - 3, 0)))
    sentences = [s for s in re.split(r"[.!?…]+", text) if s.strip()]
    return {
        "words": len(tokens),
        "avg_sentence_words": round(len(tokens) / max(len(sentences), 1), 1),
        "cliches": {
            c: lowered.count(c) for c in (cliches or GENERAL_CLICHES) if lowered.count(c) > 1
        },
        "repeated_4grams": [g for g, k in grams.most_common(8) if k >= 3],
    }


def hard_checks(
    body: str,
    *,
    scenes: list[str] | None = None,
    expected_scenes: int | None = None,
    cfg: GateConfig | None = None,
) -> list[Issue]:
    cfg = cfg or GateConfig()
    issues: list[Issue] = []
    tokens = words(body)
    count = len(tokens)

    if count < cfg.min_words:
        issues.append(Issue("too_short", f"Chương chỉ có {count} từ, cần ít nhất {cfg.min_words}."))
    elif count > cfg.max_words:
        issues.append(
            Issue("too_long", f"Chương dài {count} từ (> {cfg.max_words}).", blocking=False)
        )

    if scenes is not None:
        if expected_scenes and len(scenes) < expected_scenes:
            issues.append(Issue("missing_scenes", f"Chỉ có {len(scenes)}/{expected_scenes} cảnh."))
        for i, scene in enumerate(scenes):
            n = len(words(scene))
            if n < cfg.min_scene_words:
                issues.append(
                    Issue("short_scene", f"Cảnh {i + 1} chỉ có {n} từ (< {cfg.min_scene_words}).")
                )

    if _PLACEHOLDER.search(body):
        issues.append(Issue("placeholder", "Còn dấu vết placeholder/ghi chú trong văn bản."))
    if _META_START.match(body):
        issues.append(Issue("meta_text", "Văn bản mở đầu bằng lời dẫn của model thay vì truyện."))

    last_paragraph = body.strip().split("\n\n")[-1].strip() if body.strip() else ""
    if len(last_paragraph) < _MIN_ENDING_CHARS or not ends_cleanly(last_paragraph):
        issues.append(Issue("bad_ending", "Đoạn cuối quá ngắn hoặc bị cắt dở, chưa có cú chốt."))

    if count >= 50:
        accented = sum(1 for t in tokens if any(ord(ch) > 127 for ch in t))
        if accented / count < cfg.min_vietnamese_ratio:
            issues.append(Issue("not_vietnamese", "Văn bản có vẻ không phải tiếng Việt."))
        if len(_CJK.findall(body)) / max(len(body), 1) > cfg.max_cjk_ratio:
            issues.append(Issue("cjk_text", "Lẫn chữ Hán/Trung trong văn bản."))

    lowered = body.lower()
    per = {c: lowered.count(c) for c in cfg.cliche_list()}
    over = {c: k for c, k in per.items() if k > cfg.max_per_cliche}
    # The total allowed grows with the chapter, like the repeated phrases below.
    total_allowed = max(cfg.max_total_cliches, cfg.max_total_cliches * count // cfg.min_words)
    if over or sum(per.values()) > total_allowed:
        detail = ", ".join(
            f"'{c}' ×{k}" for c, k in sorted(per.items(), key=lambda x: -x[1])[:5] if k
        )
        issues.append(Issue("cliche_overuse", f"Lạm dụng cliché: {detail}."))

    phrases, share = repeated_phrases(tokens)
    allowed = max(cfg.max_repeated_4grams, cfg.max_repeated_4grams * count // cfg.min_words)
    if (
        len(phrases) > allowed
        or share > cfg.max_repeated_share
        or any(len(p.split()) >= cfg.long_repeat_words for p, _ in phrases)
    ):
        worst = "; ".join(f"“{p}” ×{k}" for p, k in phrases[:6])
        issues.append(Issue("repetition", f"Các cụm sau bị lặp, hãy viết khác đi: {worst}."))
    return issues


def repeated_phrases(tokens: list[str]) -> tuple[list[tuple[str, int]], float]:
    """Phrases of 4+ words used 3+ times, worst first, and the share of words they cover.

    Names and titles ("Tinh Túc Tiên Tôn") must repeat, so a 4-gram with two or more
    capitalised words is ignored. Overlapping 4-grams are joined back into one phrase, so the
    rewrite is told which sentence to change.
    """
    lowered = [t.lower() for t in tokens]
    grams = [tuple(lowered[i : i + 4]) for i in range(max(len(tokens) - 3, 0))]
    names = {
        gram
        for i, gram in enumerate(grams)
        if sum(1 for t in tokens[i : i + 4] if t[:1].isupper()) >= 2
    }
    repeated = {g: k for g, k in Counter(grams).items() if k >= 3 and g not in names}
    covered = {i + j for i, g in enumerate(grams) if g in repeated for j in range(4)}

    following = {(g[:3], k): g for g, k in repeated.items()}
    continuations = {following.get((g[1:], k)) for g, k in repeated.items()}
    used: set[tuple[str, ...]] = set()
    phrases: list[tuple[str, int]] = []
    # Phrase starts first; what is left after them is a loop with no start of its own.
    for gram in sorted(repeated, key=lambda g: g in continuations):
        if gram in used:
            continue
        times, current, phrase = repeated[gram], gram, list(gram)
        used.add(gram)
        while (nxt := following.get((current[1:], times))) and nxt not in used:
            used.add(nxt)
            phrase.append(nxt[-1])
            current = nxt
        phrases.append((" ".join(phrase), times))
    phrases.sort(key=lambda p: -len(p[0].split()) * p[1])
    return phrases, len(covered) / max(len(tokens), 1)
