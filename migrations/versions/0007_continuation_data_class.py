"""continuations created before 0005 are unverified sources, not the owner's own work

0005 added ``data_class`` with the default ``OWN_WORK`` and did not backfill rows that
continue an imported book, so those could still be granted as the owner's own work.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE writing_projects SET data_class = 'UNVERIFIED_SOURCE' "
        "WHERE source_revision_id IS NOT NULL"
    )
    # An OWN_WORK grant on someone else's book was never valid: stop it opening the gate.
    op.execute(
        "UPDATE rights_grants SET revoked_at = now() WHERE basis = 'OWN_WORK' "
        "AND revoked_at IS NULL AND project_id IN "
        "(SELECT id FROM writing_projects WHERE source_revision_id IS NOT NULL)"
    )


def downgrade() -> None:
    """Nothing to restore: the old values were wrong."""
