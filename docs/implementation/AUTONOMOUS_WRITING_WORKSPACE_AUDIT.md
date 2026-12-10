# Autonomous Writing Workspace Audit

**Date:** 2026-12-06
**Spec:** `docs/spec/NIE_AUTONOMOUS_WRITING_SPEC/` (Phase A deliverable).

## 1. What exists

Nothing implemented. The blueprint's original writing workflow (§6 endpoints under `/projects/{id}/writing/...`, §11 supervised pipeline) exists only as specification. There is no old writing schema, API or data to migrate. Source-analysis behavior is also not built yet, so nothing needs protecting at runtime. The immutability and isolation rules are enforced from the first migration.

## 2. Mapping from the blueprint's writing concepts to the addendum domain

| Blueprint concept | Addendum entity or rule | Note |
|---|---|---|
| `POST .../writing/briefs` | `writing_briefs` under a `writing_projects` row | Brief belongs to a Writing Project, not an Analysis Project. |
| `.../briefs/{id}/options` (2–4 plot directions, user picks) | Premise candidates and arc alternatives, selected by the evaluation framework | Selection is autonomous and logged in `decision_ledger`. |
| `.../briefs/{id}/outline`, scene plan | `chapter_plans`, `scene_plans`, `rolling_horizon_versions` | Versioned, never silently rewritten. |
| `.../briefs/{id}/draft` | `draft_candidates` | Candidates stay candidates until selected and committed. |
| `.../drafts/{id}/review` | `evaluation_reports`, `candidate_comparisons`, `revision_tasks` | Four evaluation layers from addendum 03. |
| "Human approval required for canon" | Atomic chapter commit after hard gates and quality threshold | Superseded for generated canon by ADR-011. Review queue remains for source-analysis assertions. |
| "Drafts do not mutate canon" | Kept | Drafts never touch generated canon until commit. |
| "Record snapshot and prompt/model version for every draft" | Kept | `based_on_state_snapshot_id`, `context_hash`, `model_invocation_ids`, prompt and schema versions. |
| Narrative profile (§11.3) | `story_bible_versions.voice_profile_json` | Broad craft traits only. No exact author imitation. |

## 3. Schema gaps and shared infrastructure

All entities in addendum 06 §2 are new tables. Shared tables will be generalized instead of duplicated:

| Shared table | Change |
|---|---|
| `model_invocations` | Scope columns: `scope_type` (`analysis_run`, `agent_run`, `other`) plus nullable `analysis_run_id`, `agent_run_id`. Project id always present. |
| `jobs` | One durable queue for analysis passes and writing workflow nodes. |
| `workflow_checkpoints` | Used by writing runs. Analysis runs use `analysis_run` checkpoints. |

Planned migration sequence (one Alembic revision per phase): `0001` foundation, `0002` ingestion, `0003` LLM and jobs, `0004` knowledge, `0005` retrieval, `0006` writing domain, `0007` planning, `0008` drafting and evaluation, `0009` canon and snapshots, `0010` runs and budgets. Every revision has a tested downgrade.

## 4. Reconciliation points (recorded in ADR-011)

1. Source corpus is read-only. Writing never mutates it.
2. Generated canon is versioned, append-only in decision history, and committed only via the commit service.
3. Autonomous mode is the default. Pause/resume/cancel, budgets and provider health gate execution.
4. Reference-inspired projects use abstract craft traits and constraints. No long passages copied. No exact imitation of a named author's prose.
5. Quality scores are estimates. Hard gates override averages.

## 5. Implementation plan

| Phase | Files and modules (under `packages/nie_core/writing/` unless noted) | Risks | Tests |
|---|---|---|---|
| 6 Domain model | `models` (in `nie_core/db/models/writing.py`), `repository`, `schemas`, migration `0006` | Table sprawl; project isolation leaks | CRUD, isolation, immutability (no update of committed rows) |
| 7 Story architect | `architect`, `planning`, prompts in `prompts/writing/` | Plans that ignore the spine | Synthetic brief creates versioned bible and plan; decisions logged |
| 8 Draft/eval loop | `context`, `writer`, `critics`, `validators`, `selector`, `revision` | Evaluator gaming, score inflation, unbounded loops | Forced-bad draft rejected; hard gate beats average; bounded rounds |
| 9 Canon commit | `commit`, `curator`, `state`, `threads` | Partial commit, stale snapshot | Atomic rollback; idempotent commit; uncommitted never updates state |
| 10 Runner | `runner`, `budget`, `control` | Runaway spend, lost progress on restart | Multi-chapter run, restart resume, budget stop |
| 11 UI | `apps/web` | Scope | Operate a short story entirely through UI |

## 6. Rollback strategy

- Code: Git history. Work is on `main` of a new repository, so there is no user work to protect.
- Schema: each Alembic revision has a downgrade, verified in tests against a scratch database.
- Data: PostgreSQL data lives in a named Docker volume. Backup and restore procedure is delivered in Phase 11. No destructive database command is run against a database the user has filled with data.
