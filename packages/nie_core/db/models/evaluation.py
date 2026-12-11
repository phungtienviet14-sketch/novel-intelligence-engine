"""Blind comparisons for the owner to judge."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from nie_core.db.base import Base


class EvaluationPair(Base):
    __tablename__ = "evaluation_pairs"
    __table_args__ = (
        CheckConstraint("first_shown IN ('A','B')", name="side"),
        CheckConstraint("arm_a <> arm_b", name="two_arms"),
        Index("ix_evaluation_pairs_project_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("writing_projects.id", ondelete="CASCADE")
    )
    case_label: Mapped[str] = mapped_column(String(120))
    arm_a: Mapped[str] = mapped_column(String(60))
    arm_b: Mapped[str] = mapped_column(String(60))
    text_a: Mapped[str] = mapped_column(Text)
    text_b: Mapped[str] = mapped_column(Text)
    first_shown: Mapped[str] = mapped_column(String(1))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvaluationRating(Base):
    __tablename__ = "evaluation_ratings"
    __table_args__ = (
        UniqueConstraint("pair_id", name="uq_evaluation_ratings_pair_id"),
        CheckConstraint("choice IN ('FIRST','SECOND','TIE')", name="choice"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    pair_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evaluation_pairs.id", ondelete="CASCADE")
    )
    choice: Mapped[str] = mapped_column(String(8))
    note: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
