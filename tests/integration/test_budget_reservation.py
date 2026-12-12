from __future__ import annotations

import threading

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from nie_core.db.models import ModelInvocation, WritingProject
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.mock import MockLlm
from nie_core.llm.types import BudgetExceeded

MSG = [{"role": "user", "content": "x" * 200}]
_HELD = select(func.count()).where(ModelInvocation.status == "RESERVED")


def test_parallel_calls_cannot_exceed_the_cap(engine, api_settings):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="b1", title="B")
        s.add(p)
        s.commit()
        pid = p.id
    slow = MockLlm()
    real = slow.complete
    refused = threading.Event()

    def slow_complete(**kw):
        refused.wait(timeout=30)  # the hold stays open until the other call has been judged
        return real(**kw)

    slow.complete = slow_complete  # type: ignore[method-assign]
    # Cap fits exactly one worst-case call (mock price 1 USD / 1M tokens).
    priced = api_settings.model_copy(
        update={"llm_provider": "openai_compat", "llm_model_writer": "mock-writer"}
    )
    llm = BudgetedLlm(slow, sf, priced, pid, budget_usd=0.0015)
    outcomes: list[str] = []

    def go():
        try:
            llm.complete(role="writer", messages=MSG, max_tokens=1000)
            outcomes.append("ok")
        except BudgetExceeded:
            outcomes.append("denied")
            refused.set()

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["denied", "ok"]
    with sf() as s:  # the hold of the finished call is gone
        assert s.scalar(_HELD) == 0


def test_failed_call_releases_its_hold(engine, api_settings):
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        p = WritingProject(slug="b2", title="B2")
        s.add(p)
        s.commit()
        pid = p.id
    boom = MockLlm(responder=lambda m, msgs: (_ for _ in ()).throw(RuntimeError("x")))
    llm = BudgetedLlm(boom, sf, api_settings, pid, budget_usd=1.0)
    with pytest.raises(RuntimeError):
        llm.complete(role="writer", messages=MSG, max_tokens=100)
    with sf() as s:
        assert s.scalar(_HELD) == 0
