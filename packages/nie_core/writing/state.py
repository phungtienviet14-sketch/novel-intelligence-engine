"""Character state: normalised predicates, the rank ladder, and code-only consistency checks.

Everything here is pure (no database, no model): the engine hands in what the canon already says
about each person and what the new chapter claims, and gets back findings.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from nie_core.writing.knowledge import norm

# Predicates the extractor may write in many ways, folded to one name each.
_PREDICATES: dict[str, tuple[str, ...]] = {
    "ở": ("ở", "vị trí", "đang ở", "nơi ở", "địa điểm", "tại", "location"),
    "tình trạng": (
        "tình trạng",
        "trạng thái",
        "sống chết",
        "sức khỏe",
        "thương tích",
        "status",
    ),
    "cảnh giới": (
        "cảnh giới",
        "cấp bậc",
        "cấp độ",
        "tu vi",
        "cấp",
        "level",
        "đẳng cấp",
        "thực lực",
    ),
    "địa vị": ("địa vị", "chức vụ", "thân phận", "vai trò", "danh hiệu"),
    "sở hữu": ("sở hữu", "có", "mang", "cầm", "vật phẩm"),
    "quan hệ": ("quan hệ", "mối quan hệ", "liên hệ"),
    "biết": ("biết", "hiểu", "phát hiện", "nhận ra"),
}
_PREDICATE_INDEX = {norm(alias): key for key, aliases in _PREDICATES.items() for alias in aliases}

_DEAD = re.compile(
    r"(?<!\w)(đã chết|chết|tử vong|qua đời|bỏ mạng|thiệt mạng|tử trận|hồn phi phách tán)(?!\w)"
)
_NOT_DEAD = re.compile(
    r"(?<!\w)(chưa chết|không chết|giả chết|suýt chết|thoát chết|sống lại|hồi sinh|phục sinh"
    r"|sắp chết|hấp hối|cận kề cái chết|tưởng đã chết)(?!\w)"
)
# Ways a dead person may still appear without it being an error.
_AFTERLIFE = re.compile(
    r"(?<!\w)(hồi ức|nhớ lại|ký ức|hồi tưởng|giấc mơ|mơ thấy|hồn ma|vong hồn|linh hồn|tàn hồn"
    r"|di vật|di ngôn|di thư|bia mộ|ngôi mộ|tang lễ|thi thể|xác)(?!\w)"
)

RANK_LINE = re.compile(r"^\s*CẤP_BẬC\s*:\s*(.+)$", re.MULTILINE | re.IGNORECASE)


def canonical_predicate(predicate: str) -> str:
    key = norm(predicate)
    return _PREDICATE_INDEX.get(key, key)


def is_dead(value: str) -> bool:
    text = norm(value)
    return bool(_DEAD.search(text)) and not _NOT_DEAD.search(text)


def ladder_from_bible(bible: str, default: Sequence[str]) -> list[str]:
    """The rank ladder the bible gives on its ``CẤP_BẬC:`` line, or the genre's default."""
    found = RANK_LINE.findall(bible or "")
    if found:
        ranks = [r.strip(" .*`") for r in found[-1].split("|")]
        ranks = [r for r in ranks if r]
        if len(ranks) >= 2:
            return ranks
    return list(default)


def rank_of(value: str, ladder: Sequence[str]) -> int | None:
    """Index of the highest rank named in ``value``; longer names first, so "Đại Võ Sư" is not
    read as "Võ Sư"."""
    text = norm(value)
    order = sorted(range(len(ladder)), key=lambda i: -len(ladder[i]))
    taken: list[tuple[int, int]] = []
    best: int | None = None
    for i in order:
        name = norm(ladder[i])
        if not name:
            continue
        for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            span = (match.start(), match.end())
            if any(s < span[1] and span[0] < e for s, e in taken):
                continue  # inside a longer rank name already matched
            taken.append(span)
            best = i if best is None else max(best, i)
    return best


@dataclass(frozen=True, slots=True)
class Claim:
    """One thing a chapter (or the canon) says about one person."""

    subject: str
    predicate: str
    value: str
    quote: str = ""
    chapter: int | None = None


@dataclass(frozen=True, slots=True)
class StateFinding:
    code: str
    detail: str


def latest_states(claims: Iterable[Claim]) -> dict[str, dict[str, Claim]]:
    """Per subject (normalised name), the newest claim for each canonical predicate."""
    out: dict[str, dict[str, Claim]] = {}
    for claim in claims:
        out.setdefault(norm(claim.subject), {})[canonical_predicate(claim.predicate)] = claim
    return out


def check_states(
    before: dict[str, dict[str, Claim]],
    new: Sequence[Claim],
    ladder: Sequence[str],
    *,
    names: dict[str, str] | None = None,
) -> list[StateFinding]:
    """What the new chapter claims that the canon rules out.

    - ``state.dead_active``: someone the canon says is dead acts (any claim about them that is not
      their death, a resurrection, or a memory of them).
    - ``state.rank_regression``: someone's rank goes down the ladder with no word that explains it.

    ``names`` maps every alias (normalised) to the subject key used in ``before``.
    """
    names = names or {}
    findings: list[StateFinding] = []
    reported: set[tuple[str, str]] = set()
    for claim in new:
        key = names.get(norm(claim.subject), norm(claim.subject))
        known = before.get(key, {})
        predicate = canonical_predicate(claim.predicate)
        status = known.get("tình trạng")
        if status is not None and is_dead(status.value) and (key, "dead") not in reported:
            text = f"{claim.value} {claim.quote}"
            revived = bool(_NOT_DEAD.search(norm(text)))
            remembered = bool(_AFTERLIFE.search(norm(text)))
            still_dead = predicate == "tình trạng" and is_dead(claim.value)
            if not (revived or remembered or still_dead):
                reported.add((key, "dead"))
                findings.append(
                    StateFinding(
                        "state.dead_active",
                        f"{claim.subject} đã chết từ chương {status.chapter} nhưng chương này "
                        f"ghi: {predicate} {claim.value}.",
                    )
                )
        rank = known.get("cảnh giới")
        if predicate == "cảnh giới" and rank is not None and (key, "rank") not in reported:
            old, now = rank_of(rank.value, ladder), rank_of(claim.value, ladder)
            fallen = re.search(
                r"(?<!\w)(rớt|tụt|mất|phế|giảm|suy|bị phong ấn|ẩn giấu|che giấu)",
                norm(f"{claim.value} {claim.quote}"),
            )
            if old is not None and now is not None and now < old and not fallen:
                reported.add((key, "rank"))
                findings.append(
                    StateFinding(
                        "state.rank_regression",
                        f"{claim.subject}: {ladder[old]} (chương {rank.chapter}) nay là "
                        f"{ladder[now]} mà không có lý do.",
                    )
                )
    return findings
