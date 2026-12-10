"""API schemas for Writing Projects."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BriefIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea: str | None = Field(default=None, max_length=2000)
    protagonist: str | None = Field(default=None, max_length=2000)
    tone: str | None = Field(default=None, max_length=1000)
    wants: str | None = Field(default=None, max_length=2000)
    avoids: str | None = Field(default=None, max_length=2000)


class WritingProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    brief: BriefIn = Field(default_factory=lambda: BriefIn())
    # Capped by the server-side NIE_LLM_BUDGET_USD. Omit to use that cap.
    budget_usd: float | None = Field(default=None, gt=0, le=1000)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Tên truyện không được để trống.")
        return value


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapters: int = Field(ge=1, le=100_000, description="Write until this chapter number.")


class HeldChapterOut(BaseModel):
    number: int
    title: str
    body: str
    issues: list[dict[str, Any]]


class HeldDecision(BaseModel):
    action: Literal["accept", "rewrite"]


class RunOut(BaseModel):
    id: uuid.UUID
    status: str
    target_chapters: int
    cancel_requested: bool
    error: str | None
    heartbeat_at: datetime | None
    created_at: datetime
    finished_at: datetime | None
    held_chapter: HeldChapterOut | None = None


class ProjectOut(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    status: str
    budget_usd: float
    spent_usd: float
    chapters_written: int
    flagged_chapters: int
    words_total: int
    bible_ready: bool
    # 1 for a new story; the chapter after the book's last one for a continuation.
    first_chapter: int
    source_chapters: int
    source_read: int
    run: RunOut | None
    created_at: datetime


class ChapterItem(BaseModel):
    number: int
    title: str
    word_count: int
    accepted_with_flags: bool
    issue_count: int
    created_at: datetime


class ChapterOut(ChapterItem):
    body: str
    summary: str
    issues: list[dict[str, Any]]


class DecisionOut(BaseModel):
    id: int
    chapter_number: int | None
    kind: str
    detail: str
    created_at: datetime


class UsageRow(BaseModel):
    role: str
    model: str
    calls: int
    tokens_in: int
    tokens_out: int
    usd: float


class UsageOut(BaseModel):
    total_usd: float
    budget_usd: float
    rows: list[UsageRow]


class BibleOut(BaseModel):
    bible_md: str | None
    premise: dict[str, Any] | None
