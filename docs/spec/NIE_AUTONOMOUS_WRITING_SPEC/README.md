# NIE Autonomous Writing Specification Pack

This pack extends the original `NIE_TECHNICAL_BLUEPRINT_FOR_CLAUDE.md` with the autonomous novel-creation subsystem.

## Files

| File | Purpose |
|---|---|
| `00_START_HERE_FOR_CLAUDE.md` | The execution contract and instructions Claude Code should read first. |
| `01_AUTONOMOUS_WRITING_PRODUCT_SPEC.md` | Product behavior, full-autonomy contract, project separation, and user journey. |
| `02_STORY_ARCHITECTURE_AND_LONG_HORIZON_PLANNING.md` | Story Bible, global spine, arc/chapter/scene planning, rolling horizon, and ending design. |
| `03_GENERATION_EVALUATION_REVISION_ENGINE.md` | Multi-role evaluation, rubric, hard gates, candidate selection, revision loops, and calibration. |
| `04_STORY_CANON_STATE_AND_CONTINUITY.md` | Generated canon, atomic chapter commits, character state, knowledge state, timeline, and retcons. |
| `05_AGENT_ORCHESTRATION_AND_MODEL_ROUTING.md` | Agent roles, resumable workflow, API model routing, concurrency, budget, and recovery. |
| `06_API_DATA_MODEL_AND_UI.md` | Database concepts, API endpoints, UI views, project isolation, and storage. |
| `07_TESTING_ACCEPTANCE_AND_IMPLEMENTATION_ROADMAP.md` | Unit/integration/evaluation/E2E tests, phased build plan, and Definition of Done. |

## How to give this to Claude Code

1. Put the original `NIE_TECHNICAL_BLUEPRINT_FOR_CLAUDE.md` and this whole folder in the root of the NIE workspace, or put the folder under `docs/specs/NIE_AUTONOMOUS_WRITING_SPEC/` and adjust the paths in the first prompt.
2. Ask Claude Code to read `00_START_HERE_FOR_CLAUDE.md` first, then all the remaining files, and follow its mandatory workspace-audit procedure.
3. Do not ask Claude Code to build all phases in one unreviewed operation. It must audit, propose a migration/implementation plan, then implement in phases with tests and reports.

## Important design decision

“Fully autonomous” means that routine creative decisions, drafting, evaluation, revision, chapter commit, state updates, and progression to the next chapter do not wait for human approval. It does **not** mean unlimited API spending, infinite retry loops, modification of imported source works, or external publication without user action.

The original analysis corpus remains immutable. Each generated novel has a separate, versioned canon. Only a chapter that passes the configured quality and continuity gates can be committed to that generated canon.
