"""Writing Project endpoints: create, run, monitor and read."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from nie_api.dependencies import get_session, get_settings_dep
from nie_core.config import Settings
from nie_core.schemas.writing import (
    BibleOut,
    ChapterItem,
    ChapterOut,
    DecisionOut,
    HeldDecision,
    ProjectOut,
    RunCreate,
    RunOut,
    UsageOut,
    WritingProjectCreate,
)
from nie_core.services import writing as service

router = APIRouter(prefix="/writing", tags=["writing"])


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(
    body: WritingProjectCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.create_project(session, settings, body)


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)
) -> list[ProjectOut]:
    return service.list_projects(session, settings.llm_budget_usd)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> ProjectOut:
    return service.project_overview(session, project_id, settings.llm_budget_usd)


@router.post("/projects/{project_id}/runs", response_model=RunOut, status_code=201)
def start_run(
    project_id: uuid.UUID, body: RunCreate, session: Session = Depends(get_session)
) -> RunOut:
    return service.start_run(session, project_id, body.chapters)


@router.post("/projects/{project_id}/runs/cancel", response_model=RunOut)
def cancel_run(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> RunOut:
    return service.cancel_run(session, project_id, stale_seconds=settings.run_stale_seconds)


@router.post("/projects/{project_id}/runs/held", response_model=RunOut)
def resolve_held(
    project_id: uuid.UUID, body: HeldDecision, session: Session = Depends(get_session)
) -> RunOut:
    return service.resolve_held(session, project_id, body.action)


@router.delete("/projects/{project_id}/chapters/{number}", status_code=204)
def reject_chapter(
    project_id: uuid.UUID,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> None:
    service.reject_chapter(session, project_id, number)


@router.get("/projects/{project_id}/chapters", response_model=list[ChapterItem])
def list_chapters(
    project_id: uuid.UUID, session: Session = Depends(get_session)
) -> list[ChapterItem]:
    return service.list_chapters(session, project_id)


@router.get("/projects/{project_id}/chapters/{number}", response_model=ChapterOut)
def get_chapter(
    project_id: uuid.UUID,
    number: int = Path(ge=1, le=100_000),
    session: Session = Depends(get_session),
) -> ChapterOut:
    return service.get_chapter(session, project_id, number)


@router.get("/projects/{project_id}/decisions", response_model=list[DecisionOut])
def list_decisions(
    project_id: uuid.UUID,
    limit: int = Query(100, ge=1, le=500),
    session: Session = Depends(get_session),
) -> list[DecisionOut]:
    return service.list_decisions(session, project_id, limit)


@router.get("/projects/{project_id}/usage", response_model=UsageOut)
def get_usage(
    project_id: uuid.UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> UsageOut:
    return service.usage(session, project_id, settings.llm_budget_usd)


@router.get("/projects/{project_id}/bible", response_model=BibleOut)
def get_bible(project_id: uuid.UUID, session: Session = Depends(get_session)) -> BibleOut:
    return service.bible(session, project_id)
