"""held_chapter_json: turn the JSON null that clearing it used to store into SQL NULL

Revision ID: 0019
Revises: 0018
"""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Resuming a held run wrote the JSON value null, which "IS NULL" does not match: a run
    # parked for rights could then never be started again.
    op.execute(
        "UPDATE writing_runs SET held_chapter_json = NULL "
        "WHERE jsonb_typeof(held_chapter_json) = 'null'"
    )


def downgrade() -> None:
    # Irreversible and harmless: SQL NULL means the same as the JSON null it replaced, and
    # the code before this revision reads both as "nothing held".
    pass
