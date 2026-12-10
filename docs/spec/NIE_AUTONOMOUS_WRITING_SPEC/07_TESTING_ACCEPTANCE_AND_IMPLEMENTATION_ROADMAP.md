# 07 — Testing, Acceptance Criteria, and Implementation Roadmap

## 1. Purpose

The autonomous writing subsystem is not complete merely because a button produces text. It must prove that it can plan, generate, critique, revise, commit, remember, recover, and continue without corrupting story state or exceeding configured budgets.

## 2. Test layers

### 2.1 Unit tests

Test:

- chapter/scene plan schemas;
- rubric calculations and hard-gate precedence;
- candidate selection rules;
- revision-loop limits;
- story-state transition application;
- temporal and character-knowledge queries;
- idempotency keys;
- budget calculations;
- workflow transition legality;
- canon commit transaction behavior.

### 2.2 Integration tests

Test:

- provider adapter with mocked API responses;
- structured output validation and one repair attempt;
- worker queue and global concurrency enforcement;
- checkpoint persistence and restart recovery;
- atomic chapter commit and rollback on DB failure;
- model timeout/retry and provider fallback;
- project-level isolation;
- local file export and backup.

### 2.3 Evaluation tests

Build small, lawful, project-independent synthetic test stories. Do not include a full copyrighted novel in the repository.

Test whether the engine:

- notices a character cannot know a secret yet;
- prevents a character from being in two distant places at the same time;
- prevents an ability being used before acquisition or setup;
- notices a missing causal prerequisite;
- preserves a seeded mystery without prematurely revealing it;
- tracks clue setup and payoff;
- catches a character decision that conflicts with established motivation unless a credible change is shown;
- detects repetitive chapter openings/endings and repeated scene structures;
- distinguishes an intentional unreliable narration from a true contradiction;
- re-plans forward after a committed chapter deviates from the previous outline;
- ends a story only after closure conditions pass.

### 2.4 End-to-end autonomous tests

Use a short synthetic novel project and mocked or low-cost test model profile:

1. Create Writing Project.
2. Submit brief.
3. Build story bible and plan.
4. Generate chapter 1.
5. Force the first candidate to fail a continuity gate.
6. Verify a revision/alternate is produced.
7. Verify only a passing candidate is committed.
8. Verify story state and decision ledger update.
9. Restart worker/API and verify the run resumes.
10. Generate the next chapter without human approval.
11. Trigger budget exhaustion and verify safe pause.
12. Mark story completion criteria satisfied and verify final audit/export.

## 3. Acceptance criteria by subsystem

### Story architecture

- A short brief can produce a versioned Story Bible.
- The global spine includes a central dramatic question, major turning points, and intended end-state.
- Arc plans include stakes, escalation, transformation, and closure conditions.
- The system plans a rolling horizon and updates it after each committed chapter.
- Plan changes preserve history and record rationale.

### Drafting and evaluation

- Each final chapter has a chapter contract and scene plan.
- Drafts are stored as candidates until selection.
- At least two independent evaluation perspectives are used for commit-critical drafts.
- Continuity issues include evidence references.
- Hard failures cannot be overridden by a high average score.
- Revision loops are bounded.
- Candidate order is anonymized for pairwise evaluation.
- The system records why a candidate was selected.

### Canon and memory

- Only committed chapters update active generated canon.
- Every committed fact links to a chapter version and scene/passage.
- Character knowledge is tracked by story time.
- State snapshots can be reconstructed and compared.
- Retcons create a new version/branch; they do not erase history.
- Imported source projects remain unchanged.

### Autonomy and operations

- Full-autonomy mode does not require per-chapter human approval.
- User can pause/resume/cancel safely.
- Worker restart resumes from a valid checkpoint.
- Provider failures use bounded retries and clear blocked states.
- Hard cost budgets pause work before overspending.
- The run can continue from one committed chapter to the next without Claude Code.

### Quality reporting

- Quality reports show dimension scores, critical defects, uncertainty, and trends.
- Score inflation checks exist.
- The application explains that model scores are estimates, not objective measures of artistic quality.
- User feedback is recorded as preferences and calibration data, not represented as model fine-tuning.

## 4. Operational metrics

Collect at least:

- chapters planned, drafted, revised, committed;
- average revision rounds per chapter;
- hard-gate failure rate;
- weighted quality trend by dimension;
- evaluator disagreement rate;
- continuity defects per 10 chapters;
- repeated phrase/scene-pattern indicators;
- open-thread count and overdue payoff count;
- token use and estimated cost per committed chapter;
- provider error/retry rate;
- worker queue wait time;
- memory and CPU use.

Do not optimize only for higher evaluator scores. Also inspect diversity, reader engagement feedback, story coherence, and repeated-pattern metrics.

## 5. Calibration plan

Before claiming the evaluator is reliable:

1. Create a small benchmark of chapters rated by human readers/editorial reviewers where possible.
2. Compare evaluator rankings with human pairwise preferences.
3. Identify systematic biases by genre, chapter type, and length.
4. Tune dimension weights and thresholds.
5. Freeze a rubric version for a benchmark run; do not change the rubric mid-comparison.
6. Retain old reports with the rubric version that produced them.

The goal is useful guidance and defect detection, not a mathematically objective “literature score.”

## 6. Implementation roadmap

### Phase A — Audit and reconciliation

Deliver:

- `AUTONOMOUS_WRITING_WORKSPACE_AUDIT.md`;
- `ADR-011-autonomous-writing-and-generated-canon.md`;
- mapping from old writing draft tables/APIs to the new Writing Project domain;
- migration and implementation plan.

Acceptance: existing user data and source-analysis behavior remain safe.

### Phase B — Domain model and persistence

Implement Writing Project, Story Bible versions, plans, chapter versions, draft candidates, evaluations, decision ledger, generated canon, state snapshots, and workflow checkpoints.

Acceptance: CRUD and transactional domain tests pass; no uncommitted draft changes canon.

### Phase C — Story Architect and planning

Implement brief processing, premise selection, story bible, global spine, arc plans, chapter contracts, scene plans, rolling horizon.

Acceptance: a synthetic brief creates a coherent, versioned plan with traceable decisions.

### Phase D — Drafting and evaluation loop

Implement writer, critic roles, deterministic validators, pairwise selection, revision tasks, hard gates, bounded loops, quality reports.

Acceptance: a forced-bad draft is rejected/revised and a passing candidate is selected with rationale.

### Phase E — Canon commit and long-horizon memory

Implement atomic chapter commit, generated canon events/facts, state transition, character knowledge, thread/foreshadowing updates, rolling re-plan, retcon branch handling.

Acceptance: committed chapters update state exactly once; uncommitted drafts never do.

### Phase F — Continuous autonomous runner

Implement run control, queueing, pause/resume/cancel, budget enforcement, provider failure recovery, automatic next-chapter progression, completion detection, final audit/export.

Acceptance: end-to-end autonomous test runs several chapters without human approval and resumes after process restart.

### Phase G — UI and production hardening

Implement project setup, autonomous run dashboard, chapter workspace, decision ledger, quality trends, feedback, diagnostics, backup/restore.

Acceptance: a user can operate a complete short autonomous story workflow entirely through the NIE UI, without using Claude Code at runtime.

## 7. Final Definition of Done

The feature is done only when all are true:

1. A new original Writing Project can be created from a short brief.
2. The system autonomously creates a Story Bible and multi-level plan.
3. It drafts one chapter at a time using a current context snapshot.
4. It evaluates drafts through deterministic checks and independent critics.
5. It revises or selects candidates within bounded limits.
6. It commits only passing chapters to generated canon.
7. It updates character state, knowledge, timeline, threads, and plans.
8. It automatically proceeds to the next chapter without per-chapter approval.
9. It can pause/resume/cancel and survive restart.
10. It stops safely at cost/provider/system limits.
11. It detects story completion and generates a final closure report.
12. It preserves full decision, prompt, model, candidate, evaluation, and chapter history.
13. It works for multiple independent novels and does not contain hard-coded Cổ Chân Nhân logic.
14. The source-analysis projects remain immutable.
15. Tests pass and the system runs within the target Windows 16 GB RAM environment under measured test load.
