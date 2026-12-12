"""Module boundaries (docs/design/03-c4-architecture.md section 5), checked on the import lines.

Only what the current layout can promise: lower layers do not import upper ones, only the
adapter talks to the network, and only the canon store writes canon tables.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [ROOT / "packages", ROOT / "apps" / "api" / "src", ROOT / "workers" / "src"]

NETWORK = ("httpx", "requests", "socket", "urllib.request", "http.client", "openai", "anthropic")
# file -> the network module it may import (the worker only asks for the host name)
ADAPTERS = {"nie_core/llm/openai_compat.py": "httpx", "nie_worker/main.py": "socket"}

# package inside nie_core -> packages of nie_core it must never import
FORBIDDEN = {
    "domain": ("config", "db", "llm", "writing", "source", "services", "schemas"),
    "db": ("llm", "writing", "source", "services", "schemas"),
    "llm": ("writing", "source", "services", "schemas"),
    "writing": ("services", "schemas"),
}
CANON = (
    "Chapter",
    "CanonFact",
    "CanonThread",
    "CanonBranch",
    "CanonCommit",
    "Draft",
    "Finding",
    "Approval",
    "Entity",
    "EntityAlias",
    "EntityMerge",
    "Assertion",
    "EvidenceRef",
    "PlanningArtifact",
)
CANON_WRITER = "nie_core/writing/store.py"


def modules() -> list[tuple[str, ast.Module]]:
    return [
        (path.relative_to(root).as_posix(), ast.parse(path.read_text(encoding="utf-8")))
        for root in SOURCES
        for path in sorted(root.rglob("*.py"))
    ]


def imports(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def test_the_scan_sees_the_code():
    names = {name for name, _ in modules()}
    assert {CANON_WRITER, "nie_api/main.py", *ADAPTERS} <= names


def test_only_adapters_import_network_modules():
    bad = [
        (name, module)
        for name, tree in modules()
        for module in imports(tree)
        for library in NETWORK
        if within(module, library) and ADAPTERS.get(name) != library
    ]
    assert not bad


def test_lower_layers_do_not_import_upper_ones():
    bad = []
    for name, tree in modules():
        parts = name.removesuffix(".py").split("/")
        if parts[0] != "nie_core":
            continue
        for module in imports(tree):
            if any(within(module, p) for p in ("nie_api", "nie_worker", "fastapi", "starlette")):
                bad.append((name, module))
            for upper in FORBIDDEN.get(parts[1], ()):
                if within(module, f"nie_core.{upper}"):
                    bad.append((name, module))
    assert not bad


def test_only_the_store_writes_canon_tables():
    writes = {"insert", "pg_insert", "update", "delete"}
    bad = []
    for name, tree in modules():
        if name == CANON_WRITER or name.startswith("nie_core/db/models/"):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            target = node.args[0] if node.args else None
            constructs = node.func.id in CANON
            statement = (
                node.func.id in writes and isinstance(target, ast.Name) and target.id in CANON
            )
            if constructs or statement:
                bad.append((name, node.lineno))
    assert not bad
