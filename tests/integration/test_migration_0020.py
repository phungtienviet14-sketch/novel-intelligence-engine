from __future__ import annotations

from alembic import command
from sqlalchemy import inspect, text

from nie_core.db.session import make_engine
from tests.conftest import alembic_config, recreate_database, scratch_url


def test_0020_adds_nullable_columns_and_keeps_existing_rows() -> None:
    url = scratch_url("mig20")
    recreate_database(url)
    cfg = alembic_config(url)
    engine = make_engine(url)

    def columns(table: str) -> set[str]:
        return {c["name"] for c in inspect(engine).get_columns(table)}

    try:
        command.upgrade(cfg, "0019")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO writing_projects (slug, title) VALUES ('m', 'M')"))
        command.upgrade(cfg, "0020")
        assert {"due_chapter", "importance"} <= columns("canon_threads")
        assert "archived_at" in columns("writing_projects")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT archived_at FROM writing_projects")).all() == [(None,)]
        command.downgrade(cfg, "0019")
        assert "archived_at" not in columns("writing_projects")
        assert "due_chapter" not in columns("canon_threads")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT slug FROM writing_projects")).all() == [("m",)]
    finally:
        engine.dispose()
