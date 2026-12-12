from __future__ import annotations

from alembic import command
from sqlalchemy import inspect, text

from nie_core.db.session import make_engine
from tests.conftest import alembic_config, recreate_database, scratch_url

_FUNCTIONS = "SELECT count(*) FROM pg_proc WHERE proname LIKE 'nie\\_budget\\_%'"


def test_0008_adds_the_budget_functions_and_downgrade_drops_them() -> None:
    url = scratch_url("mig8")
    recreate_database(url)
    cfg = alembic_config(url)
    engine = make_engine(url)

    def state() -> tuple[int, bool]:
        with engine.connect() as conn:
            functions = conn.execute(text(_FUNCTIONS)).scalar_one()
        columns = {c["name"] for c in inspect(engine).get_columns("budget_account")}
        return functions, "ceiling_usd" in columns

    try:
        command.upgrade(cfg, "0008")
        assert state() == (3, True)
        command.downgrade(cfg, "0007")
        assert state() == (0, False)
        command.upgrade(cfg, "0008")
        assert state() == (3, True)
    finally:
        engine.dispose()


def test_migrations_prefer_the_owner_url(monkeypatch) -> None:
    """Without an explicit sqlalchemy.url, NIE_MIGRATION_DATABASE_URL wins over the app URL."""
    from nie_core.config import reset_settings_cache

    url = scratch_url("mig8_env")
    recreate_database(url)
    monkeypatch.setenv("NIE_MIGRATION_DATABASE_URL", url)
    monkeypatch.setenv("NIE_DATABASE_URL", "postgresql+psycopg://nobody:x@127.0.0.1:1/none_test")
    reset_settings_cache()
    cfg = alembic_config(url)
    cfg.set_main_option("sqlalchemy.url", "")
    engine = make_engine(url)
    try:
        command.upgrade(cfg, "head")
        assert "budget_account" in inspect(engine).get_table_names()
    finally:
        engine.dispose()
        reset_settings_cache()
