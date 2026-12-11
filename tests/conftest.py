"""Shared fixtures. Integration tests need ``docker compose up -d postgres redis``."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import OperationalError

import nie_core.db.models  # noqa: F401
from nie_api.main import create_app
from nie_core.config import Settings
from nie_core.db.base import Base
from nie_core.db.session import make_engine

ROOT = Path(__file__).resolve().parents[1]
_SAFE_DB_NAME = re.compile(r"^[a-z0-9_]+_test$")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/integration" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.integration)


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def recreate_database(url: str) -> None:
    """Drop and create a scratch database. Refuses any name not ending in ``_test``."""
    parsed = make_url(url)
    name = parsed.database or ""
    if not _SAFE_DB_NAME.match(name):
        pytest.exit(f"Refusing to recreate database '{name}': name must match *_test", returncode=2)
    admin = make_engine(
        parsed.set(database="postgres").render_as_string(hide_password=False),
        isolation_level="AUTOCOMMIT",
    )
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except OperationalError as exc:
        pytest.exit(
            "PostgreSQL is not reachable. Start it with: docker compose up -d postgres redis "
            f"({type(exc).__name__})",
            returncode=2,
        )
    finally:
        admin.dispose()


def scratch_url(suffix: str) -> str:
    """URL of a scratch database next to the configured one, e.g. ``nie_<suffix>_test``."""
    explicit = os.environ.get("NIE_TEST_DATABASE_URL")
    # Creating databases and migrating them needs the owner, not the runtime role.
    base = make_url(explicit or Settings().owner_database_url)  # type: ignore[call-arg]
    # Two checkouts testing at once need their own databases: NIE_TEST_DB_PREFIX=other.
    prefix = os.environ.get("NIE_TEST_DB_PREFIX", "nie")
    return base.set(database=f"{prefix}_{suffix}_test").render_as_string(hide_password=False)


@pytest.fixture(scope="session", autouse=True)
def _scratch_data_root(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Model artifacts and imports of a test run stay out of the real data folder."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("NIE_DATA_ROOT", str(tmp_path_factory.mktemp("data")))
        yield


@pytest.fixture(scope="session")
def test_database_url() -> str:
    explicit = os.environ.get("NIE_TEST_DATABASE_URL")
    if explicit:
        return explicit
    return scratch_url("it")


@pytest.fixture(scope="session")
def engine(test_database_url: str) -> Iterator[Engine]:
    recreate_database(test_database_url)
    command.upgrade(alembic_config(test_database_url), "head")
    eng = make_engine(test_database_url)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def _clean_tables(request: pytest.FixtureRequest) -> Iterator[None]:
    yield
    if "engine" not in request.fixturenames:
        return
    eng: Engine = request.getfixturevalue("engine")
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with eng.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def api_settings(test_database_url: str) -> Settings:
    return Settings(
        database_url=test_database_url, env="test", log_level="WARNING", llm_provider="mock"
    )  # type: ignore[call-arg]


@pytest.fixture
def client(api_settings: Settings, engine: Engine) -> Iterator[TestClient]:
    with TestClient(create_app(api_settings, engine)) as test_client:
        yield test_client
