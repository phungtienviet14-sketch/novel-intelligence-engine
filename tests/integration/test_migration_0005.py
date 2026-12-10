from __future__ import annotations

from alembic import command
from sqlalchemy import inspect, text

from nie_core.db.session import make_engine
from tests.conftest import alembic_config, recreate_database


def test_0005_upgrades_and_downgrades(test_database_url: str) -> None:
    url = test_database_url.replace("_test", "_mig_test")
    recreate_database(url)
    cfg = alembic_config(url)
    command.upgrade(cfg, "0005")
    eng = make_engine(url)
    assert {"rights_grants", "egress_events", "budget_account"} <= set(
        inspect(eng).get_table_names()
    )
    command.downgrade(cfg, "0004")
    assert "rights_grants" not in inspect(make_engine(url)).get_table_names()
    command.upgrade(cfg, "head")
    with make_engine(url).connect() as c:
        assert c.execute(text("select count(*) from budget_account")).scalar() == 1
