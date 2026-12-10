"""Liveness and readiness endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from nie_api.dependencies import get_engine_dep, get_settings_dep
from nie_core import __version__
from nie_core.config import Settings
from nie_core.health import is_ready, overall_status, run_checks

router = APIRouter(tags=["health"])


class ComponentHealth(BaseModel):
    status: str
    detail: str = ""


class HealthResponse(BaseModel):
    status: str
    version: str
    time: datetime
    checks: dict[str, ComponentHealth]


def _build(engine: Engine, settings: Settings) -> tuple[HealthResponse, bool]:
    components = run_checks(engine, settings)
    body = HealthResponse(
        status=overall_status(components),
        version=__version__,
        time=datetime.now(UTC),
        checks={c.name: ComponentHealth(status=c.status, detail=c.detail) for c in components},
    )
    return body, is_ready(components)


@router.get("/health", response_model=HealthResponse)
def health(
    engine: Engine = Depends(get_engine_dep), settings: Settings = Depends(get_settings_dep)
) -> HealthResponse:
    """Liveness: the API process answers. Component states are reported, not enforced."""
    return _build(engine, settings)[0]


@router.get("/health/ready", response_model=HealthResponse)
def ready(
    response: Response,
    engine: Engine = Depends(get_engine_dep),
    settings: Settings = Depends(get_settings_dep),
) -> HealthResponse:
    """Readiness: PostgreSQL and Redis must be reachable."""
    body, ok = _build(engine, settings)
    if not ok:
        response.status_code = 503
    return body
