"""harness v2: foreshadowing due dates on threads, archived stories

Revision ID: 0020
Revises: 0019
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The chapter by which an open thread should be paid off, and how much it matters (1-3).
    # NULL for every thread opened before this revision: they have no due date.
    op.add_column("canon_threads", sa.Column("due_chapter", sa.Integer(), nullable=True))
    op.add_column("canon_threads", sa.Column("importance", sa.SmallInteger(), nullable=True))
    # A story the owner put away: hidden from the default list, nothing deleted.
    op.add_column(
        "writing_projects",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("writing_projects", "archived_at")
    op.drop_column("canon_threads", "importance")
    op.drop_column("canon_threads", "due_chapter")
