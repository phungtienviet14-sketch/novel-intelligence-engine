"""releases: what produced each model call

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_RELEASE = "harness_releases.release_id"


def upgrade() -> None:
    op.create_table(
        "harness_releases",
        sa.Column("release_id", sa.String(64), primary_key=True),
        sa.Column("manifest_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "release_channels",
        sa.Column("channel", sa.String(16), primary_key=True),
        sa.Column("release_id", sa.String(64), nullable=False),
        sa.Column("previous_release_id", sa.String(64)),
        sa.Column(
            "moved_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("channel IN ('stable')", name="channel_valid"),
        sa.ForeignKeyConstraint(
            ["release_id"],
            [_RELEASE],
            name=op.f("fk_release_channels_release_id_harness_releases"),
        ),
    )
    op.add_column("writing_runs", sa.Column("release_id", sa.String(64)))
    for table in ("writing_runs", "model_invocations"):
        op.create_foreign_key(
            op.f(f"fk_{table}_release_id_harness_releases"),
            table,
            "harness_releases",
            ["release_id"],
            ["release_id"],
        )


def downgrade() -> None:
    for table in ("model_invocations", "writing_runs"):
        op.drop_constraint(
            op.f(f"fk_{table}_release_id_harness_releases"), table, type_="foreignkey"
        )
    op.drop_column("writing_runs", "release_id")
    op.drop_table("release_channels")
    op.drop_table("harness_releases")
