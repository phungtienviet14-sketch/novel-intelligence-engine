# 06 — API, Data Model, and User Interface Requirements

## 1. Domain separation

Preserve the original NIE analysis model and add a dedicated Writing Project domain. Reuse common project, LLM, job, and provenance infrastructure only where the semantics genuinely match.

A Writing Project may optionally reference an Analysis Project, but generated canon and source canon must remain separate.

## 2. Required entities

Names are conceptual; Claude Code may map them to an existing naming convention if all fields/relationships remain represented.

### `writing_projects`

- `id`, `name`, `slug`, `status`
- `creation_type` (`ORIGINAL`, `CONTINUATION_OF_USER_OWNED_WORK`, `REFERENCE_INSPIRED`)
- `based_on_analysis_project_id` nullable
- `language`, `genre_profile`, `audience_profile`
- `autonomy_mode` default `FULL`
- `current_chapter_number`, `current_story_branch_id`
- `budget_policy_json`, `quality_profile_id`
- `created_at`, `updated_at`

### `writing_briefs`

- `id`, `writing_project_id`, `brief_version`
- `seed`, `constraints_json`, `creative_preferences_json`
- `target_scale`, `completion_preferences_json`
- `created_at`

### `story_bible_versions`

- `id`, `writing_project_id`, `version`
- `premise_json`, `themes_json`, `world_bible_json`
- `character_bible_json`, `voice_profile_json`
- `global_spine_json`, `source_context_refs_json`
- `created_by_run_id`, `created_at`

### Planning entities

- `story_arcs`: arc identity, order, purpose, status, start/end conditions.
- `story_arc_plan_versions`: versioned plan payload and decision rationale.
- `chapter_plans`: chapter number/order, chapter contract, plan version, status.
- `scene_plans`: chapter plan, scene order, beats, goals, expected state changes.
- `rolling_horizon_versions`: current near-term plan and plan diffs.

### Draft/evaluation entities

`draft_candidates`:

- `id`, `writing_project_id`, `chapter_plan_id`, `candidate_label`
- `draft_text` or storage pointer, `draft_hash`, `revision_round`
- `based_on_state_snapshot_id`, `context_hash`, `model_invocation_ids`
- `status`, `created_at`

`evaluation_reports`:

- `id`, `draft_candidate_id`, `evaluator_role`, `provider_model`
- `rubric_version`, `dimension_scores_json`, `hard_gates_json`
- `strengths_json`, `issues_json`, `recommendations_json`
- `confidence`, `created_at`

`candidate_comparisons`:

- candidate IDs, anonymized order, evaluator, winner, rationale, confidence.

`revision_tasks`:

- target draft, revision round, structured issues, preserve list, constraints, status.

### Generated canon and state entities

- `chapter_versions`: immutable committed chapter version and manuscript text/storage pointer.
- `generated_canon_events`: typed events tied to committed chapter versions.
- `generated_canon_facts`: confirmed generated-story facts with validity intervals.
- `character_state_assertions`: temporal state and source chapter reference.
- `character_knowledge_assertions`: what each character knows/believes/suspects and when.
- `story_state_snapshots`: immutable snapshot of current story state.
- `narrative_threads`: thread identity, status, setup, stakes, closure criteria.
- `foreshadowing_items`: planted clue, setup reference, payoff status and reference.
- `decision_ledger`: major autonomous choices and rationale.
- `retcon_proposals`: proposed corrections/branches and impact analysis.

### Workflow entities

- `generation_runs`: autonomous session, status, budget, start/end, stop reason.
- `workflow_checkpoints`: graph/state checkpoint and schema version.
- `agent_runs`: logical role, task, model invocation, artifacts, status.
- `model_invocations`: provider usage, token counts, cost, latency, errors.
- `quality_events`: trend data by chapter, arc, dimension, and rubric version.

## 3. Key invariants

1. Each row is scoped to one Writing Project unless explicitly global.
2. Generated canon rows reference a committed `chapter_version_id`.
3. Uncommitted drafts cannot update active story state.
4. `chapter_versions` and decision history are immutable; edits create a new version.
5. Every draft references the exact story-state snapshot and chapter-plan version used to produce it.
6. A chapter can be committed only once per branch/sequence position, with idempotency protection.
7. Source `AnalysisProject` data is never updated by the writing commit service.
8. A current story-state snapshot must be derived from committed canon only.
9. A future plan or intended event must not be queried as though it already happened.
10. All context/evidence references must belong to the current project or an explicitly authorized reference project.

## 4. Suggested API endpoints

Use `/api/v1` and follow existing API conventions. Minimum autonomous writing endpoints:

```text
POST   /api/v1/writing-projects
GET    /api/v1/writing-projects
GET    /api/v1/writing-projects/{writing_project_id}
PATCH  /api/v1/writing-projects/{writing_project_id}

POST   /api/v1/writing-projects/{id}/briefs
POST   /api/v1/writing-projects/{id}/bootstrap-story
GET    /api/v1/writing-projects/{id}/story-bible
GET    /api/v1/writing-projects/{id}/plans

POST   /api/v1/writing-projects/{id}/autonomous-runs
GET    /api/v1/autonomous-runs/{run_id}
POST   /api/v1/autonomous-runs/{run_id}/pause
POST   /api/v1/autonomous-runs/{run_id}/resume
POST   /api/v1/autonomous-runs/{run_id}/cancel

GET    /api/v1/writing-projects/{id}/chapters
GET    /api/v1/writing-projects/{id}/chapters/{chapter_number}
GET    /api/v1/writing-projects/{id}/chapters/{chapter_number}/candidates
GET    /api/v1/draft-candidates/{draft_id}/evaluations
GET    /api/v1/writing-projects/{id}/decision-ledger
GET    /api/v1/writing-projects/{id}/quality-trends
GET    /api/v1/writing-projects/{id}/story-state
GET    /api/v1/writing-projects/{id}/threads
GET    /api/v1/writing-projects/{id}/foreshadowing

POST   /api/v1/writing-projects/{id}/feedback
POST   /api/v1/writing-projects/{id}/budget-policy
POST   /api/v1/writing-projects/{id}/export
```

Do not create endpoints that expose secrets, provider credentials, or unrestricted filesystem access.

## 5. User interface

The UI should make autonomy visible and controllable without requiring the user to approve routine steps.

### 5.1 Writing Project setup

- Project name and creative seed.
- Creation type.
- Optional reference Analysis Project.
- Language, genre, audience, intended scale.
- Broad narrative preferences.
- Full autonomy toggle (default on for this specification).
- Quality profile and cost budget.
- Provider/model profile selection (use configured aliases, not raw API keys).

### 5.2 Autonomous run dashboard

Show:

- Overall run state and current stage.
- Current arc/chapter/scene.
- Latest committed chapter.
- Planned next chapters.
- Draft/evaluation/revision status.
- Quality trend by dimension.
- Token/cost usage and budget remaining.
- Current warnings, blocked reasons, retries, and provider health.
- Pause, resume, stop, and safe rollback/branch controls.

### 5.3 Chapter workspace

Tabs or panels:

- Final committed chapter.
- Alternative candidates and revision history.
- Chapter contract and scene plan.
- Evaluator scorecards and cited issues.
- Continuity report.
- State changes committed by this chapter.
- Foreshadowing/thread progress.

### 5.4 Story management views

- Story Bible.
- World rules and glossary.
- Character profiles and state timeline.
- Arc and chapter roadmap.
- Narrative threads and mysteries.
- Foreshadowing/payoff map.
- Decision ledger.
- Quality and continuity trends.

### 5.5 User feedback

Allow the user to:

- Rate a chapter or selected passage.
- Mark “too slow,” “too predictable,” “character felt wrong,” “strong emotional impact,” etc.
- Add free-text preferences.
- Pin a hard constraint.

Feedback should influence future planning and rubric context, but not rewrite committed chapters automatically. For a requested correction to an existing chapter, create a new version/branch and run impact checks.

## 6. API security and local operation

- Keep API credentials server-side in environment/secret storage.
- Bind local-only services to localhost by default.
- Do not expose arbitrary file paths through endpoints.
- Validate file and project ownership for every request.
- Enforce project isolation in database queries.
- Protect against cross-site request forgery and insecure local endpoints if authentication is enabled.
- Record all pause/resume/cancel/rollback operations in an audit log.

## 7. Storage strategy

- Manuscript drafts and final chapters may be stored in PostgreSQL initially if size is manageable; otherwise store files in a managed local project directory and keep content hashes/metadata in PostgreSQL.
- Original imported novels remain in the immutable source area.
- Generated manuscript files remain under a separate writing-project directory.
- Redis holds queue/cache data only; durable run state and checkpoints live in PostgreSQL or another persistent checkpoint store.
- Backup database, writing-project files, prompt versions, and model profiles together so a restore is consistent.
