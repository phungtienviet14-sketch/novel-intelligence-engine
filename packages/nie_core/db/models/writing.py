"""Writing Projects: generated canon, drafts, runs and the cost ledger."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nie_core.db.base import Base
from nie_core.domain.enums import RunStatus, WritingStatus, check_in

_FK_PROJECT = "writing_projects.id"
_FK_RELEASE = "harness_releases.release_id"


class HarnessRelease(Base):
    """A manifest of code, prompts and model settings, named by its own hash."""

    __tablename__ = "harness_releases"

    release_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReleaseChannel(Base):
    __tablename__ = "release_channels"
    __table_args__ = (CheckConstraint("channel IN ('stable')", name="channel_valid"),)

    channel: Mapped[str] = mapped_column(String(16), primary_key=True)
    release_id: Mapped[str] = mapped_column(ForeignKey(_FK_RELEASE))
    previous_release_id: Mapped[str | None] = mapped_column(String(64))
    moved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WritingProject(Base):
    __tablename__ = "writing_projects"
    __table_args__ = (CheckConstraint(check_in("status", WritingStatus), name="status_valid"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    genre: Mapped[str] = mapped_column(String(40), server_default="tien_hiep")
    language: Mapped[str] = mapped_column(String(16), server_default="vi")
    brief_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    bible_md: Mapped[str | None] = mapped_column(Text)
    chosen_premise_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(24), server_default=WritingStatus.CREATED.value)
    # NULL: no budget of its own, the story follows NIE_LLM_BUDGET_USD.
    budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    # Set when the story continues an imported book; chapters then start after its last one.
    source_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_revisions.id", ondelete="RESTRICT")
    )
    first_chapter: Mapped[int] = mapped_column(Integer, server_default="1")
    # UNVERIFIED_SOURCE content may never leave the machine; OWN_WORK needs an explicit grant.
    data_class: Mapped[str] = mapped_column(String(24), server_default="OWN_WORK")
    is_dry_run: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Put away by the owner: hidden from the default list. Nothing is deleted.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LlmUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(40), server_default="")
    tokens_in: Mapped[int] = mapped_column(Integer)
    tokens_out: Mapped[int] = mapped_column(Integer)
    usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChapterPlan(Base):
    __tablename__ = "chapter_plans"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_chapter_plans_project_id_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    purpose: Mapped[str] = mapped_column(Text, server_default="")
    scenes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    ending_hook: Mapped[str] = mapped_column(Text, server_default="")
    state_change: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SceneDraft(Base):
    """Accepted scene text of a chapter that is not committed yet (crash recovery)."""

    __tablename__ = "scene_drafts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), primary_key=True
    )
    chapter_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Chapter(Base):
    """A committed chapter. Rows are only created by the atomic canon commit."""

    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_chapters_project_id_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(Text, server_default="")
    flags_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanonFact(Base):
    __tablename__ = "canon_facts"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    fact: Mapped[str] = mapped_column(Text)
    source_chapter: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanonThread(Base):
    __tablename__ = "canon_threads"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    thread: Mapped[str] = mapped_column(Text)
    opened_chapter: Mapped[int] = mapped_column(Integer)
    closed_chapter: Mapped[int | None] = mapped_column(Integer)
    # The chapter by which it should be paid off (judge's estimate), and how much it matters.
    due_chapter: Mapped[int | None] = mapped_column(Integer)
    importance: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DecisionLog(Base):
    __tablename__ = "decision_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    chapter_number: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WritingRun(Base):
    __tablename__ = "writing_runs"
    __table_args__ = (
        CheckConstraint(check_in("status", RunStatus), name="status_valid"),
        Index(
            "uq_writing_runs_active_per_project",
            "project_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running', 'waiting_for_input')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    target_chapters: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), server_default=RunStatus.QUEUED.value)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    error: Mapped[str | None] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(String(120))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Bumped on every claim: a worker holding an older epoch must not write any more.
    lease_epoch: Mapped[int] = mapped_column(BigInteger, server_default="0")
    # A chapter that failed review and is held for the owner instead of entering canon.
    # none_as_null: clearing it stores SQL NULL, not the JSON value null that IS NULL misses.
    held_chapter_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The release of the last claim; each model call also records its own.
    release_id: Mapped[str | None] = mapped_column(ForeignKey(_FK_RELEASE))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RightsGrant(Base):
    """Append-only permission to process a project's content. Only ``revoked_at`` is written later."""

    __tablename__ = "rights_grants"
    __table_args__ = (
        CheckConstraint(
            "basis IN ('OWN_WORK','LICENSE','PUBLIC_DOMAIN','WRITTEN_PERMISSION',"
            "'RESEARCH_EXCEPTION')",
            name="basis_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    basis: Mapped[str] = mapped_column(String(24))
    permitted_ops: Mapped[list[str]] = mapped_column(JSONB, default=list)
    allowed_providers: Mapped[list[str]] = mapped_column(JSONB, default=list)
    attestation_text: Mapped[str] = mapped_column(Text)
    # Where the licence or the permission can be looked up (a file, a mail, a URL).
    evidence_ref: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[str] = mapped_column(String(120))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EgressEvent(Base):
    """Every decision to send (or refuse to send) content to an external provider."""

    __tablename__ = "egress_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    decision: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelInvocation(Base):
    """The cost ledger: one row per attempt of a model call (migration 0009).

    RESERVED (``cost_usd`` still NULL) holds ``reserved_usd`` until the attempt is settled.
    Written only through the ``nie_budget_*`` database functions.
    """

    __tablename__ = "model_invocations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RESERVED', 'OK', 'ERROR', 'OUTCOME_UNKNOWN')", name="status_valid"
        ),
        CheckConstraint("(status = 'RESERVED') = (cost_usd IS NULL)", name="cost_when_settled"),
        CheckConstraint(
            "reserved_usd >= 0 AND (cost_usd IS NULL OR cost_usd >= 0)", name="amounts_positive"
        ),
        Index("ix_model_invocations_project_id_chapter", "project_id", "chapter_number"),
        Index(
            "ix_model_invocations_reserved",
            "created_at",
            postgresql_where=text("status = 'RESERVED'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("writing_runs.id", ondelete="SET NULL")
    )
    chapter_number: Mapped[int | None] = mapped_column(Integer)
    # Attempts of the same call share call_id.
    call_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    attempt_no: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(40))
    model_requested: Mapped[str] = mapped_column(String(80))
    model_returned: Mapped[str | None] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(40), server_default="")
    params_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_in_cached: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    usage_estimated: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    status: Mapped[str] = mapped_column(String(16))
    finish_reason: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(String(120))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    provider_request_id: Mapped[str | None] = mapped_column(String(120))
    system_fingerprint: Mapped[str | None] = mapped_column(String(120))
    request_sha256: Mapped[str | None] = mapped_column(String(64))
    response_sha256: Mapped[str | None] = mapped_column(String(64))
    egress_event_id: Mapped[int | None] = mapped_column(BigInteger)
    release_id: Mapped[str | None] = mapped_column(ForeignKey(_FK_RELEASE))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CallCheckpoint(Base):
    """An answer received while writing a chapter that is not finished yet.

    Deleted with the chapter's scene drafts.
    """

    __tablename__ = "call_checkpoints"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(_FK_PROJECT, ondelete="CASCADE"), primary_key=True
    )
    chapter_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    response_sha256: Mapped[str] = mapped_column(String(64))
    finish_reason: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChapterRevision(Base):
    """What a chapter said before a correction. Rows are only ever added."""

    __tablename__ = "chapter_revisions"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "chapter_number", "revision", name="uq_chapter_revisions_project_id"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    chapter_number: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(300), server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanonBranch(Base):
    """A line of the story's canon. Today every story has one, ``main``."""

    __tablename__ = "canon_branches"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_canon_branches_project_id"),
        CheckConstraint("kind IN ('ORIGINAL','CONTINUATION')", name="kind_valid"),
        CheckConstraint("approval_policy IN ('HUMAN','AUTO_GATED')", name="policy_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(80), server_default="main")
    approval_policy: Mapped[str] = mapped_column(String(16), server_default="AUTO_GATED")
    head_seq: Mapped[int] = mapped_column(BigInteger, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanonCommit(Base):
    """One change to the canon and who approved it. Rows are only ever added."""

    __tablename__ = "canon_commits"
    __table_args__ = (
        UniqueConstraint("branch_id", "seq", name="uq_canon_commits_branch_id"),
        CheckConstraint(
            "kind IN ('IMPORT','CHAPTER','CORRECTION','RETCON','DECISION')", name="kind_valid"
        ),
        CheckConstraint(
            "approval_mode IN ('HUMAN','AUTO_GATED','IMPORT','LEGACY_AUTO')", name="mode_valid"
        ),
        CheckConstraint("approval_mode <> 'HUMAN' OR approved_by IS NOT NULL", name="human_named"),
        Index(
            "uq_canon_commits_one_per_draft",
            "draft_id",
            unique=True,
            postgresql_where=text("draft_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("canon_branches.id", ondelete="CASCADE")
    )
    seq: Mapped[int] = mapped_column(BigInteger)
    parent_commit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(16))
    approval_mode: Mapped[str] = mapped_column(String(16))
    approved_by: Mapped[str | None] = mapped_column(String(80))
    chapter_number: Mapped[int | None] = mapped_column(Integer)
    release_id: Mapped[str | None] = mapped_column(String(64))
    draft_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drafts.id", ondelete="CASCADE"))
    content_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Draft(Base):
    """A chapter as it was reviewed: what a decision is made on."""

    __tablename__ = "drafts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('REVIEWING','HUMAN_REVIEW','ACCEPTED','REJECTED','SUPERSEDED')",
            name="status_valid",
        ),
        Index(
            "uq_drafts_one_open",
            "project_id",
            "chapter_number",
            unique=True,
            postgresql_where=text("status IN ('REVIEWING','HUMAN_REVIEW')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    chapter_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    draft_sha256: Mapped[str] = mapped_column(String(64))
    delta_sha256: Mapped[str] = mapped_column(String(64))
    release_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Finding(Base):
    """Something a check found in a draft."""

    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint("severity IN ('BLOCKER','WARNING')", name="severity_valid"),
        CheckConstraint("status IN ('OPEN','DISMISSED_BY_USER')", name="status_valid"),
        CheckConstraint(
            "status = 'OPEN' OR code NOT IN "
            "('judge_failed','review.unavailable','review.schema_invalid')",
            name="not_dismissable",
        ),
        Index("ix_findings_draft_id", "draft_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    draft_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drafts.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(80))
    severity: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(String(24), server_default="OPEN")
    reason: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Approval(Base):
    """A person's decision, locked to the exact text and canon changes they saw."""

    __tablename__ = "approvals"
    __table_args__ = (CheckConstraint("decision IN ('APPROVE','REJECT')", name="decision_valid"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    draft_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drafts.id", ondelete="CASCADE"))
    decision: Mapped[str] = mapped_column(String(16))
    draft_sha256: Mapped[str] = mapped_column(String(64))
    delta_sha256: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlanningArtifact(Base):
    """Something produced while planning that the owner may choose from."""

    __tablename__ = "planning_artifacts"
    __table_args__ = (Index("ix_planning_artifacts_project_id", "project_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_FK_PROJECT, ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    chapter_number: Mapped[int] = mapped_column(Integer)
    content_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BudgetAccount(Base):
    """Single-row account serialising reservations (the row lock is the mutex)."""

    __tablename__ = "budget_account"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    # All-stories ceiling the runtime role cannot raise; written by the role bootstrap only.
    ceiling_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
