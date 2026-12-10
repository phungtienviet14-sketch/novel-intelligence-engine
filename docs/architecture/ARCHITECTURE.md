# NIE Architecture

**Status:** Phase 0 baseline, 2026-12-06. Decisions are recorded as ADRs in `docs/adr/`.

## 1. Purpose

NIE is a local-first, multi-project system that (a) turns long-form fiction and related materials into an evidence-backed, time-aware knowledge base, and (b) autonomously writes new novels in separate Writing Projects whose canon is committed chapter by chapter after quality gates.

Two domains share infrastructure but never share canon:

| Domain | Owns | Mutability |
|---|---|---|
| **Analysis Project** (`novel_projects`) | Source files, revisions, chapters, passages, evidence, extracted entities, events, states, knowledge, threads | Source is immutable. Derived knowledge is append-oriented with review. |
| **Writing Project** (`writing_projects`) | Brief, story bible, plans, draft candidates, evaluations, generated canon, state snapshots, decision ledger | Generated canon changes only through the atomic chapter-commit transaction. |

A Writing Project may reference an Analysis Project for research. It never writes to it.

## 2. Runtime topology

```text
Browser (React + TS)  --->  API (FastAPI, :8000)  --->  PostgreSQL 16 + pgvector (:5432)
                                  |                         ^
                                  v                         |
                              Redis (:6379)  <---  Worker (python -m nie_worker.main)
                                                            |
                                                            v
                                                   External LLM / embedding APIs
```

- One Docker image runs both `api` and `worker` with different commands.
- All published ports bind to `127.0.0.1`.
- PostgreSQL holds all durable state: domain data, jobs, run state, checkpoints.
- Redis holds only recoverable data: the global LLM concurrency semaphore, rate-limit counters, wake-up notifications, caches.
- Source files live on the local filesystem under `data/originals/` (read-only after import). Generated manuscripts export under `data/exports/`.

## 3. Layers and module boundaries

| Layer | Package | Rule |
|---|---|---|
| HTTP | `apps/api/src/nie_api` | Thin routers. Validation, auth-free local mode, DTO mapping. No domain logic. |
| Domain and services | `packages/nie_core/*` | All business logic. Imports no FastAPI. |
| Persistence | `nie_core.db` | SQLAlchemy 2.x models, sessions, repositories. Every project-scoped query filters by project id. |
| LLM | `nie_core.llm` | One `LLMGateway`. Providers behind an interface. Budget, redaction, usage capture, global semaphore. No provider code elsewhere. |
| Jobs | `nie_core.jobs` | Durable queue in PostgreSQL, leases, checkpoints, idempotency. |
| Analysis | `nie_core.ingestion`, `parsing`, `extraction`, `entity_resolution`, `temporal`, `narrative` | Task-specific passes with typed outputs and persisted raw and validated output. |
| Retrieval | `nie_core.retrieval`, `reasoning` | Hybrid plan: exact, full-text, vector, entity, event, thread. Evidence-first answers. |
| Writing | `nie_core.writing` | Story architect, planners, writer, critics, selector, canon curator proposal, commit service, runner. |
| Worker | `workers/src/nie_worker` | Process entry point. Claims jobs, runs handlers, heartbeats. |

Prompts live in `prompts/` with explicit version headers. Model aliases and prices live in `configs/`.

## 4. Deviations from blueprint §3 and §2

| Blueprint | Implementation | Reason |
|---|---|---|
| `packages/nie_core/<module>/` | Same path. Import path `nie_core.<module>`. Package roots are put on `PYTHONPATH` (`packages`, `apps/api/src`, `workers/src`). | No multi-root editable install needed. Works the same in Docker. |
| LangGraph for workflows | Explicit persisted state machine (ADR-010) | Addendum 05 allows an equivalent. Fewer moving parts, fully testable, no dependency on node internals. |
| Redis + a worker framework | PostgreSQL job table with `FOR UPDATE SKIP LOCKED` leases. Redis for the semaphore and notifications (ADR-010) | Durability and resume come from PostgreSQL, which is already required. |
| LiteLLM behind the interface | Internal gateway with `httpx` adapters (OpenAI-compatible, Anthropic Messages) and a mock. A LiteLLM adapter can be added without touching callers (ADR-004). | Avoids a heavy dependency tree on a new Python version. |

## 5. Data and invariants

1. Every project-scoped row carries its project id (`novel_id` or `writing_project_id`). Cross-project reads require an explicit, authorized reference.
2. Source revisions are immutable. Same file hash is never imported twice for the same source. Different editions are never merged.
3. Every extracted claim, event, relation and state assertion has evidence spans or an explicit reason it has none.
4. Status values are `confirmed`, `inferred`, `hypothesis`, `rejected`. A hypothesis never becomes confirmed silently (ADR-006).
5. Valid time (story coordinate) and transaction time (`recorded_at`, `superseded_at`) are separate. History is append-oriented (ADR-007).
6. Retrieval for a story point never returns evidence later than that point.
7. Uncommitted draft candidates never change generated canon or state snapshots (ADR-009, ADR-011).
8. A chapter commits at most once per branch and position, protected by an idempotency key.
9. LLM output is untrusted until schema validation and the relevant checks pass. At most one repair attempt.
10. Source text and API keys are not logged. External transmission of source text is opt-in per project.

## 6. Concurrency and resource budget

Global limits (enforced across API and worker processes through the Redis semaphore): 2 concurrent LLM calls, 1 deep-reasoning workflow, 2 extraction workers, 2 parser workers, 1 active analysis project. Container caps follow blueprint §2.1. The Docker VM currently exposes about 7.6 GB, so caps are not raised without measurement.

## 7. Phase map

| Phase | Content | Spec reference |
|---|---|---|
| 0 | Audit, architecture, ADRs | Blueprint §19 P0, addendum Phase A |
| 1 | API, PostgreSQL, Redis, migrations baseline | P1 |
| 2 | Multi-source ingestion | P2 |
| 3 | LLM gateway, jobs, extraction | P3 |
| 4 | Knowledge and temporal model | P4 |
| 5 | Retrieval, reasoning, evaluation | P5 |
| 6 | Writing domain model | Addendum B |
| 7 | Story architect and planning | Addendum C |
| 8 | Draft, evaluate, revise loop | Addendum D |
| 9 | Canon commit and memory | Addendum E |
| 10 | Continuous runner | Addendum F |
| 11 | UI and hardening | P7, Addendum G |

The supervised writing scaffold in blueprint Phase 6 is not built separately. The autonomous subsystem replaces it (ADR-011).

## 8. ADR index

| ADR | Title |
|---|---|
| 001 | Modular monolith for v1 |
| 002 | PostgreSQL + pgvector as canonical and vector store |
| 003 | Relational graph before a graph database |
| 004 | API-first model execution |
| 005 | Multi-source, immutable source revisions |
| 006 | Evidence-backed canon with confirmed/inferred/hypothesis |
| 007 | Bitemporal story state and character knowledge |
| 008 | Durable analysis jobs and resumable workflows |
| 009 | Drafts separate from canon |
| 010 | Persisted state machine and PostgreSQL job queue |
| 011 | Autonomous writing and generated canon |
