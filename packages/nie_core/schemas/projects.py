"""API schemas for analysis projects."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from nie_core.domain.enums import ReviewPolicy

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
LANGUAGE_PATTERN = r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"


class ProjectSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Source text is sent to external LLM providers only when this is true.
    external_content_allowed: bool = False
    review_policy: ReviewPolicy = ReviewPolicy.MANUAL
    auto_accept_threshold: float = Field(default=0.9, ge=0.0, le=1.0)


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    slug: str | None = Field(default=None, min_length=1, max_length=80, pattern=SLUG_PATTERN)
    description: str | None = Field(default=None, max_length=5000)
    primary_language: str = Field(default="und", pattern=LANGUAGE_PATTERN)
    settings: ProjectSettings = Field(default_factory=lambda: ProjectSettings())

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title must not be blank")
        return value


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    primary_language: str | None = Field(default=None, pattern=LANGUAGE_PATTERN)
    settings: ProjectSettings | None = None
    status: Literal["created", "archived"] | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    slug: str
    title: str
    description: str | None
    primary_language: str
    status: str
    settings: ProjectSettings = Field(validation_alias="settings_json")
    created_at: datetime
    updated_at: datetime


class ProjectList(BaseModel):
    items: list[ProjectRead]
    total: int
    limit: int
    offset: int
