"""Closed vocabularies shared by models, schemas and services."""

from __future__ import annotations

from enum import StrEnum


class ProjectStatus(StrEnum):
    CREATED = "created"
    INGESTING = "ingesting"
    ANALYZING = "analyzing"
    READY = "ready"
    ARCHIVED = "archived"


class SourceType(StrEnum):
    ORIGINAL = "original"
    TRANSLATION = "translation"
    ALTERNATE_EDITION = "alternate_edition"
    NOTES = "notes"
    REFERENCE = "reference"
    OTHER = "other"


class IngestionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ReviewPolicy(StrEnum):
    MANUAL = "manual"
    AUTO_HIGH_CONFIDENCE = "auto_high_confidence"


class WritingStatus(StrEnum):
    CREATED = "created"
    ACTIVE = "active"
    IDLE = "idle"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CANCELLED = "cancelled"
    WAITING_FOR_INPUT = "waiting_for_input"


def check_in(column: str, enum: type[StrEnum]) -> str:
    """SQL ``column IN (...)`` text for a CHECK constraint on a string column."""
    values = ", ".join(f"'{member.value}'" for member in enum)
    return f"{column} IN ({values})"
