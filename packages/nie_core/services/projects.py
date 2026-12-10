"""Project use cases. Each public function is one unit of work and commits itself."""

from __future__ import annotations

import re
import unicodedata
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nie_core.db.models import NovelProject
from nie_core.domain.enums import ProjectStatus
from nie_core.errors import ConflictError, NotFoundError
from nie_core.schemas.projects import ProjectCreate, ProjectUpdate

_MAX_SLUG = 60


def slugify(text: str) -> str:
    """ASCII slug. Returns an empty string when nothing usable remains (e.g. pure CJK)."""
    text = text.replace("đ", "d").replace("Đ", "D")
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:_MAX_SLUG].strip("-")


def _slug_taken(session: Session, slug: str) -> bool:
    return (session.scalar(select(func.count()).where(NovelProject.slug == slug)) or 0) > 0


def _free_slug(session: Session, base: str) -> str:
    slug = base
    for _ in range(8):
        if not _slug_taken(session, slug):
            return slug
        slug = f"{base[: _MAX_SLUG - 5].strip('-')}-{uuid.uuid4().hex[:4]}"
    return f"project-{uuid.uuid4().hex[:12]}"


def create_project(session: Session, data: ProjectCreate) -> NovelProject:
    if data.slug is not None:
        slug = data.slug
    else:
        slug = _free_slug(session, slugify(data.title) or f"project-{uuid.uuid4().hex[:8]}")
    project = NovelProject(
        slug=slug,
        title=data.title,
        description=data.description,
        primary_language=data.primary_language,
        settings_json=data.settings.model_dump(mode="json"),
    )
    session.add(project)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(f"A project with slug '{slug}' already exists.") from exc
    session.refresh(project)
    session.commit()
    return project


def get_project(session: Session, project_id: uuid.UUID) -> NovelProject:
    project = session.get(NovelProject, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    return project


def list_projects(
    session: Session, *, include_archived: bool = False, limit: int = 50, offset: int = 0
) -> tuple[list[NovelProject], int]:
    stmt = select(NovelProject)
    count_stmt = select(func.count()).select_from(NovelProject)
    if not include_archived:
        stmt = stmt.where(NovelProject.status != ProjectStatus.ARCHIVED.value)
        count_stmt = count_stmt.where(NovelProject.status != ProjectStatus.ARCHIVED.value)
    total = session.scalar(count_stmt) or 0
    items = session.scalars(
        stmt.order_by(NovelProject.created_at.desc(), NovelProject.id).limit(limit).offset(offset)
    ).all()
    return list(items), total


def update_project(session: Session, project_id: uuid.UUID, data: ProjectUpdate) -> NovelProject:
    project = get_project(session, project_id)
    changes = data.model_dump(exclude_unset=True, mode="json")
    if "settings" in changes:
        project.settings_json = changes.pop("settings") or project.settings_json
    for field, value in changes.items():
        if value is not None:
            setattr(project, field, value)
    session.flush()
    session.refresh(project)
    session.commit()
    return project
