"""The story outline: volumes made of arcs, each a run of chapters. Pure functions."""

from __future__ import annotations

from typing import Any

DEFAULT_TARGET_CHAPTERS = 300
MAX_VOLUMES = 20
MAX_ARCS = 12  # per volume


def _text(value: Any, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit]


def normalize_outline(data: dict[str, Any], target: int) -> dict[str, Any] | None:
    """Volumes and arcs with chapter ranges filled in, or None when nothing usable came back.

    The model's chapter counts are kept where they are sane; the ranges always run on from
    chapter 1 without gaps. Chapters past the last arc belong to no arc (the story ran longer).
    """
    raw = data.get("volumes")
    if not isinstance(raw, list):
        return None
    volumes: list[dict[str, Any]] = []
    cursor = 1
    for v_index, volume in enumerate(raw[:MAX_VOLUMES]):
        if not isinstance(volume, dict):
            continue
        arcs: list[dict[str, Any]] = []
        for arc in (volume.get("arcs") or [])[:MAX_ARCS]:
            if not isinstance(arc, dict):
                continue
            try:
                length = int(arc.get("chapters") or 0)
            except (TypeError, ValueError):
                length = 0
            length = min(max(length, 3), 120) if length else 20
            arcs.append(
                {
                    "title": _text(arc.get("title"), 200) or f"Arc {len(arcs) + 1}",
                    "first": cursor,
                    "last": cursor + length - 1,
                    "goal": _text(arc.get("goal")),
                    "climax": _text(arc.get("climax")),
                    "change": _text(arc.get("change")),
                }
            )
            cursor += length
        if not arcs:
            continue
        try:
            stage = int(volume.get("stage") or 0)
        except (TypeError, ValueError):
            stage = 0
        volumes.append(
            {
                "title": _text(volume.get("title"), 200) or f"Tập {v_index + 1}",
                "stage": stage,
                "goal": _text(volume.get("goal")),
                "arcs": arcs,
            }
        )
    if not volumes:
        return None
    return {"target_chapters": target, "volumes": volumes}


def position_for(outline: dict[str, Any] | None, chapter: int) -> str:
    """Where ``chapter`` sits in the outline, in a few lines for the plan prompt."""
    if not outline:
        return ""
    volumes = outline.get("volumes") or []
    for v_index, volume in enumerate(volumes):
        arcs = volume.get("arcs") or []
        for a_index, arc in enumerate(arcs):
            if arc["first"] <= chapter <= arc["last"]:
                left = arc["last"] - chapter
                nxt = arcs[a_index + 1] if a_index + 1 < len(arcs) else None
                lines = [
                    f"Tập {v_index + 1} «{volume['title']}» (giai đoạn xương sống "
                    f"{volume.get('stage') or '?'}): {volume.get('goal', '')}",
                    f"Arc {v_index + 1}.{a_index + 1} «{arc['title']}», chương {arc['first']}-"
                    f"{arc['last']} (còn {left} chương sau chương này): mục tiêu: {arc['goal']}; "
                    f"cao trào: {arc['climax']}; thay đổi: {arc['change']}",
                ]
                if left < 5:
                    lines.append("Arc sắp kết thúc: dồn tới cao trào và thay đổi của arc.")
                if nxt is not None:
                    lines.append(f"Arc tiếp theo: «{nxt['title']}»: {nxt['goal']}")
                return "\n".join(lines)
    last = volumes[-1]["arcs"][-1]["last"] if volumes and volumes[-1].get("arcs") else 0
    if chapter > last:
        return (
            f"Đã đi hết dàn ý (chương {last}). Viết tiếp hợp lý, mở một mạch lớn mới hoặc chuẩn bị "
            "kết thúc theo bible."
        )
    return ""
