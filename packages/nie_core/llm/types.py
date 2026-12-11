"""Shared LLM types and errors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class LlmError(Exception):
    """Base class for provider-side failures."""


class LlmTransientError(LlmError):
    """Retryable: network, timeout, rate limit, 5xx."""


class LlmFatalError(LlmError):
    """Not retryable: bad key, no balance, unknown model, missing configuration."""


class LlmFormatError(LlmError):
    """The model answered, but not in the shape the pipeline needs."""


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


class LlmClient(Protocol):
    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        before_attempt: Callable[[], None] | None = None,
    ) -> LlmResult: ...
