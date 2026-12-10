"""writing projects: canon, drafts, runs, cost ledger

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _pk_uuid() -> sa.Column:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _ts(name: str = "created_at") -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _project_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["project_id"],
        ["writing_projects.id"],
        name=op.f(f"fk_{table}_project_id_writing_projects"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "writing_projects",
        _pk_uuid(),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("genre", sa.String(length=40), server_default="tien_hiep", nullable=False),
        sa.Column("language", sa.String(length=16), server_default="vi", nullable=False),
        sa.Column(
            "brief_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("bible_md", sa.Text(), nullable=True),
        sa.Column("chosen_premise_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="created", nullable=False),
        sa.Column("budget_usd", sa.Numeric(10, 4), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_writing_projects")),
        sa.UniqueConstraint("slug", name=op.f("uq_writing_projects_slug")),
        sa.CheckConstraint(
            "status IN ('created', 'active', 'idle', 'budget_exhausted', 'failed')",
            name=op.f("ck_writing_projects_status_valid"),
        ),
    )

    op.create_table(
        "llm_usage",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("purpose", sa.String(length=40), server_default="", nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("usd", sa.Numeric(12, 6), nullable=False),
        _ts(),
        _project_fk("llm_usage"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_usage")),
    )
    op.create_index(op.f("ix_llm_usage_project_id"), "llm_usage", ["project_id"])

    op.create_table(
        "chapter_plans",
        _pk_uuid(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("purpose", sa.Text(), server_default="", nullable=False),
        sa.Column("scenes_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ending_hook", sa.Text(), server_default="", nullable=False),
        sa.Column("state_change", sa.Text(), server_default="", nullable=False),
        _ts(),
        _project_fk("chapter_plans"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chapter_plans")),
        sa.UniqueConstraint(
            "project_id", "number", name=op.f("uq_chapter_plans_project_id_number")
        ),
    )

    op.create_table(
        "scene_drafts",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        sa.Column("scene_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        _ts(),
        _project_fk("scene_drafts"),
        sa.PrimaryKeyConstraint(
            "project_id", "chapter_number", "scene_index", name=op.f("pk_scene_drafts")
        ),
    )

    op.create_table(
        "chapters",
        _pk_uuid(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "flags_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        _ts(),
        _project_fk("chapters"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chapters")),
        sa.UniqueConstraint("project_id", "number", name=op.f("uq_chapters_project_id_number")),
    )

    op.create_table(
        "canon_facts",
        _pk_uuid(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("fact", sa.Text(), nullable=False),
        sa.Column("source_chapter", sa.Integer(), nullable=False),
        _ts(),
        _project_fk("canon_facts"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_canon_facts")),
    )
    op.create_index(op.f("ix_canon_facts_project_id"), "canon_facts", ["project_id"])

    op.create_table(
        "canon_threads",
        _pk_uuid(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("thread", sa.Text(), nullable=False),
        sa.Column("opened_chapter", sa.Integer(), nullable=False),
        sa.Column("closed_chapter", sa.Integer(), nullable=True),
        _ts(),
        _project_fk("canon_threads"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_canon_threads")),
    )
    op.create_index(op.f("ix_canon_threads_project_id"), "canon_threads", ["project_id"])

    op.create_table(
        "decision_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        _ts(),
        _project_fk("decision_log"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decision_log")),
    )
    op.create_index(op.f("ix_decision_log_project_id"), "decision_log", ["project_id"])

    op.create_table(
        "writing_runs",
        _pk_uuid(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("target_chapters", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="queued", nullable=False),
        sa.Column(
            "cancel_requested", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("worker_id", sa.String(length=120), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        _ts(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        _project_fk("writing_runs"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_writing_runs")),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'budget_exhausted', "
            "'cancelled')",
            name=op.f("ck_writing_runs_status_valid"),
        ),
    )
    op.create_index(op.f("ix_writing_runs_project_id"), "writing_runs", ["project_id"])
    op.create_index(
        "uq_writing_runs_active_per_project",
        "writing_runs",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("uq_writing_runs_active_per_project", table_name="writing_runs")
    op.drop_index(op.f("ix_writing_runs_project_id"), table_name="writing_runs")
    op.drop_table("writing_runs")
    op.drop_index(op.f("ix_decision_log_project_id"), table_name="decision_log")
    op.drop_table("decision_log")
    op.drop_index(op.f("ix_canon_threads_project_id"), table_name="canon_threads")
    op.drop_table("canon_threads")
    op.drop_index(op.f("ix_canon_facts_project_id"), table_name="canon_facts")
    op.drop_table("canon_facts")
    op.drop_table("chapters")
    op.drop_table("scene_drafts")
    op.drop_table("chapter_plans")
    op.drop_index(op.f("ix_llm_usage_project_id"), table_name="llm_usage")
    op.drop_table("llm_usage")
    op.drop_table("writing_projects")
