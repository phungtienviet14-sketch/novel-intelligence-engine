"""Shared LLM types and errors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


def clean_model_text(text: str) -> str:
    """NUL bytes cannot be stored in PostgreSQL text columns."""
    return text.replace("\x00", "")


class LlmError(Exception):
    """Base class for provider-side failures."""


class LlmTransientError(LlmError):
    """Retryable: network, timeout, rate limit, 5xx.

    ``may_be_billed`` is true when the request may have reached the model: the provider can
    charge for it although no answer came back.
    """

    def __init__(self, message: str, *, may_be_billed: bool = False, detail: str = "") -> None:
        super().__init__(message)
        self.may_be_billed = may_be_billed
        self.detail = detail or message


class LlmFatalError(LlmError):
    """Not retryable: bad key, no balance, unknown model, missing configuration."""


class LlmFormatError(LlmError):
    """The model answered, but not in the shape the pipeline needs."""


class LlmTruncated(LlmFormatError):
    """The model stopped before finishing (length limit, content filter). ``text`` is the
    unfinished answer: it was paid for but is never returned as a result."""

    def __init__(self, finish_reason: str, text: str) -> None:
        super().__init__(f"model dừng giữa chừng ({finish_reason})")
        self.finish_reason = finish_reason
        self.text = text


class BudgetExceeded(LlmError):
    """The hard USD budget would be exceeded by the next call."""


class RunCancelled(Exception):
    """The user asked the current run to stop."""


class LeaseLost(Exception):
    """Another worker owns the run now (its lease epoch moved on): stop and write nothing."""


class RunInterrupted(Exception):
    """The worker is shutting down: stop at the next safe point and re-queue the run."""


@dataclass(frozen=True, slots=True)
class LlmResult:
    text: str
    tokens_in: int
    tokens_out: int
    model: str
    finish_reason: str = "stop"
    usage_estimated: bool = False  # the provider reported no usage: the counts are guesses
    tokens_in_cached: int = 0
    model_returned: str | None = None
    request_id: str | None = None
    system_fingerprint: str | None = None


class LlmClient(Protocol):
    """One attempt per call. Retries, rights and money belong to ``BudgetedLlm``, which reads
    the optional attributes ``external``, ``provider``, ``max_attempts`` and ``retry_sleep``."""

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> LlmResult: ...
