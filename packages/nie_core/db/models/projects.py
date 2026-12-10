"""Analysis projects, their sources and immutable source revisions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nie_core.db.base import Base
from nie_core.domain.enums import IngestionStatus, ProjectStatus, SourceType, check_in


class NovelProject(Base):
    __tablename__ = "novel_projects"
    __table_args__ = (CheckConstraint(check_in("status", ProjectStatus), name="status_valid"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    primary_language: Mapped[str] = mapped_column(String(16), server_default="und")
    status: Mapped[str] = mapped_column(String(16), server_default=ProjectStatus.CREATED.value)
    settings_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    sources: Mapped[list[NovelSource]] = relationship(back_populates="project")


class NovelSource(Base):
    __tablename__ = "novel_sources"
    __table_args__ = (
        UniqueConstraint("novel_id", "source_name", name="uq_novel_sources_novel_id_source_name"),
        CheckConstraint(check_in("source_type", SourceType), name="source_type_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    novel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("novel_projects.id", ondelete="RESTRICT"), index=True
    )
    source_name: Mapped[str] = mapped_column(String(300))
    source_type: Mapped[str] = mapped_column(String(24), server_default=SourceType.ORIGINAL.value)
    language: Mapped[str] = mapped_column(String(16), server_default="und")
    publisher_or_origin: Mapped[str | None] = mapped_column(String(300))
    # Lower number means higher authority when sources conflict.
    authority_rank: Mapped[int] = mapped_column(Integer, server_default="100")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    project: Mapped[NovelProject] = relationship(back_populates="sources")
    revisions: Mapped[list[SourceRevision]] = relationship(back_populates="source")


class SourceRevision(Base):
    """One imported file. Never edited after creation: a new file is a new revision."""

    __tablename__ = "source_revisions"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "file_sha256", name="uq_source_revisions_source_id_file_sha256"
        ),
        UniqueConstraint(
            "source_id", "revision_label", name="uq_source_revisions_source_id_revision_label"
        ),
        CheckConstraint(
            check_in("ingestion_status", IngestionStatus), name="ingestion_status_valid"
        ),
        CheckConstraint("char_length(file_sha256) = 64", name="file_sha256_len"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("novel_sources.id", ondelete="RESTRICT"), index=True
    )
    revision_label: Mapped[str] = mapped_column(String(120))
    # Relative to the configured data root. Never an absolute path from an API request.
    file_path: Mapped[str] = mapped_column(String(1024))
    file_sha256: Mapped[str] = mapped_column(String(64))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)
    ingestion_status: Mapped[str] = mapped_column(
        String(16), server_default=IngestionStatus.PENDING.value
    )
    parser_name: Mapped[str | None] = mapped_column(String(80))
    parser_version: Mapped[str | None] = mapped_column(String(40))
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    source: Mapped[NovelSource] = relationship(back_populates="revisions")
