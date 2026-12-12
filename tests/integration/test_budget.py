import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from nie_core.db.models import ModelInvocation
from nie_core.db.session import make_session_factory
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.mock import MockLlm
from nie_core.llm.types import BudgetExceeded, LlmTransientError, RunCancelled
from tests.integration.test_writing_engine import llm_settings, make_project

MSG = [{"role": "user", "content": "[[TASK:scene]] xin chào"}]


@pytest.fixture
def settings(test_database_url):
    return llm_settings(test_database_url)


def make_llm(engine, settings, *, budget=5.0, client=None, before_call=None):
    pid = make_project(engine, budget=budget)
    sf = make_session_factory(engine)
    llm = BudgetedLlm(
        client or MockLlm(), sf, settings, pid, budget_usd=budget, before_call=before_call
    )
    return llm, pid, sf


def add_usage(sf, pid, usd):
    with sf() as s:
        s.add(
            ModelInvocation(
                project_id=pid,
                call_id=uuid.uuid4(),
                attempt_no=1,
                role="writer",
                provider="mock",
                model_requested="mock-writer",
                reserved_usd=Decimal(usd),
                cost_usd=Decimal(usd),
                status="OK",
            )
        )
        s.commit()


def test_call_is_recorded_with_cost_and_trimmed_purpose(engine, settings):
    llm, _pid, sf = make_llm(engine, settings)
    llm.complete(role="writer", messages=MSG, max_tokens=100, purpose="p" * 80)
    with sf() as s:
        row = s.scalar(select(ModelInvocation))
    assert row.purpose == "p" * 40 and row.model_requested == "mock-writer"
    assert row.role == "writer" and row.status == "OK"
    assert float(row.cost_usd) == pytest.approx(
        (row.tokens_in + row.tokens_out) / 1_000_000, abs=1e-6
    )


def test_roles_map_to_models(engine, settings):
    llm, _pid, _sf = make_llm(engine, settings)
    assert llm.model_for("writer") == "mock-writer"
    assert llm.model_for("judge") == "mock-judge"
    assert llm.model_for("editor") == "mock-writer"  # falls back to the writer
    with_editor = settings.model_copy(update={"llm_model_editor": "mock-editor"})
    assert make_llm(engine, with_editor)[0].model_for("editor") == "mock-editor"


def test_project_cap_blocks_the_call_before_it_is_sent(engine, settings):
    client = MockLlm()
    llm, _pid, _sf = make_llm(engine, settings, budget=0.0001, client=client)
    with pytest.raises(BudgetExceeded):
        llm.complete(role="writer", messages=MSG, max_tokens=4000)
    assert client.calls == [] and llm.spent_usd() == 0


def test_account_wide_ceiling_stops_a_second_project(engine, test_database_url):
    settings = llm_settings(test_database_url).model_copy(update={"llm_budget_usd": 0.05})
    first, pid_a, sf = make_llm(engine, settings)
    add_usage(sf, pid_a, "0.049")
    client = MockLlm()
    second, _pid_b, _ = make_llm(engine, settings, client=client)  # its own 5 USD allowance
    with pytest.raises(BudgetExceeded) as info:
        second.complete(role="writer", messages=MSG, max_tokens=4000)
    assert "tổng" in str(info.value)
    assert client.calls == []
    assert second.spent_usd() == 0
    assert second.total_spent_usd() == pytest.approx(0.049)
    # a call that still fits under the ceiling goes through
    second.complete(role="writer", messages=MSG, max_tokens=100)
    assert len(client.calls) == 1
    assert first.total_spent_usd() > 0.049


def test_hook_runs_first_and_can_abort_without_spending(engine, settings):
    def hook():
        raise RunCancelled()

    client = MockLlm()
    llm, _pid, _sf = make_llm(engine, settings, client=client, before_call=hook)
    with pytest.raises(RunCancelled):
        llm.complete(role="writer", messages=MSG)
    assert client.calls == [] and llm.spent_usd() == 0


def test_failed_call_is_not_billed(engine, settings):
    class Boom(MockLlm):
        def complete(self, **kwargs):
            raise LlmTransientError("mạng chập chờn")

    llm, _pid, sf = make_llm(engine, settings, client=Boom())
    with pytest.raises(LlmTransientError):
        llm.complete(role="writer", messages=MSG)
    with sf() as s:
        row = s.scalar(select(ModelInvocation))
    assert (row.status, row.cost_usd) == ("ERROR", 0)


def test_dry_run_with_real_model_names_costs_nothing(engine, test_database_url):
    dry = llm_settings(test_database_url).model_copy(
        update={
            "llm_model_writer": "deepseek-flash",
            "llm_model_judge": "deepseek-v4-pro",
            "llm_price_in": 100.0,
            "llm_price_out": 100.0,
        }
    )
    llm, pid, sf = make_llm(engine, dry)
    llm.complete(role="writer", messages=MSG)
    llm.complete(role="judge", messages=MSG)
    assert llm.total_spent_usd() == 0
    with sf() as s:
        query = select(ModelInvocation.model_requested).where(ModelInvocation.project_id == pid)
        models = set(s.scalars(query))
    assert models == {"dry-run:deepseek-flash", "dry-run:deepseek-v4-pro"}


def test_the_real_provider_keeps_real_model_names(engine, test_database_url):
    real = llm_settings(test_database_url).model_copy(
        update={"llm_provider": "openai_compat", "llm_model_writer": "deepseek-flash"}
    )
    llm, _, _ = make_llm(engine, real)
    assert llm.model_for("writer") == "deepseek-flash"
    llm.complete(role="writer", messages=MSG)
    assert llm.total_spent_usd() > 0
