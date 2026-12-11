import os
import shutil
import subprocess
import sys
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from nie_core.db.base import Base
from nie_core.db.session import make_engine
from tests.conftest import ROOT, alembic_config, recreate_database, scratch_url

EXPECTED_TABLES = {"novel_projects", "novel_sources", "source_revisions", "worker_heartbeats"}


def test_upgrade_matches_models_and_downgrade_is_clean():
    url = scratch_url("mig")
    recreate_database(url)
    cfg = alembic_config(url)
    engine = make_engine(url)
    try:
        command.upgrade(cfg, "head")
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) >= EXPECTED_TABLES

        with engine.connect() as conn:
            extensions = {r[0] for r in conn.execute(text("SELECT extname FROM pg_extension"))}
            assert {"vector", "pg_trgm"} <= extensions
            context = MigrationContext.configure(conn, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []

        command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}

        command.upgrade(cfg, "head")
        assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES
    finally:
        engine.dispose()


def test_upgrade_is_idempotent_at_head():
    url = scratch_url("mig2")
    recreate_database(url)
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")


def test_alembic_cli_needs_no_pythonpath():
    """``uv run alembic upgrade head`` must find ``nie_core`` through alembic.ini alone."""
    url = scratch_url("alembic_cli")
    recreate_database(url)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    # Both, so that neither value from .env can send this run to another database.
    env |= {"NIE_DATABASE_URL": url, "NIE_MIGRATION_DATABASE_URL": url}
    alembic = shutil.which("alembic", path=str(Path(sys.executable).parent))
    assert alembic

    done = subprocess.run(
        [alembic, "upgrade", "head"], cwd=ROOT, env=env, capture_output=True, errors="replace"
    )

    assert done.returncode == 0, done.stderr
    engine = make_engine(url)
    try:
        assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES
    finally:
        engine.dispose()
