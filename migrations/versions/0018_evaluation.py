"""blind comparisons: two texts, the position they were shown in, and the owner's choice

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_pairs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("case_label", sa.String(120), nullable=False),
        sa.Column("arm_a", sa.String(60), nullable=False),
        sa.Column("arm_b", sa.String(60), nullable=False),
        sa.Column("text_a", sa.Text(), nullable=False),
        sa.Column("text_b", sa.Text(), nullable=False),
        # Which text the reader sees first; decided when the pair is made, never shown to them.
        sa.Column("first_shown", sa.String(1), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_evaluation_pairs_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("first_shown IN ('A','B')", name=op.f("ck_evaluation_pairs_side")),
        sa.CheckConstraint("arm_a <> arm_b", name=op.f("ck_evaluation_pairs_two_arms")),
    )
    op.create_index("ix_evaluation_pairs_project_id", "evaluation_pairs", ["project_id"])
    op.create_table(
        "evaluation_ratings",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("pair_id", sa.Uuid(), nullable=False),
        sa.Column("choice", sa.String(8), nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["pair_id"],
            ["evaluation_pairs.id"],
            name=op.f("fk_evaluation_ratings_pair_id_evaluation_pairs"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("pair_id", name="uq_evaluation_ratings_pair_id"),
        sa.CheckConstraint(
            "choice IN ('FIRST','SECOND','TIE')", name=op.f("ck_evaluation_ratings_choice")
        ),
    )


def downgrade() -> None:
    op.drop_table("evaluation_ratings")
    op.drop_table("evaluation_pairs")
