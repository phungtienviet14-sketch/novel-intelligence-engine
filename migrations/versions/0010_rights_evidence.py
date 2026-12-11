"""where the proof of a licence or written permission is kept

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable: grants recorded before this stay as they are.
    op.add_column("rights_grants", sa.Column("evidence_ref", sa.String(1000)))


def downgrade() -> None:
    op.drop_column("rights_grants", "evidence_ref")
