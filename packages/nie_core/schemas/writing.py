"""API schemas for Writing Projects."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
    field_validator,
)

# The same values as nie_core.services.rights.BASES (a test keeps them in step).
# RESEARCH_EXCEPTION is not offered: a grant also covers generating chapters, which it never allows.
RightsBasis = Literal["OWN_WORK", "LICENSE", "PUBLIC_DOMAIN", "WRITTEN_PERMISSION"]
_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# A bare host name, as the gate compares it: no scheme, port, path or wildcard.
Hostname = Annotated[
    str,
    StringConstraints(max_length=253, pattern=rf"^{_LABEL}(\.{_LABEL})*$", to_lower=True),
]


# The keys of nie_core.writing.genres.GENRES (a test keeps them in step).
GenreKey = Literal[
    "tien_hiep", "do_thi_he_thong", "tong_tai_ngon_tinh", "trong_sinh", "huyen_huyen"
]
ExportFormat = Literal["txt", "md", "epub", "json"]


class BriefIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea: str | None = Field(default=None, max_length=2000)
    protagonist: str | None = Field(default=None, max_length=2000)
    tone: str | None = Field(default=None, max_length=1000)
    wants: str | None = Field(default=None, max_length=2000)
    avoids: str | None = Field(default=None, max_length=2000)
    # Stop before the first chapter and let the owner pick where the story goes.
    choose_direction: bool = False
    # How long the story is meant to be; the outline is cut to it. Omit for 300 chapters.
    target_chapters: int | None = Field(default=None, ge=10, le=5000)


class WritingProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    brief: BriefIn = Field(default_factory=lambda: BriefIn())
    genre: GenreKey = "tien_hiep"
    # Capped by the server-side NIE_LLM_BUDGET_USD. Omit to use that cap.
    budget_usd: float | None = Field(default=None, gt=0, le=1000)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Tên truyện không được để trống.")
        return value


class WritingProjectUpdate(BaseModel):
    """What the owner may change after creating a story. Omitted fields stay as they are."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    # Replaces the whole brief. It shapes the bible, so it changes nothing once that is written.
    brief: BriefIn | None = None
    # Only before the bible is written: the bible is built for one genre.
    genre: GenreKey | None = None
    budget_usd: float | None = Field(default=None, gt=0, le=1000)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Tên truyện không được để trống.")
        return value


class BibleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bible_md: str = Field(min_length=20, max_length=60000)

    @field_validator("bible_md")
    @classmethod
    def _storable(cls, value: str) -> str:
        return value.replace("\x00", "").strip()


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapters: int = Field(ge=1, le=100_000, description="Write until this chapter number.")


class HeldChapterOut(BaseModel):
    number: int
    title: str
    body: str
    issues: list[dict[str, Any]]
    # False when a review never happened: it can only be run again, or the chapter rewritten.
    can_accept: bool
    facts: list[str]
    threads_opened: list[str]


class HeldDecision(BaseModel):
    action: Literal["accept", "rewrite", "recheck"]
    # With "rewrite": what should be different this time.
    note: str = Field(default="", max_length=1000)

    @field_validator("note")
    @classmethod
    def _storable(cls, value: str) -> str:
        return value.replace("\x00", "").strip()


class DirectionOut(BaseModel):
    title: str
    summary: str
    stakes: str = ""


class DirectionChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pick: int = Field(ge=0, le=3)
    note: str = Field(default="", max_length=1000)

    @field_validator("note")
    @classmethod
    def _storable(cls, value: str) -> str:
        return value.replace("\x00", "").strip()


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
    # Set while the run waits for the owner to pick where the story goes.
    directions: list[DirectionOut] | None = None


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
    genre: str = "tien_hiep"
    archived_at: datetime | None = None
    # Open threads more than 20 chapters past the chapter they should have paid off by.
    overdue_threads: int = 0
    # The judge's average score per criterion over the written chapters (1-10).
    avg_scores: dict[str, float] = Field(default_factory=dict)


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
    # Written with flags nobody has accepted: its facts are not given to the model.
    canon_excluded: bool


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


class RightsGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basis: RightsBasis
    providers: list[Hostname] = Field(min_length=1, max_length=10)
    attestation: str = Field(max_length=2000)
    # Required for LICENSE and WRITTEN_PERMISSION: where the proof is kept.
    evidence_ref: str | None = Field(default=None, max_length=1000)
    # Omit for a grant that lasts until it is revoked.
    expires_days: int | None = Field(default=None, ge=1, le=3650, strict=True)

    @field_validator("attestation")
    @classmethod
    def _attestation_says_something(cls, value: str) -> str:
        if "\x00" in value:  # PostgreSQL text cannot hold it
            raise ValueError("Lời xác nhận chứa ký tự không hợp lệ.")
        if sum(c.isprintable() and not c.isspace() for c in value) < 10:
            raise ValueError("Lời xác nhận cần ít nhất 10 ký tự không phải khoảng trắng.")
        return value

    @field_validator("evidence_ref")
    @classmethod
    def _evidence_is_storable(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("Nơi lưu bằng chứng chứa ký tự không hợp lệ.")
        return value


class RightsGrantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    basis: str
    permitted_ops: list[str]
    allowed_providers: list[str]
    attestation_text: str
    evidence_ref: str | None
    created_by: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None

    # mypy cannot type a decorated property; pydantic documents this narrow ignore for it.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def active(self) -> bool:
        if self.revoked_at is not None:
            return False
        return self.expires_at is None or self.expires_at > datetime.now(UTC)


class RightsRevokedOut(BaseModel):
    revoked: int


class ProviderOut(BaseModel):
    # The host name a grant must list, and whether stories leave the machine at all (not in mock).
    host: str
    external: bool


class InvocationOut(BaseModel):
    """One attempt of a model call. Prompt and answer stay on disk, named by their hashes."""

    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: uuid.UUID
    call_id: uuid.UUID
    attempt_no: int
    run_id: uuid.UUID | None
    role: str
    purpose: str
    provider: str
    model_requested: str
    model_returned: str | None
    status: str
    finish_reason: str | None
    error_detail: str | None
    tokens_in: int | None
    tokens_out: int | None
    reserved_usd: float
    cost_usd: float | None
    latency_ms: int | None
    request_sha256: str | None
    response_sha256: str | None
    release_id: str | None
    created_at: datetime


class ReleaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    release_id: str
    manifest_json: dict[str, Any]
    created_at: datetime


class ChapterCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=200_000)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    reason: str = Field(default="", max_length=300)

    @field_validator("body", "title", "reason")
    @classmethod
    def _storable(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:  # PostgreSQL text cannot hold it
            raise ValueError("Văn bản chứa ký tự không hợp lệ.")
        return value


class ChapterRevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    title: str
    body: str
    reason: str
    created_at: datetime


class CanonCommitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    kind: str
    approval_mode: str
    approved_by: str | None
    chapter_number: int | None
    release_id: str | None
    content_sha256: str
    created_at: datetime


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    severity: str
    detail: str
    status: str
    reason: str | None


class DraftOut(BaseModel):
    id: uuid.UUID
    chapter_number: int
    status: str
    title: str
    draft_sha256: str
    created_at: datetime
    decided_at: datetime | None
    findings: list[FindingOut]


class ProfileFactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    predicate: str
    value: str
    chapter_number: int
    quote: str


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    name: str
    aliases: list[str]
    facts: list[ProfileFactOut]


class MergeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    into_id: uuid.UUID
