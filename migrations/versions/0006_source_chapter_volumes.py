"""source chapters remember their volume and the number printed in the heading

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "source_chapters",
        sa.Column("volume_index", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("source_chapters", sa.Column("source_number", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("source_chapters", "source_number")
    op.drop_column("source_chapters", "volume_index")
