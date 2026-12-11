"""Hard USD budget guard around any LlmClient. Every call is recorded in ``llm_usage``.

Reserve, settle and release run inside the database (migration 0008), because the runtime
role may only read the ledger tables.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import LlmUsage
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

_RESERVE = text(
    "SELECT * FROM public.nie_budget_reserve(:project_id, :worst_case, :story_cap, :ceiling)"
)
_SETTLE = text(
    "SELECT public.nie_budget_settle(:reservation_id, :project_id, :role, :model, :purpose, "
    ":tokens_in, :tokens_out, :usd)"
)
_RELEASE = text("SELECT public.nie_budget_release(:reservation_id, :project_id)")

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
    ) -> None:
        self._client = client
        self._sf = session_factory
        self._settings = settings
        self._project_id = project_id
        self.budget_usd = budget_usd
        self._before_call = before_call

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
                select(func.coalesce(func.sum(LlmUsage.usd), 0)).where(
                    LlmUsage.project_id == self._project_id
                )
            )
        return float(total or 0)

    def total_spent_usd(self) -> float:
        """Spend across every project: the account-wide ceiling is NIE_LLM_BUDGET_USD."""
        with self._sf() as session:
            total = session.scalar(select(func.coalesce(func.sum(LlmUsage.usd), 0)))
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
        attempt = 1
        while True:
            try:
                return self._attempt(role, messages, temperature, max_tokens, purpose)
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
        reservation_id = self._reserve(worst_case)
        try:
            if getattr(self._client, "external", False):
                provider = str(getattr(self._client, "provider", "unknown"))
                check_egress(self._sf, self._project_id, provider, model)
        except BaseException:
            self._release(reservation_id)  # nothing was sent
            raise

        def settle(tokens_in: int, tokens_out: int, usd: float) -> None:
            self._settle(reservation_id, role, model, purpose, tokens_in, tokens_out, usd)

        try:
            result: LlmResult = self._client.complete(
                model=model, messages=messages, temperature=temperature, max_tokens=max_tokens
            )
        except LlmFatalError:
            self._release(reservation_id)  # refused: the provider bills nothing
            raise
        except LlmTransientError as exc:
            if exc.may_be_billed:
                settle(estimated_in, max_tokens, worst_case)
            else:
                self._release(reservation_id)
            raise
        except BaseException:
            settle(estimated_in, max_tokens, worst_case)  # the request may have left
            raise
        usd = (
            worst_case
            if result.usage_estimated
            else cost_usd(result.tokens_in, result.tokens_out, price)
        )
        settle(result.tokens_in, result.tokens_out, usd)
        if result.finish_reason in _INTERRUPTED:
            raise LlmTransientError(result.finish_reason)
        if result.finish_reason != "stop":
            raise LlmTruncated(result.finish_reason, result.text)
        return result.text

    def _settle(
        self,
        reservation_id: uuid.UUID,
        role: str,
        model: str,
        purpose: str,
        tokens_in: int,
        tokens_out: int,
        usd: float,
    ) -> None:
        with self._sf() as session:
            # One transaction: the hold turns into the real cost atomically.
            session.execute(
                _SETTLE,
                {
                    "reservation_id": reservation_id,
                    "project_id": self._project_id,
                    "role": role,
                    "model": model,
                    "purpose": purpose[:40],
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "usd": Decimal(str(usd)),
                },
            )
            session.commit()

    def _reserve(self, worst_case: float) -> uuid.UUID:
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

    def _release(self, reservation_id: uuid.UUID) -> None:
        with self._sf() as session:
            session.execute(
                _RELEASE, {"reservation_id": reservation_id, "project_id": self._project_id}
            )
            session.commit()
