"""Blind comparisons and the measurements that can be read straight off the ledger."""

from __future__ import annotations

import random
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nie_core.db.models import (
    Chapter,
    Draft,
    EvaluationPair,
    EvaluationRating,
    Finding,
    ModelInvocation,
)
from nie_core.errors import ConflictError, NotFoundError
from nie_core.evaluation import stats
from nie_core.schemas.evaluation import (
    BlindPairOut,
    PairCreate,
    QualityOut,
    RatingIn,
    StudyOut,
    StudyRow,
)
from nie_core.services.writing import get_project

SMALL_SAMPLE = 30
_DROPPED = re.compile(r"^(\d+) ")


def _unrated(project_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        EvaluationPair.project_id == project_id,
        ~select(EvaluationRating.id).where(EvaluationRating.pair_id == EvaluationPair.id).exists(),
    )


def create_pair(session: Session, project_id: uuid.UUID, data: PairCreate) -> uuid.UUID:
    get_project(session, project_id)
    if data.arm_a == data.arm_b:
        raise ConflictError("Hai bản phải thuộc hai nhóm khác nhau.")
    pair = EvaluationPair(
        project_id=project_id,
        case_label=data.case_label,
        arm_a=data.arm_a,
        arm_b=data.arm_b,
        text_a=data.text_a,
        text_b=data.text_b,
        first_shown=random.SystemRandom().choice("AB"),
    )
    session.add(pair)
    session.commit()
    return pair.id


def next_pair(session: Session, project_id: uuid.UUID) -> BlindPairOut | None:
    get_project(session, project_id)
    pair = session.scalar(
        select(EvaluationPair)
        .where(*_unrated(project_id))
        .order_by(EvaluationPair.created_at)
        .limit(1)
    )
    if pair is None:
        return None
    a_first = pair.first_shown == "A"
    return BlindPairOut(
        id=pair.id,
        first=pair.text_a if a_first else pair.text_b,
        second=pair.text_b if a_first else pair.text_a,
    )


def rate_pair(session: Session, project_id: uuid.UUID, pair_id: uuid.UUID, data: RatingIn) -> None:
    pair = session.get(EvaluationPair, pair_id)
    if pair is None or pair.project_id != project_id:
        raise NotFoundError("Không có cặp này.")
    if session.scalar(select(EvaluationRating.id).where(EvaluationRating.pair_id == pair_id)):
        raise ConflictError("Cặp này đã được chấm.")
    session.add(EvaluationRating(pair_id=pair_id, choice=data.choice, note=data.note))
    try:
        session.commit()
    except IntegrityError:  # a double submit: the other request rated the pair first
        session.rollback()
        raise ConflictError("Cặp này đã được chấm.") from None


def study_report(session: Session, project_id: uuid.UUID) -> StudyOut:
    get_project(session, project_id)
    rated = session.execute(
        select(EvaluationPair, EvaluationRating.choice)
        .join(EvaluationRating, EvaluationRating.pair_id == EvaluationPair.id)
        .where(EvaluationPair.project_id == project_id)
    ).all()
    waiting = session.scalar(select(func.count()).where(*_unrated(project_id)))
    groups: dict[tuple[str, str], list[str]] = {}
    firsts = 0
    for pair, choice in rated:
        firsts += choice == "FIRST"
        if choice == "TIE":
            winner = ""
        else:
            shown = (
                (pair.arm_a, pair.arm_b) if pair.first_shown == "A" else (pair.arm_b, pair.arm_a)
            )
            winner = shown[0] if choice == "FIRST" else shown[1]
        groups.setdefault((pair.arm_a, pair.arm_b), []).append(winner)
    rows = []
    for (arm_a, arm_b), winners in sorted(groups.items()):
        wins, losses, ties = winners.count(arm_b), winners.count(arm_a), winners.count("")
        n = len(winners)
        # one reader, one verdict per case: each case is its own cluster
        scores = [[1.0 if w == arm_b else 0.0 if w == arm_a else 0.5] for w in winners]
        low, high = stats.widest(stats.wilson(wins + 0.5 * ties, n), stats.bootstrap(scores))
        rows.append(
            StudyRow(
                arm=arm_b,
                against=arm_a,
                wins=wins,
                losses=losses,
                ties=ties,
                win_rate=stats.win_rate(wins, losses, ties),
                low=round(low, 3),
                high=round(high, 3),
            )
        )
    small = not rows or any(r.wins + r.losses + r.ties < SMALL_SAMPLE for r in rows)
    return StudyOut(
        rated=len(rated),
        waiting=int(waiting or 0),
        first_position_share=firsts / len(rated) if rated else None,
        rows=rows,
        note=(
            f"Dưới {SMALL_SAMPLE} lượt chấm mỗi nhóm thì khoảng tin cậy rất rộng: chưa kết luận được gì."
            if small
            else "Khoảng đã chọn là khoảng rộng hơn của hai cách tính."
        ),
    )


def _count(session: Session, *where) -> int:  # type: ignore[no-untyped-def]
    return int(session.scalar(select(func.count()).where(*where)) or 0)


def quality_report(session: Session, project_id: uuid.UUID) -> QualityOut:
    """What the ledger and the review findings already say, with no extra model calls."""
    get_project(session, project_id)
    chapters = _count(session, Chapter.project_id == project_id)
    drafts = _count(session, Draft.project_id == project_id)
    blocked = int(
        session.scalar(
            select(func.count(func.distinct(Finding.draft_id)))
            .join(Draft, Draft.id == Finding.draft_id)
            .where(Draft.project_id == project_id, Finding.severity == "BLOCKER")
        )
        or 0
    )
    held = _count(session, Draft.project_id == project_id, Draft.status == "HUMAN_REVIEW")
    dropped = 0
    for (detail,) in session.execute(
        select(Finding.detail)
        .join(Draft, Draft.id == Finding.draft_id)
        .where(Draft.project_id == project_id, Finding.code == "evidence.missing")
    ):
        found = _DROPPED.match(detail or "")
        dropped += int(found.group(1)) if found else 0
    rows = session.execute(
        select(
            ModelInvocation.status,
            ModelInvocation.cost_usd,
            ModelInvocation.latency_ms,
            ModelInvocation.attempt_no,
        ).where(ModelInvocation.project_id == project_id)
    ).all()
    spent = sum(float(cost or 0) for _, cost, _, _ in rows)
    latencies = [float(ms) for status, _, ms, _ in rows if status == "OK" and ms is not None]
    retried = sum(
        1 for status, _, _, attempt in rows if attempt > 1 or status in ("ERROR", "OUTCOME_UNKNOWN")
    )
    return QualityOut(
        chapters_written=chapters,
        drafts=drafts,
        drafts_with_blocker=blocked,
        first_pass_blocker_rate=blocked / drafts if drafts else None,
        chapters_held=held,
        unsupported_claims_dropped=dropped,
        cost_per_chapter_usd=round(spent / chapters, 6) if chapters else None,
        latency_p95_ms=stats.percentile(latencies, 95),
        retry_rate=retried / len(rows) if rows else None,
        calls=len(rows),
    )
