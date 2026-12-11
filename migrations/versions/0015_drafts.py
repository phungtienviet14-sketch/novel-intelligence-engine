"""the draft a decision is made on, what was found in it, and who decided

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_NOW = sa.func.now()
_NEW_UUID = sa.text("gen_random_uuid()")


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), server_default=_NEW_UUID, primary_key=True)


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False)


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_{table}_{column}_{target}"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "drafts",
        _id(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False),
        sa.Column("draft_sha256", sa.String(64), nullable=False),
        sa.Column("delta_sha256", sa.String(64), nullable=False),
        sa.Column("release_id", sa.String(64)),
        _created(),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        _fk("drafts", "project_id", "writing_projects"),
        sa.CheckConstraint(
            "status IN ('REVIEWING','HUMAN_REVIEW','ACCEPTED','REJECTED','SUPERSEDED')",
            name=op.f("ck_drafts_status_valid"),
        ),
    )
    op.create_index(
        "uq_drafts_one_open",
        "drafts",
        ["project_id", "chapter_number"],
        unique=True,
        postgresql_where=sa.text("status IN ('REVIEWING','HUMAN_REVIEW')"),
    )
    op.create_table(
        "findings",
        _id(),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("detail", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(24), server_default="OPEN", nullable=False),
        sa.Column("reason", sa.String(300)),
        _created(),
        _fk("findings", "draft_id", "drafts"),
        sa.CheckConstraint(
            "severity IN ('BLOCKER','WARNING')", name=op.f("ck_findings_severity_valid")
        ),
        sa.CheckConstraint(
            "status IN ('OPEN','DISMISSED_BY_USER')", name=op.f("ck_findings_status_valid")
        ),
        # A review that never happened cannot be waved through; only running it again clears it.
        sa.CheckConstraint(
            "status = 'OPEN' OR code NOT IN "
            "('judge_failed','review.unavailable','review.schema_invalid')",
            name=op.f("ck_findings_not_dismissable"),
        ),
    )
    op.create_index("ix_findings_draft_id", "findings", ["draft_id"])
    op.create_table(
        "approvals",
        _id(),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("draft_sha256", sa.String(64), nullable=False),
        sa.Column("delta_sha256", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(80), nullable=False),
        _created(),
        _fk("approvals", "draft_id", "drafts"),
        sa.CheckConstraint(
            "decision IN ('APPROVE','REJECT')", name=op.f("ck_approvals_decision_valid")
        ),
    )
    op.add_column("canon_commits", sa.Column("draft_id", sa.Uuid()))
    op.create_foreign_key(
        op.f("fk_canon_commits_draft_id_drafts"),
        "canon_commits",
        "drafts",
        ["draft_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "uq_canon_commits_one_per_draft",
        "canon_commits",
        ["draft_id"],
        unique=True,
        postgresql_where=sa.text("draft_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_canon_commits_one_per_draft", "canon_commits")
    op.drop_constraint(
        op.f("fk_canon_commits_draft_id_drafts"), "canon_commits", type_="foreignkey"
    )
    op.drop_column("canon_commits", "draft_id")
    op.drop_table("approvals")
    op.drop_table("findings")
    op.drop_table("drafts")
