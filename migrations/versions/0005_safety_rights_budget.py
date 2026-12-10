"""P1 safety: rights grants, egress log, budget reservations, run leases, held chapters

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_PROJECT = "writing_projects.id"
_NEW_ACTIVE = "status IN ('queued', 'running', 'waiting_for_input')"
_OLD_ACTIVE = "status IN ('queued', 'running')"
_STATUSES = "'queued', 'running', 'succeeded', 'failed', 'budget_exhausted', 'cancelled'"


def _uuid_pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "rights_grants",
        _uuid_pk(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("basis", sa.String(24), nullable=False),
        sa.Column("permitted_ops", postgresql.JSONB(), nullable=False),
        sa.Column("allowed_providers", postgresql.JSONB(), nullable=False),
        sa.Column("attestation_text", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(120), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            [_PROJECT],
            name=op.f("fk_rights_grants_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "basis IN ('OWN_WORK','LICENSE','PUBLIC_DOMAIN','WRITTEN_PERMISSION',"
            "'RESEARCH_EXCEPTION')",
            name=op.f("ck_rights_grants_basis_valid"),
        ),
    )
    op.create_index("ix_rights_grants_project_id", "rights_grants", ["project_id"])
    op.create_table(
        "egress_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(120), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            [_PROJECT],
            name=op.f("fk_egress_events_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_egress_events_project_id", "egress_events", ["project_id"])
    op.create_table(
        "budget_reservations",
        _uuid_pk(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("reserved_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            [_PROJECT],
            name=op.f("fk_budget_reservations_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_budget_reservations_project_id", "budget_reservations", ["project_id"])
    op.create_table(
        "budget_account",
        sa.Column("id", sa.Integer(), autoincrement=False, primary_key=True),
        sa.Column("reserved_usd", sa.Numeric(12, 6), server_default="0", nullable=False),
    )
    op.execute("INSERT INTO budget_account (id, reserved_usd) VALUES (1, 0)")

    op.add_column(
        "writing_projects",
        sa.Column("data_class", sa.String(24), server_default="OWN_WORK", nullable=False),
    )
    op.add_column(
        "writing_projects",
        sa.Column("is_dry_run", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "writing_runs",
        sa.Column("lease_epoch", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column("writing_runs", sa.Column("held_chapter_json", postgresql.JSONB()))
    op.drop_constraint("status_valid", "writing_runs", type_="check")
    op.create_check_constraint(
        "status_valid",
        "writing_runs",
        f"status IN ({_STATUSES}, 'waiting_for_input')",
    )
    op.drop_index("uq_writing_runs_active_per_project", table_name="writing_runs")
    op.create_index(
        "uq_writing_runs_active_per_project",
        "writing_runs",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text(_NEW_ACTIVE),
    )


def downgrade() -> None:
    op.execute("UPDATE writing_runs SET status = 'failed' WHERE status = 'waiting_for_input'")
    op.drop_index("uq_writing_runs_active_per_project", table_name="writing_runs")
    op.create_index(
        "uq_writing_runs_active_per_project",
        "writing_runs",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text(_OLD_ACTIVE),
    )
    op.drop_constraint("status_valid", "writing_runs", type_="check")
    op.create_check_constraint(
        "status_valid", "writing_runs", f"status IN ({_STATUSES})"
    )
    op.drop_column("writing_runs", "held_chapter_json")
    op.drop_column("writing_runs", "lease_epoch")
    op.drop_column("writing_projects", "is_dry_run")
    op.drop_column("writing_projects", "data_class")
    op.drop_table("budget_account")
    op.drop_table("budget_reservations")
    op.drop_table("egress_events")
    op.drop_table("rights_grants")
