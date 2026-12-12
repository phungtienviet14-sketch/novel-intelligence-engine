from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_TEXT = 60_000


def _clean(value: str) -> str:
    return value.replace("\x00", "").strip()


class PairCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_label: str = Field(min_length=1, max_length=120)
    arm_a: str = Field(min_length=1, max_length=60)
    arm_b: str = Field(min_length=1, max_length=60)
    text_a: str = Field(min_length=1, max_length=MAX_TEXT)
    text_b: str = Field(min_length=1, max_length=MAX_TEXT)

    @field_validator("case_label", "arm_a", "arm_b", "text_a", "text_b")
    @classmethod
    def _storable(cls, value: str) -> str:
        return _clean(value)


class BlindPairOut(BaseModel):
    """What the reader sees: two texts and nothing that says where either came from."""

    id: uuid.UUID
    first: str
    second: str


class RatingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: Literal["FIRST", "SECOND", "TIE"]
    note: str = Field(default="", max_length=1000)

    @field_validator("note")
    @classmethod
    def _storable(cls, value: str) -> str:
        return _clean(value)


class StudyRow(BaseModel):
    arm: str
    against: str
    wins: int
    losses: int
    ties: int
    win_rate: float | None
    low: float
    high: float


class StudyOut(BaseModel):
    rated: int
    waiting: int
    first_position_share: float | None
    rows: list[StudyRow]
    note: str


class QualityOut(BaseModel):
    chapters_written: int
    drafts: int
    drafts_with_blocker: int
    first_pass_blocker_rate: float | None
    chapters_held: int
    unsupported_claims_dropped: int
    cost_per_chapter_usd: float | None
    latency_p95_ms: float | None
    retry_rate: float | None
    calls: int
