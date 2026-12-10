"""Hard USD budget guard around any LlmClient. Every call is recorded in ``llm_usage``."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import LlmUsage
from nie_core.llm.pricing import DRY_RUN_PREFIX, cost_usd, price_for
from nie_core.llm.rights import check_egress
from nie_core.llm.types import BudgetExceeded, LlmClient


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
        if self._before_call is not None:
            self._before_call()
        model = self.model_for(role)
        price = price_for(model, self._settings)
        estimated_in = sum(len(m["content"]) for m in messages) // 2 + 8
        worst_case = cost_usd(estimated_in, max_tokens, price)
        spent = self.spent_usd()
        if spent + worst_case > self.budget_usd:
            raise BudgetExceeded(
                f"Ngân sách {self.budget_usd:.2f} USD: đã dùng {spent:.4f}, "
                f"lệnh gọi kế tiếp có thể tốn tối đa {worst_case:.4f}."
            )
        # Several projects must not multiply the cap: the ceiling covers all of them together.
        ceiling = self._settings.llm_budget_usd
        total = self.total_spent_usd()
        if total + worst_case > ceiling:
            raise BudgetExceeded(
                f"Ngân sách tổng {ceiling:.2f} USD (NIE_LLM_BUDGET_USD) cho mọi truyện: "
                f"đã dùng {total:.4f}, lệnh gọi kế tiếp có thể tốn tối đa {worst_case:.4f}."
            )
        gate: Callable[[], None] | None = None
        if getattr(self._client, "external", False):
            provider = str(getattr(self._client, "provider", "unknown"))

            def gate() -> None:
                check_egress(self._sf, self._project_id, provider, model)

        result = self._client.complete(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            before_attempt=gate,
        )
        usd = cost_usd(result.tokens_in, result.tokens_out, price)
        with self._sf() as session:
            session.add(
                LlmUsage(
                    project_id=self._project_id,
                    role=role,
                    model=model,
                    purpose=purpose[:40],
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    usd=usd,
                )
            )
            session.commit()
        return result.text
