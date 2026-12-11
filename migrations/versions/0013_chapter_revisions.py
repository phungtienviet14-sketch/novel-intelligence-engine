"""keep what a chapter said before its owner corrected it

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chapter_revisions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(300), server_default="", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "project_id",
            "chapter_number",
            "revision",
            name="uq_chapter_revisions_project_id",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_chapter_revisions_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("chapter_revisions")
