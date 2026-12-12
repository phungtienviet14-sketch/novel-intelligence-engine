from __future__ import annotations

from decimal import Decimal

from alembic import command
from sqlalchemy import inspect, text

from nie_core.db.session import make_engine
from tests.conftest import alembic_config, recreate_database, scratch_url


def test_0009_carries_spend_into_the_ledger_and_back() -> None:
    url = scratch_url("mig9")
    recreate_database(url)
    cfg = alembic_config(url)
    engine = make_engine(url)

    def run(sql: str) -> list[tuple]:
        with engine.begin() as conn:
            result = conn.execute(text(sql))
            return [tuple(r) for r in result] if result.returns_rows else []

    try:
        command.upgrade(cfg, "0008")
        run("INSERT INTO writing_projects (slug, title) VALUES ('m', 'M')")
        run(
            "INSERT INTO llm_usage (project_id, role, model, purpose, tokens_in, tokens_out, usd) "
            "SELECT id, 'writer', 'deepseek-flash', 'bible', 10, 20, 0.25 FROM writing_projects"
        )
        run(
            "INSERT INTO budget_reservations (project_id, reserved_usd) "
            "SELECT id, 0.1 FROM writing_projects"
        )
        command.upgrade(cfg, "0009")
        assert run("SELECT status, cost_usd, purpose FROM model_invocations ORDER BY cost_usd") == [
            ("OUTCOME_UNKNOWN", Decimal("0.100000"), ""),
            ("OK", Decimal("0.250000"), "bible"),
        ]
        assert "budget_reservations" not in inspect(engine).get_table_names()
        # spend made after the upgrade
        run(
            "INSERT INTO model_invocations (project_id, call_id, attempt_no, role, provider, "
            "model_requested, reserved_usd, cost_usd, status) "
            "SELECT id, gen_random_uuid(), 1, 'judge', 'x', 'm', 0.5, 0.5, 'OK' "
            "FROM writing_projects"
        )
        command.downgrade(cfg, "0008")
        assert run("SELECT sum(usd) FROM llm_usage") == [(Decimal("0.850000"),)]
        command.upgrade(cfg, "head")
        assert run("SELECT sum(cost_usd) FROM model_invocations") == [(Decimal("0.850000"),)]
    finally:
        engine.dispose()
