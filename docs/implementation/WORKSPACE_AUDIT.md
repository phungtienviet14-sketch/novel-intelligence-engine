# Workspace Audit (Phase 0)

**Date:** 2026-12-06
**Scope:** Blueprint §0.2 workspace audit for the Novel Intelligence Engine (NIE).

## 1. Directories and repository

| Item | Finding |
|---|---|
| Original working directory | `Downloads\NIE_CLAUDE_IMPLEMENTATION_PACK`. Not a Git repository. Holds specification files only. |
| Implementation repository | `Documents\novel-intelligence-engine`, created in this phase with `git init -b main`. It did not exist before. |
| Git state | Branch `main`, no commits. `git status --short` shows only the new `docs/` tree. No pre-existing user work in this repository. |
| Pack contents | Blueprint, 8 files of the autonomous-writing addendum, `00_EXISTING_REPOS_AUDIT.md`. Copied unchanged into `docs/spec/`. The originals in Downloads were not modified in this phase. |

## 2. Existing application, tests, Docker, database, LLM integration

| Area | Finding |
|---|---|
| Application code | None. Greenfield. Blueprint §3 structure applies. |
| Tests | None. |
| Docker / Compose | None in this repository. |
| Database and migrations | None. |
| LLM / provider integration | None in this repository. |

## 3. Related local project (read-only reference)

`Documents\truyen` ("Truyện Dịch Việt") is a separate FastAPI + SQLite/Neon app with Piaotia/Biquge crawlers and DeepSeek translation. Its database holds 37 novels, none of them 蛊真人. During the earlier prior-art audit its SQLite file was opened read-only (`immutable=1`) to list table names and novel titles. Nothing was written. It has uncommitted changes of its own. NIE does not depend on it, does not copy its `.env`, and does not share its schema.

## 4. Upstream and prior-art repositories

See `docs/spec/00_EXISTING_REPOS_AUDIT.md`. No upstream repository is forked, cloned or vendored. No repository found implements the evidence-backed, bitemporal NIE design. Licensing rules for borrowing ideas are recorded there (no-license and AGPL: ideas only).

## 5. Host environment (observed 2026-12-06)

| Component | Observed |
|---|---|
| OS | Windows 11 Pro 10.0.26300 |
| RAM | 15.6 GB physical |
| GPU | Intel UHD Graphics only. No discrete GPU, no CUDA. Matches the blueprint's fixed decision. |
| Disk | 174 GB free on `C:` |
| Git | 2.56.1.windows.1 |
| Python | 3.14.6 (only interpreter found by the `py` launcher) |
| uv | 0.12.5 (can provision other Python versions if a dependency has no 3.14 wheel) |
| Node / npm | v26.13.0 / 11.20.0 |
| Docker | Client 29.7.2, Compose v5.5.0. The daemon was not running at first check (pipe `dockerDesktopLinuxEngine` missing). Docker Desktop was started during Phase 0 and the daemon then reported server 29.7.2, 8 CPUs, about 7.6 GB memory for the WSL2 VM. |
| WSL | Version 2, default distribution `docker-desktop` |

The Docker VM sees about 7.6 GB, so the blueprint §2.1 container caps (Postgres 2–3 GB, worker 1.5–2 GB, API under 0.8 GB, Redis under 0.3 GB) fit inside it with little headroom. Do not raise them without measuring.

## 6. Risks and conflicts

| Risk | Impact | Handling |
|---|---|---|
| Python 3.14 is new. Some compiled dependencies may lack wheels. | Install failures | Phase 1 verifies the dependency set installs. Fallback: `uv` provisions Python 3.13 and the project pins `requires-python` accordingly. The Docker image uses a stable slim Python regardless. |
| 15.6 GB RAM shared with Docker/WSL2 | Memory pressure | Caps from blueprint §2.1 in Compose. Measure before raising limits. |
| No LLM API key or provider chosen | Real extraction and writing cannot be exercised end to end | All pipelines run against a deterministic mock provider in tests. A real provider needs the user's key in `.env` (never in chat or Git). |
| No embedding provider chosen | Semantic retrieval unavailable | Embeddings are optional. Full-text and structured retrieval work without them. |
| No source text of the first test novel supplied yet | No real-novel evaluation | Synthetic, lawful fixtures for all automated tests. Real text is user-supplied later and stays outside Git. |
| Blueprint (human approval for canon) conflicts with the autonomous addendum | Ambiguity | Resolved in ADR-011. Source canon is immutable. Generated canon is committed autonomously after gates. |

## 7. Recommended implementation path

Greenfield modular monolith as in blueprint §3, with the deviations recorded in `docs/architecture/ARCHITECTURE.md` and ADR-010 (persisted state machine and Postgres-backed durable jobs instead of LangGraph and an external worker framework). Phases follow blueprint §19 and addendum Phases B to G, as agreed with the user.
