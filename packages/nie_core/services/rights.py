"""Write, list and revoke rights grants (used by the CLI and the API)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nie_core.db.models import RightsGrant, WritingProject
from nie_core.errors import NotFoundError, ValidationFailed

BASES = ("OWN_WORK", "LICENSE", "PUBLIC_DOMAIN", "WRITTEN_PERMISSION", "RESEARCH_EXCEPTION")


def _project(session: Session, project_id: uuid.UUID) -> WritingProject:
    project = session.get(WritingProject, project_id)
    if project is None:
        raise NotFoundError("Không tìm thấy truyện.")
    return project


def grant(
    session: Session,
    project_id: uuid.UUID,
    *,
    basis: str,
    providers: list[str],
    attestation: str,
    created_by: str,
    expires_days: int | None = None,
) -> RightsGrant:
    project = _project(session, project_id)
    if basis not in BASES:
        raise ValidationFailed(f"basis phải là một trong {', '.join(BASES)}.")
    if not providers:
        raise ValidationFailed("Phải nêu ít nhất một nhà cung cấp.")
    if len(attestation.strip()) < 10:
        raise ValidationFailed("Lời xác nhận quá ngắn.")
    continues_a_book = (
        project.source_revision_id is not None or project.data_class == "UNVERIFIED_SOURCE"
    )
    if continues_a_book and basis == "OWN_WORK":
        raise ValidationFailed(
            "Truyện viết tiếp từ sách đã nạp không thể khai là tác phẩm của chính bạn; "
            "dùng LICENSE, PUBLIC_DOMAIN, WRITTEN_PERMISSION hoặc RESEARCH_EXCEPTION."
        )
    row = RightsGrant(
        project_id=project_id,
        basis=basis,
        permitted_ops=["EXTERNAL_PROCESSING"],
        allowed_providers=sorted(set(providers)),
        attestation_text=attestation.strip(),
        created_by=created_by,
        expires_at=(datetime.now(UTC) + timedelta(days=expires_days)) if expires_days else None,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def list_grants(session: Session, project_id: uuid.UUID) -> list[RightsGrant]:
    """Every grant of the story, revoked and expired ones included, newest first."""
    _project(session, project_id)
    query = select(RightsGrant).where(RightsGrant.project_id == project_id)
    return list(session.scalars(query.order_by(RightsGrant.created_at.desc())))


def revoke(session: Session, project_id: uuid.UUID) -> int:
    _project(session, project_id)
    rows = session.scalars(
        select(RightsGrant).where(
            RightsGrant.project_id == project_id, RightsGrant.revoked_at.is_(None)
        )
    ).all()
    for r in rows:
        r.revoked_at = func.now()
    session.commit()
    return len(rows)
