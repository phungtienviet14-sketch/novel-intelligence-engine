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
            postgresql_where=text("status IN ('queued', 'running')"),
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
