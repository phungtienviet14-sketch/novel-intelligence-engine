"""people, places and things, what the story says about them, and the quote that says it

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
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


def _owned(table: str) -> list[sa.schema.SchemaItem]:
    return [
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("added_commit_id", sa.Uuid(), nullable=False),
        _created(),
        _fk(table, "project_id", "writing_projects"),
        _fk(table, "added_commit_id", "canon_commits"),
    ]


def upgrade() -> None:
    op.create_table(
        "entities",
        _id(),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        *_owned("entities"),
        sa.CheckConstraint(
            "type IN ('CHARACTER','LOCATION','FACTION','ARTIFACT','CONCEPT','RULE')",
            name=op.f("ck_entities_type_valid"),
        ),
    )
    op.create_index("ix_entities_project_id", "entities", ["project_id"])
    op.create_table(
        "entity_aliases",
        _id(),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("alias", sa.String(120), nullable=False),
        sa.Column("alias_norm", sa.String(160), nullable=False),
        sa.Column("is_display", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_owned("entity_aliases"),
        _fk("entity_aliases", "entity_id", "entities"),
    )
    op.create_index("ix_entity_aliases_project_id", "entity_aliases", ["project_id", "alias_norm"])
    op.create_table(
        "entity_merges",
        _id(),
        sa.Column("from_id", sa.Uuid(), nullable=False),
        sa.Column("into_id", sa.Uuid(), nullable=False),
        *_owned("entity_merges"),
        _fk("entity_merges", "from_id", "entities"),
        _fk("entity_merges", "into_id", "entities"),
        sa.UniqueConstraint("from_id", name="uq_entity_merges_from_id"),
        sa.CheckConstraint("from_id <> into_id", name=op.f("ck_entity_merges_two_entities")),
    )
    op.create_table(
        "assertions",
        _id(),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("predicate", sa.String(80), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        sa.Column("retracted_commit_id", sa.Uuid()),
        *_owned("assertions"),
        _fk("assertions", "entity_id", "entities"),
        _fk("assertions", "retracted_commit_id", "canon_commits"),
    )
    op.create_index("ix_assertions_project_id", "assertions", ["project_id", "chapter_number"])
    op.create_table(
        "evidence_refs",
        _id(),
        sa.Column("assertion_id", sa.Uuid(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        _created(),
        _fk("evidence_refs", "assertion_id", "assertions"),
    )
    op.create_index("ix_evidence_refs_assertion_id", "evidence_refs", ["assertion_id"])


def downgrade() -> None:
    for table in ("evidence_refs", "assertions", "entity_merges", "entity_aliases", "entities"):
        op.drop_table(table)
