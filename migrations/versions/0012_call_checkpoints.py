"""answers of an unfinished chapter, so a restart does not pay for them again

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "call_checkpoints",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        # the same prompt is asked more than once on purpose (two drafts, a repair)
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("response_sha256", sa.String(64), nullable=False),
        sa.Column("finish_reason", sa.String(40), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint(
            "project_id",
            "chapter_number",
            "request_sha256",
            "ordinal",
            name=op.f("pk_call_checkpoints"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_call_checkpoints_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("call_checkpoints")
