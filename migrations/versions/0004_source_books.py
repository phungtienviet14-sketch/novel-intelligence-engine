"""source books: chapters, study notes, and continuation projects

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _revision_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["revision_id"],
        ["source_revisions.id"],
        name=op.f(f"fk_{table}_revision_id_source_revisions"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "source_chapters",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("volume", sa.String(length=300), server_default="", nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        _revision_fk("source_chapters"),
        sa.PrimaryKeyConstraint("revision_id", "number", name=op.f("pk_source_chapters")),
    )
    op.create_table(
        "source_notes",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("first_chapter", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("last_chapter", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("data_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _revision_fk("source_notes"),
        sa.PrimaryKeyConstraint(
            "revision_id",
            "level",
            "first_chapter",
            "last_chapter",
            "model",
            name=op.f("pk_source_notes"),
        ),
    )
    op.add_column("writing_projects", sa.Column("source_revision_id", sa.Uuid(), nullable=True))
    op.add_column(
        "writing_projects",
        sa.Column("first_chapter", sa.Integer(), server_default="1", nullable=False),
    )
    op.create_foreign_key(
        op.f("fk_writing_projects_source_revision_id_source_revisions"),
        "writing_projects",
        "source_revisions",
        ["source_revision_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_writing_projects_source_revision_id_source_revisions"),
        "writing_projects",
        type_="foreignkey",
    )
    op.drop_column("writing_projects", "first_chapter")
    op.drop_column("writing_projects", "source_revision_id")
    op.drop_table("source_notes")
    op.drop_table("source_chapters")
