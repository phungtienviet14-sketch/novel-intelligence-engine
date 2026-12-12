"""every canon change is a commit on the story's branch, saying who approved it

Revision ID: 0014
Revises: 0013

The first slice of the commit path in docs/design/04 section 8: one 'main' branch per story and
an append-only commit log. Drafts, findings and forking come later.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_NOW = sa.func.now()
_NEW_UUID = sa.text("gen_random_uuid()")


def upgrade() -> None:
    op.create_table(
        "canon_branches",
        sa.Column("id", sa.Uuid(), server_default=_NEW_UUID, primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(80), server_default="main", nullable=False),
        sa.Column("approval_policy", sa.String(16), server_default="AUTO_GATED", nullable=False),
        sa.Column("head_seq", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_canon_branches_project_id"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_canon_branches_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "kind IN ('ORIGINAL','CONTINUATION')", name=op.f("ck_canon_branches_kind_valid")
        ),
        sa.CheckConstraint(
            "approval_policy IN ('HUMAN','AUTO_GATED')",
            name=op.f("ck_canon_branches_policy_valid"),
        ),
    )
    op.create_table(
        "canon_commits",
        sa.Column("id", sa.Uuid(), server_default=_NEW_UUID, primary_key=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("parent_commit_id", sa.Uuid()),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("approval_mode", sa.String(16), nullable=False),
        sa.Column("approved_by", sa.String(80)),
        sa.Column("chapter_number", sa.Integer()),
        sa.Column("release_id", sa.String(64)),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.UniqueConstraint("branch_id", "seq", name="uq_canon_commits_branch_id"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["writing_projects.id"],
            name=op.f("fk_canon_commits_project_id_writing_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["canon_branches.id"],
            name=op.f("fk_canon_commits_branch_id_canon_branches"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "kind IN ('IMPORT','CHAPTER','CORRECTION','RETCON','DECISION')",
            name=op.f("ck_canon_commits_kind_valid"),
        ),
        sa.CheckConstraint(
            "approval_mode IN ('HUMAN','AUTO_GATED','IMPORT','LEGACY_AUTO')",
            name=op.f("ck_canon_commits_mode_valid"),
        ),
        sa.CheckConstraint(
            "approval_mode <> 'HUMAN' OR approved_by IS NOT NULL",
            name=op.f("ck_canon_commits_human_named"),
        ),
    )
    _backfill()


def _backfill() -> None:
    """One branch per story with canon: what was imported, then its chapters in order."""
    op.execute("""
        INSERT INTO canon_branches (project_id, kind)
        SELECT p.id, CASE WHEN p.source_revision_id IS NULL THEN 'ORIGINAL' ELSE 'CONTINUATION' END
        FROM writing_projects p
        WHERE EXISTS (SELECT 1 FROM chapters c WHERE c.project_id = p.id)
           OR EXISTS (SELECT 1 FROM canon_facts f WHERE f.project_id = p.id)
           OR EXISTS (SELECT 1 FROM canon_threads t WHERE t.project_id = p.id)
    """)
    op.execute("""
        INSERT INTO canon_commits
            (project_id, branch_id, seq, kind, approval_mode, content_sha256)
        SELECT b.project_id, b.id, 1, 'IMPORT', 'IMPORT',
               encode(sha256(convert_to(string_agg(s.entry, E'\\n' ORDER BY s.entry), 'UTF8')), 'hex')
        FROM canon_branches b
        JOIN (SELECT project_id, source_chapter AS chapter, fact AS entry FROM canon_facts
              UNION ALL
              SELECT project_id, opened_chapter, thread FROM canon_threads) s
          ON s.project_id = b.project_id
        WHERE b.kind = 'CONTINUATION' AND NOT EXISTS (
            SELECT 1 FROM chapters c WHERE c.project_id = s.project_id AND c.number = s.chapter)
        GROUP BY b.project_id, b.id
    """)
    op.execute("""
        INSERT INTO canon_commits
            (project_id, branch_id, seq, kind, approval_mode, approved_by, chapter_number,
             content_sha256, created_at)
        SELECT c.project_id, b.id,
               (SELECT count(*) FROM canon_commits x WHERE x.branch_id = b.id)
                   + row_number() OVER (PARTITION BY c.project_id ORDER BY c.number),
               'CHAPTER',
               CASE WHEN c.flags_json->>'accepted_by_owner' = 'true' THEN 'HUMAN'
                    ELSE 'LEGACY_AUTO' END,
               CASE WHEN c.flags_json->>'accepted_by_owner' = 'true' THEN 'owner' END,
               c.number,
               encode(sha256(convert_to(c.title || E'\\n' || c.body, 'UTF8')), 'hex'),
               c.created_at
        FROM chapters c JOIN canon_branches b ON b.project_id = c.project_id
    """)
    op.execute("""
        UPDATE canon_commits c SET parent_commit_id = p.id
        FROM canon_commits p WHERE p.branch_id = c.branch_id AND p.seq = c.seq - 1
    """)
    op.execute("""
        UPDATE canon_branches b SET head_seq =
            (SELECT coalesce(max(seq), 0) FROM canon_commits c WHERE c.branch_id = b.id)
    """)


def downgrade() -> None:
    op.drop_table("canon_commits")
    op.drop_table("canon_branches")
