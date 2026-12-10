"""A story without its own budget follows NIE_LLM_BUDGET_USD (NULL budget_usd).

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "writing_projects", "budget_usd", existing_type=sa.Numeric(10, 4), nullable=True
    )


def downgrade() -> None:
    op.execute("UPDATE writing_projects SET budget_usd = 5 WHERE budget_usd IS NULL")
    op.alter_column(
        "writing_projects", "budget_usd", existing_type=sa.Numeric(10, 4), nullable=False
    )
