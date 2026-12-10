"""foundation: projects, sources, source revisions, worker heartbeats

Revision ID: 0001
Revises:
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "novel_projects",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("primary_language", sa.String(length=16), server_default="und", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="created", nullable=False),
        sa.Column(
            "settings_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_novel_projects")),
        sa.UniqueConstraint("slug", name=op.f("uq_novel_projects_slug")),
        sa.CheckConstraint(
            "status IN ('created', 'ingesting', 'analyzing', 'ready', 'archived')",
            name=op.f("ck_novel_projects_status_valid"),
        ),
    )

    op.create_table(
        "novel_sources",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("novel_id", sa.Uuid(), nullable=False),
        sa.Column("source_name", sa.String(length=300), nullable=False),
        sa.Column("source_type", sa.String(length=24), server_default="original", nullable=False),
        sa.Column("language", sa.String(length=16), server_default="und", nullable=False),
        sa.Column("publisher_or_origin", sa.String(length=300), nullable=True),
        sa.Column("authority_rank", sa.Integer(), server_default="100", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["novel_id"],
            ["novel_projects.id"],
            name=op.f("fk_novel_sources_novel_id_novel_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_novel_sources")),
        sa.UniqueConstraint(
            "novel_id", "source_name", name=op.f("uq_novel_sources_novel_id_source_name")
        ),
        sa.CheckConstraint(
            "source_type IN ('original', 'translation', 'alternate_edition', 'notes', "
            "'reference', 'other')",
            name=op.f("ck_novel_sources_source_type_valid"),
        ),
    )
    op.create_index(op.f("ix_novel_sources_novel_id"), "novel_sources", ["novel_id"])

    op.create_table(
        "source_revisions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("revision_label", sa.String(length=120), nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "ingestion_status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column("parser_name", sa.String(length=80), nullable=True),
        sa.Column("parser_version", sa.String(length=40), nullable=True),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["novel_sources.id"],
            name=op.f("fk_source_revisions_source_id_novel_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_revisions")),
        sa.UniqueConstraint(
            "source_id", "file_sha256", name=op.f("uq_source_revisions_source_id_file_sha256")
        ),
        sa.UniqueConstraint(
            "source_id", "revision_label", name=op.f("uq_source_revisions_source_id_revision_label")
        ),
        sa.CheckConstraint(
            "ingestion_status IN ('pending', 'running', 'completed', 'failed')",
            name=op.f("ck_source_revisions_ingestion_status_valid"),
        ),
        sa.CheckConstraint(
            "char_length(file_sha256) = 64", name=op.f("ck_source_revisions_file_sha256_len")
        ),
    )
    op.create_index(op.f("ix_source_revisions_source_id"), "source_revisions", ["source_id"])

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(length=120), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_task_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "info_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeats")
    op.drop_index(op.f("ix_source_revisions_source_id"), table_name="source_revisions")
    op.drop_table("source_revisions")
    op.drop_index(op.f("ix_novel_sources_novel_id"), table_name="novel_sources")
    op.drop_table("novel_sources")
    op.drop_table("novel_projects")
    # Extensions are shared by the whole database and are intentionally kept.
