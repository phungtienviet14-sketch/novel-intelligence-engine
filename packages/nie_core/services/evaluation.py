"""Blind comparisons and the measurements that can be read straight off the ledger."""

from __future__ import annotations

import random
import re
import uuid
from collections.abc import Sequence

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


def _study_rows(rated: Sequence[tuple[EvaluationPair, str]]) -> tuple[list[StudyRow], list[int]]:
    """One row per pair of arms, whichever way round the pairs were entered, and the number of
    distinct cases behind each row."""
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for pair, choice in rated:
        if choice == "TIE":
            winner = ""
        else:
            shown = (
                (pair.arm_a, pair.arm_b) if pair.first_shown == "A" else (pair.arm_b, pair.arm_a)
            )
            winner = shown[0] if choice == "FIRST" else shown[1]
        arms = (min(pair.arm_a, pair.arm_b), max(pair.arm_a, pair.arm_b))
        groups.setdefault(arms, []).append((pair.case_label, winner))
    rows: list[StudyRow] = []
    cases: list[int] = []
    for (arm_a, arm_b), judged in sorted(groups.items()):
        winners = [w for _, w in judged]
        wins, losses, ties = winners.count(arm_b), winners.count(arm_a), winners.count("")
        # one case judged several times is one cluster: its judgements are not independent
        clusters: dict[str, list[float]] = {}
        for label, w in judged:
            clusters.setdefault(label, []).append(1.0 if w == arm_b else 0.0 if w == arm_a else 0.5)
        low, high = stats.widest(
            stats.wilson(wins + 0.5 * ties, len(winners)), stats.bootstrap(list(clusters.values()))
        )
        cases.append(len(clusters))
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
    return rows, cases


def study_report(session: Session, project_id: uuid.UUID) -> StudyOut:
    get_project(session, project_id)
    rated = session.execute(
        select(EvaluationPair, EvaluationRating.choice)
        .join(EvaluationRating, EvaluationRating.pair_id == EvaluationPair.id)
        .where(EvaluationPair.project_id == project_id)
    ).all()
    waiting = int(session.scalar(select(func.count()).where(*_unrated(project_id))) or 0)
    firsts = sum(choice == "FIRST" for _, choice in rated)
    # Arm names and win counts shown while pairs are still waiting would tell the rater which
    # arm the text just picked came from: the comparison stops being blind.
    rows, cases = _study_rows(rated) if waiting == 0 else ([], [])
    small = not rows or min(cases) < SMALL_SAMPLE
    if waiting:
        note = f"Còn {waiting} cặp chưa chấm: kết quả theo từng nhóm chỉ hiện khi chấm xong, để việc chấm vẫn mù."
    elif small:
        note = f"Dưới {SMALL_SAMPLE} tình huống mỗi nhóm thì khoảng tin cậy rất rộng: chưa kết luận được gì."
    else:
        note = "Khoảng đã chọn là khoảng rộng hơn của hai cách tính."
    return StudyOut(
        rated=len(rated),
        waiting=waiting,
        first_position_share=firsts / len(rated) if rated else None,
        rows=rows,
        note=note,
    )


def _count(session: Session, *where) -> int:  # type: ignore[no-untyped-def]
    return int(session.scalar(select(func.count()).where(*where)) or 0)


def quality_report(session: Session, project_id: uuid.UUID) -> QualityOut:
    """What the ledger and the review findings already say, with no extra model calls."""
    get_project(session, project_id)
    chapters = _count(session, Chapter.project_id == project_id)
    # First pass: the first draft of each chapter. Rewrites, superseded and rejected drafts
    # are later passes and would dilute the rate.
    first: dict[int, uuid.UUID] = {}
    for draft_id, number in session.execute(
        select(Draft.id, Draft.chapter_number)
        .where(Draft.project_id == project_id)
        .order_by(Draft.created_at, Draft.id)
    ):
        first.setdefault(number, draft_id)
    drafts = len(first)
    blocked = len(
        set(
            session.scalars(
                select(Finding.draft_id).where(
                    Finding.draft_id.in_(list(first.values())), Finding.severity == "BLOCKER"
                )
            )
        )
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
            ModelInvocation.call_id,
            ModelInvocation.status,
            ModelInvocation.cost_usd,
            ModelInvocation.latency_ms,
            ModelInvocation.attempt_no,
        ).where(ModelInvocation.project_id == project_id)
    ).all()
    spent = sum(float(cost or 0) for _, _, cost, _, _ in rows)
    latencies = [float(ms) for _, status, _, ms, _ in rows if status == "OK" and ms is not None]
    # The ledger has one row per attempt. A call is retried if it needed more than one attempt;
    # a call with no settled attempt yet (RESERVED only) is still in flight and not counted.
    settled = {call for call, status, _, _, _ in rows if status != "RESERVED"}
    attempts: dict[uuid.UUID, int] = {}
    for call, _, _, _, attempt in rows:
        if call in settled:
            attempts[call] = max(attempts.get(call, 0), attempt)
    retried = sum(1 for n in attempts.values() if n > 1)
    return QualityOut(
        chapters_written=chapters,
        drafts=drafts,
        drafts_with_blocker=blocked,
        first_pass_blocker_rate=blocked / drafts if drafts else None,
        chapters_held=held,
        unsupported_claims_dropped=dropped,
        cost_per_chapter_usd=round(spent / chapters, 6) if chapters else None,
        latency_p95_ms=stats.percentile(latencies, 95),
        retry_rate=retried / len(settled) if settled else None,
        calls=len(settled),
    )
