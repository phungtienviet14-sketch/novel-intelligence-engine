"""Blind comparisons and quality numbers for one story."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from nie_api.dependencies import get_session, require_json, require_same_origin_for_writes
from nie_core.schemas.evaluation import (
    BlindPairOut,
    PairCreate,
    QualityOut,
    RatingIn,
    StudyOut,
)
from nie_core.services import evaluation as service

router = APIRouter(
    prefix="/writing/projects/{project_id}",
    tags=["evaluation"],
    dependencies=[Depends(require_same_origin_for_writes)],
)


@router.post(
    "/study/pairs",
    status_code=201,
    dependencies=[Depends(require_json)],
)
def create_pair(
    project_id: uuid.UUID, body: PairCreate, session: Session = Depends(get_session)
) -> dict[str, uuid.UUID]:
    return {"id": service.create_pair(session, project_id, body)}


@router.get("/study/next", response_model=BlindPairOut | None)
def next_pair(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> BlindPairOut | None:
    return service.next_pair(session, project_id)


@router.post(
    "/study/pairs/{pair_id}/rating",
    status_code=204,
    dependencies=[Depends(require_json)],
)
def rate_pair(
    project_id: uuid.UUID,
    pair_id: uuid.UUID,
    body: RatingIn,
    session: Session = Depends(get_session),
) -> Response:
    service.rate_pair(session, project_id, pair_id, body)
    return Response(status_code=204)


@router.get("/study/report", response_model=StudyOut)
def study_report(project_id: uuid.UUID, session: Session = Depends(get_session)) -> StudyOut:
    return service.study_report(session, project_id)


@router.get("/quality", response_model=QualityOut)
def quality_report(project_id: uuid.UUID, session: Session = Depends(get_session)) -> QualityOut:
    return service.quality_report(session, project_id)
