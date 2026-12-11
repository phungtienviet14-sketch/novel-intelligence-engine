"""Rights gate: content leaves the machine only under an active, matching grant.

Default-deny. Every decision is written to ``egress_events``. The check runs before *each*
attempt of a provider call, so a grant revoked between two retries stops the next one.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from nie_core.db.models import EgressEvent, RightsGrant
from nie_core.llm.types import LlmFatalError

EXTERNAL_OP = "EXTERNAL_PROCESSING"


class RightsDenied(LlmFatalError):
    """No active grant allows sending this project's content to the provider."""


def has_active_grant(session: Session, project_id: uuid.UUID, provider: str) -> bool:
    rows = session.scalars(
        select(RightsGrant).where(
            RightsGrant.project_id == project_id,
            RightsGrant.revoked_at.is_(None),
            or_(RightsGrant.expires_at.is_(None), RightsGrant.expires_at > func.now()),
        )
    )
    return any(
        EXTERNAL_OP in (g.permitted_ops or []) and provider in (g.allowed_providers or [])
        for g in rows
    )


def check_egress(
    sf: sessionmaker[Session], project_id: uuid.UUID, provider: str, model: str
) -> int:
    """Log the decision and return its id, or raise RightsDenied."""
    with sf() as session:
        allowed = has_active_grant(session, project_id, provider)
        event = EgressEvent(
            project_id=project_id,
            provider=provider[:40],
            model=model[:80],
            decision="ALLOW" if allowed else "DENY",
            reason="active grant" if allowed else "no active grant for provider",
        )
        session.add(event)
        session.commit()
        event_id = event.id
    if not allowed:
        raise RightsDenied(
            f"Chưa có quyền gửi nội dung truyện này tới '{provider}'. Ghi quyền bằng: "
            "python -m nie_core.rights_cli grant ... (xem README)."
        )
    return event_id
