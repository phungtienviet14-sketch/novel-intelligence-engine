"""The only way to a model: rights, budget and the ledger around any LlmClient.

Every attempt gets its own ``model_invocations`` row, written as RESERVED before the request is
sent and settled with what it cost. Reserve and settle run inside the database (migration 0009),
because the runtime role may only read the ledger.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import ModelInvocation
from nie_core.llm.artifacts import store_artifact
from nie_core.llm.pricing import DRY_RUN_PREFIX, cost_usd, price_for
from nie_core.llm.rights import check_egress
from nie_core.llm.types import (
    BudgetExceeded,
    LlmClient,
    LlmFatalError,
    LlmResult,
    LlmTransientError,
    LlmTruncated,
)

logger = logging.getLogger(__name__)

_RESERVE = text(
    "SELECT * FROM public.nie_budget_reserve("
    ":project_id, :worst_case, :story_cap, :ceiling, CAST(:call AS jsonb))"
)
_SETTLE = text(
    "SELECT public.nie_budget_settle(:invocation_id, :project_id, CAST(:result AS jsonb))"
)

# finish reasons where the provider gave up on its side: worth another attempt
_INTERRUPTED = {"insufficient_system_resource", "aborted"}


def effective_budget(own: Decimal | float | None, ceiling: float) -> float:
    """A story's own limit when it has one, never above the current server ceiling."""
    return ceiling if own is None else min(float(own), ceiling)


class BudgetedLlm:
    def __init__(
        self,
        client: LlmClient,
        session_factory: sessionmaker[Session],
        settings: Settings,
        project_id: uuid.UUID,
        *,
        budget_usd: float,
        before_call: Callable[[], None] | None = None,
        run_id: uuid.UUID | None = None,
        release_id: str | None = None,
    ) -> None:
        self._client = client
        self._sf = session_factory
        self._settings = settings
        self._project_id = project_id
        self.budget_usd = budget_usd
        self._before_call = before_call
        self._run_id = run_id
        self._release_id = release_id
        # Set by the engine while it works on one chapter, so calls can be traced back to it.
        self.chapter_number: int | None = None

    def model_for(self, role: str) -> str:
        s = self._settings
        if role == "judge":
            name = s.llm_model_judge
        elif role == "editor":
            name = s.llm_model_editor or s.llm_model_writer
        else:
            name = s.llm_model_writer
        # A dry run must not use up the real budget under the real model's price.
        if s.llm_provider == "mock" and not name.startswith("mock"):
            return f"{DRY_RUN_PREFIX}{name}"
        return name

    def spent_usd(self) -> float:
        with self._sf() as session:
            total = session.scalar(
                select(func.coalesce(func.sum(ModelInvocation.cost_usd), 0)).where(
                    ModelInvocation.project_id == self._project_id
                )
            )
        return float(total or 0)

    def total_spent_usd(self) -> float:
        """Spend across every project: the account-wide ceiling is NIE_LLM_BUDGET_USD."""
        with self._sf() as session:
            total = session.scalar(select(func.coalesce(func.sum(ModelInvocation.cost_usd), 0)))
        return float(total or 0)

    def complete(
        self,
        *,
        role: str,
        messages: list[dict[str, str]],
        temperature: float = 0.8,
        max_tokens: int = 4096,
        purpose: str = "",
    ) -> str:
        """The model's whole answer. Each attempt is gated, held and recorded on its own."""
        attempts = max(1, int(getattr(self._client, "max_attempts", 1)))
        sleep: Callable[[float], None] = getattr(self._client, "retry_sleep", time.sleep)
        call_id = uuid.uuid4()
        attempt = 1
        while True:
            try:
                return self._attempt(
                    call_id, attempt, role, messages, temperature, max_tokens, purpose
                )
            except LlmTransientError as exc:
                if attempts == 1:
                    raise
                if attempt == attempts:
                    raise LlmTransientError(
                        f"Gọi API thất bại sau {attempts} lần ({exc.detail})",
                        may_be_billed=exc.may_be_billed,
                        detail=exc.detail,
                    ) from None
            sleep(min(2**attempt, 30))
            attempt += 1

    def _attempt(
        self,
        call_id: uuid.UUID,
        attempt: int,
        role: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        purpose: str,
    ) -> str:
        if self._before_call is not None:
            self._before_call()
        model = self.model_for(role)
        price = price_for(model, self._settings)
        estimated_in = sum(len(m["content"]) for m in messages) // 2 + 8
        worst_case = cost_usd(estimated_in, max_tokens, price)
        external = bool(getattr(self._client, "external", False))
        provider = str(getattr(self._client, "provider", "mock"))
        params = {"temperature": temperature, "max_tokens": max_tokens}
        request = {"model": model, "messages": messages, **params}
        invocation_id = self._reserve(
            worst_case,
            {
                "run_id": str(self._run_id) if self._run_id else None,
                "release_id": self._release_id,
                "chapter_number": self.chapter_number,
                "call_id": str(call_id),
                "attempt_no": attempt,
                "role": role,
                "provider": provider,
                "model": model,
                "purpose": purpose,
                "params": params,
                "request_sha256": store_artifact(self._settings.data_root, request),
            },
        )
        egress_event_id: int | None = None

        def settle(status: str, usd: float, **fields: Any) -> None:
            self._settle(
                invocation_id,
                {"status": status, "cost_usd": usd, "egress_event_id": egress_event_id, **fields},
            )

        try:
            if external:
                egress_event_id = check_egress(self._sf, self._project_id, provider, model)
        except BaseException as exc:
            settle("ERROR", 0, error_detail=type(exc).__name__)  # nothing was sent
            raise

        started = time.monotonic()

        def elapsed() -> int:
            return int((time.monotonic() - started) * 1000)

        try:
            result: LlmResult = self._client.complete(
                model=model, messages=messages, temperature=temperature, max_tokens=max_tokens
            )
        except LlmFatalError as exc:
            settle("ERROR", 0, error_detail=str(exc), latency_ms=elapsed())  # refused: unbilled
            raise
        except LlmTransientError as exc:
            if exc.may_be_billed:
                settle("OUTCOME_UNKNOWN", worst_case, error_detail=exc.detail, latency_ms=elapsed())
            else:
                settle("ERROR", 0, error_detail=exc.detail, latency_ms=elapsed())
            raise
        except BaseException as exc:
            # The request may have left.
            settle("OUTCOME_UNKNOWN", worst_case, error_detail=type(exc).__name__)
            raise
        usd = (
            worst_case
            if result.usage_estimated
            else cost_usd(result.tokens_in, result.tokens_out, price)
        )
        settle(
            "OK",
            usd,
            tokens_in=result.tokens_in,
            tokens_in_cached=result.tokens_in_cached,
            tokens_out=result.tokens_out,
            usage_estimated=result.usage_estimated,
            finish_reason=result.finish_reason,
            latency_ms=elapsed(),
            model_returned=result.model_returned,
            provider_request_id=result.request_id,
            system_fingerprint=result.system_fingerprint,
            response_sha256=self._keep_response(result),
        )
        if result.finish_reason in _INTERRUPTED:
            raise LlmTransientError(result.finish_reason)
        if result.finish_reason != "stop":
            raise LlmTruncated(result.finish_reason, result.text)
        return result.text

    def _keep_response(self, result: LlmResult) -> str | None:
        try:
            return store_artifact(
                self._settings.data_root,
                {
                    "text": result.text,
                    "finish_reason": result.finish_reason,
                    "tokens_in": result.tokens_in,
                    "tokens_out": result.tokens_out,
                },
            )
        except OSError:
            # The answer is paid for: losing its copy must not lose the settle too.
            logger.warning("could not store the response artifact", exc_info=True)
            return None

    def _reserve(self, worst_case: float, call: dict[str, Any]) -> uuid.UUID:
        """Hold ``worst_case`` USD, or raise BudgetExceeded.

        The account row is locked while checking, so two concurrent calls can never both pass
        a check that only one of them fits under (spent + held + worst case <= cap).
        """
        with self._sf() as session:
            row = session.execute(
                _RESERVE,
                {
                    "project_id": self._project_id,
                    "worst_case": Decimal(str(worst_case)),
                    "story_cap": Decimal(str(self.budget_usd)),
                    "ceiling": Decimal(str(self._settings.llm_budget_usd)),
                    "call": json.dumps(call, ensure_ascii=False),
                },
            ).one()
            if row.exceeded is None:
                session.commit()
                return row.reservation_id
            session.rollback()
        if row.exceeded == "project":
            raise BudgetExceeded(
                f"Ngân sách {self.budget_usd:.2f} USD: đã dùng hoặc giữ chỗ {row.used_usd:.4f}, "
                f"lệnh gọi kế tiếp có thể tốn tối đa {worst_case:.4f}."
            )
        raise BudgetExceeded(
            f"Ngân sách tổng {row.limit_usd:.2f} USD (NIE_LLM_BUDGET_USD) cho mọi truyện: "
            f"đã dùng hoặc giữ chỗ {row.used_usd:.4f}, lệnh gọi kế tiếp có thể tốn tối đa "
            f"{worst_case:.4f}."
        )

    def _settle(self, invocation_id: uuid.UUID, result: dict[str, Any]) -> None:
        with self._sf() as session:
            session.execute(
                _SETTLE,
                {
                    "invocation_id": invocation_id,
                    "project_id": self._project_id,
                    "result": json.dumps(result, ensure_ascii=False),
                },
            )
            session.commit()
