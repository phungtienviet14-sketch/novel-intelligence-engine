"""Content-addressed copies of what was sent to a model and what came back.

Local files under ``data_root/artifacts``, named by the SHA-256 of their bytes. They hold story
text: nothing serves them by hash over the API. API keys are never part of a payload.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any


def _path(root: Path, digest: str) -> Path:
    return root / "artifacts" / digest[:2] / f"{digest}.json"


def store_artifact(root: Path, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(data).hexdigest()
    path = _path(root, digest)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{digest}.{uuid.uuid4().hex}.tmp")
        partial.write_bytes(data)
        try:
            partial.replace(path)  # readers never see a half-written file
        except OSError:
            # Windows refuses to replace a file another caller has just put there or is
            # reading. The name is the content's hash, so theirs is the same bytes.
            partial.unlink(missing_ok=True)
            if not path.exists():
                raise
    return digest


def load_artifact(root: Path, digest: str) -> dict[str, Any]:
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("not an artifact hash")
    return json.loads(_path(root, digest).read_bytes())
