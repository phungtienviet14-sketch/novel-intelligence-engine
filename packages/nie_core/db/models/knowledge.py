"""People, places and things of a story, and what chapters establish about them."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from nie_core.db.base import Base

_NEW = text("gen_random_uuid()")


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4, server_default=_NEW)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _ref(target: str) -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey(target, ondelete="CASCADE"))


class Entity(Base):
    __tablename__ = "entities"
    __table_args__ = (
        CheckConstraint(
            "type IN ('CHARACTER','LOCATION','FACTION','ARTIFACT','CONCEPT','RULE')",
            name="type_valid",
        ),
        Index("ix_entities_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    type: Mapped[str] = mapped_column(String(16))
    chapter_number: Mapped[int] = mapped_column(Integer)
    project_id: Mapped[uuid.UUID] = _ref("writing_projects.id")
    added_commit_id: Mapped[uuid.UUID] = _ref("canon_commits.id")
    created_at: Mapped[datetime] = _now()


class EntityAlias(Base):
    __tablename__ = "entity_aliases"
    __table_args__ = (Index("ix_entity_aliases_project_id", "project_id", "alias_norm"),)

    id: Mapped[uuid.UUID] = _pk()
    entity_id: Mapped[uuid.UUID] = _ref("entities.id")
    alias: Mapped[str] = mapped_column(String(120))
    alias_norm: Mapped[str] = mapped_column(String(160))
    is_display: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    project_id: Mapped[uuid.UUID] = _ref("writing_projects.id")
    added_commit_id: Mapped[uuid.UUID] = _ref("canon_commits.id")
    created_at: Mapped[datetime] = _now()


class EntityMerge(Base):
    """Two entities turned out to be one. Only the owner decides this."""

    __tablename__ = "entity_merges"
    __table_args__ = (
        UniqueConstraint("from_id", name="uq_entity_merges_from_id"),
        CheckConstraint("from_id <> into_id", name="two_entities"),
    )

    id: Mapped[uuid.UUID] = _pk()
    from_id: Mapped[uuid.UUID] = _ref("entities.id")
    into_id: Mapped[uuid.UUID] = _ref("entities.id")
    project_id: Mapped[uuid.UUID] = _ref("writing_projects.id")
    added_commit_id: Mapped[uuid.UUID] = _ref("canon_commits.id")
    created_at: Mapped[datetime] = _now()


class Assertion(Base):
    __tablename__ = "assertions"
    __table_args__ = (Index("ix_assertions_project_id", "project_id", "chapter_number"),)

    id: Mapped[uuid.UUID] = _pk()
    entity_id: Mapped[uuid.UUID] = _ref("entities.id")
    predicate: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text)
    chapter_number: Mapped[int] = mapped_column(Integer)
    retracted_commit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("canon_commits.id", ondelete="CASCADE")
    )
    project_id: Mapped[uuid.UUID] = _ref("writing_projects.id")
    added_commit_id: Mapped[uuid.UUID] = _ref("canon_commits.id")
    created_at: Mapped[datetime] = _now()


class EvidenceRef(Base):
    """The words of the chapter that say it."""

    __tablename__ = "evidence_refs"
    __table_args__ = (Index("ix_evidence_refs_assertion_id", "assertion_id"),)

    id: Mapped[uuid.UUID] = _pk()
    assertion_id: Mapped[uuid.UUID] = _ref("assertions.id")
    quote: Mapped[str] = mapped_column(Text)
    chapter_number: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = _now()
