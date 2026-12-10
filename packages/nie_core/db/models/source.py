"""Chapters of an imported source book and the notes made while studying it."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, SmallInteger, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nie_core.db.base import Base

_FK_REVISION = "source_revisions.id"


class SourceChapter(Base):
    __tablename__ = "source_chapters"

    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey(_FK_REVISION, ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    volume: Mapped[str] = mapped_column(String(300), server_default="")
    volume_index: Mapped[int] = mapped_column(Integer, server_default="0")
    # The number printed in the heading when ``number`` was reassigned (volumes restarting at 1).
    source_number: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer)


class SourceNote(Base):
    """Level 0: notes on a batch of chapters. Level 1: digest of a run of level-0 notes.
    Level 2: summary of one of the book's last chapters.

    Keyed by model so notes from a dry run are never reused by a real one.
    """

    __tablename__ = "source_notes"

    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey(_FK_REVISION, ondelete="CASCADE"), primary_key=True
    )
    level: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    first_chapter: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    last_chapter: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    model: Mapped[str] = mapped_column(String(80), primary_key=True)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
