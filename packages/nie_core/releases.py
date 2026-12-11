"""Which code, prompts and model settings produced an output.

A release is the hash of a manifest. Deploying changed code, changed prompts, a new schema or
another model gives a new release by itself; the ``stable`` channel then points at it. Every
model call records the release it was made under.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from nie_core.config import Settings
from nie_core.db.models import HarnessRelease, ReleaseChannel
from nie_core.llm.artifacts import store_artifact

STABLE = "stable"
_PACKAGE = Path(__file__).parent
# Beside the packages, both in a checkout and in the image.
_MIGRATIONS = _PACKAGE.parents[1] / "migrations" / "versions"


def _source(path: Path) -> str:
    # Line endings differ between a Windows checkout and the image; the code does not.
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


@lru_cache(maxsize=1)
def code_sha256() -> str:
    digest = hashlib.sha256()
    for path in sorted(_PACKAGE.rglob("*.py")):
        digest.update(path.relative_to(_PACKAGE).as_posix().encode())
        digest.update(_source(path).encode())
    return digest.hexdigest()


def schema_head() -> str:
    """The newest migration shipped with this code (the app role cannot ask the database)."""
    return max((p.stem for p in _MIGRATIONS.glob("[0-9]*.py")), default="unknown")


def build_manifest(settings: Settings) -> dict[str, Any]:
    prompts = {
        path.relative_to(_PACKAGE).as_posix(): store_artifact(
            settings.data_root, {"source": _source(path)}
        )
        for path in sorted(_PACKAGE.rglob("prompts.py"))
    }
    return {
        "code_sha256": code_sha256(),
        "prompts": prompts,
        "schema": schema_head(),
        "provider": settings.llm_provider,
        "base_host": urlparse(settings.llm_base_url).hostname,
        "model_writer": settings.llm_model_writer,
        "model_judge": settings.llm_model_judge,
        "thinking": settings.llm_thinking,
    }


def current_release(session_factory: sessionmaker[Session], settings: Settings) -> str:
    """Record the release this process runs, point ``stable`` at it, and return its id."""
    manifest = build_manifest(settings)
    with session_factory() as session:
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        release_id = hashlib.sha256(canonical.encode()).hexdigest()
        session.execute(
            pg_insert(HarnessRelease)
            .values(release_id=release_id, manifest_json=manifest)
            .on_conflict_do_nothing()
        )
        session.execute(
            pg_insert(ReleaseChannel)
            .values(channel=STABLE, release_id=release_id)
            .on_conflict_do_nothing()
        )
        channel = session.scalar(
            select(ReleaseChannel).where(ReleaseChannel.channel == STABLE).with_for_update()
        )
        assert channel is not None
        if channel.release_id != release_id:
            channel.previous_release_id = channel.release_id
            channel.release_id = release_id
            channel.moved_at = func.now()
        session.commit()
    return release_id
