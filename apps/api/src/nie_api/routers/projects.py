"""Analysis project endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from nie_api.dependencies import get_session, require_json, require_same_origin_for_writes
from nie_core.schemas.projects import ProjectCreate, ProjectList, ProjectRead, ProjectUpdate
from nie_core.services import projects as service

router = APIRouter(
    prefix="/projects", tags=["projects"], dependencies=[Depends(require_same_origin_for_writes)]
)


@router.post("", response_model=ProjectRead, status_code=201, dependencies=[Depends(require_json)])
def create_project(body: ProjectCreate, session: Session = Depends(get_session)) -> ProjectRead:
    return ProjectRead.model_validate(service.create_project(session, body))


@router.get("", response_model=ProjectList)
def list_projects(
    include_archived: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> ProjectList:
    items, total = service.list_projects(
        session, include_archived=include_archived, limit=limit, offset=offset
    )
    return ProjectList(
        items=[ProjectRead.model_validate(p) for p in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: uuid.UUID, session: Session = Depends(get_session)) -> ProjectRead:
    return ProjectRead.model_validate(service.get_project(session, project_id))


@router.patch("/{project_id}", response_model=ProjectRead, dependencies=[Depends(require_json)])
def update_project(
    project_id: uuid.UUID, body: ProjectUpdate, session: Session = Depends(get_session)
) -> ProjectRead:
    return ProjectRead.model_validate(service.update_project(session, project_id, body))
