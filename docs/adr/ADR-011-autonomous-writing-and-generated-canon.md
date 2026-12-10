# ADR-011: Autonomous writing and generated canon

**Status:** Accepted, 2026-12-06. Supersedes writing-related requirements in the original blueprint where they conflict.

## Context
The addendum requires fully autonomous long-horizon novel creation. The blueprint required human approval for each draft and direction.

## Decision
1. Two project kinds: Analysis Project (immutable sources, derived knowledge) and Writing Project (own versioned generated canon). Generated canon and source canon are never mixed in one table or status field.
2. Autonomy mode `FULL` is the default. The loop is plan, draft, evaluate, revise, commit, update memory, re-plan, repeat.
3. A chapter becomes canon only through one atomic, idempotent commit: selected candidate, hard gates passed, snapshot not stale, immutable `chapter_version`, canon events and facts, state transitions, threads, new snapshot, pointer advance. Any failure rolls back.
4. Evaluation uses four layers: deterministic validators, evidence-backed continuity verifier, independent critics, pairwise selector with anonymized candidates. Hard gates override weighted scores. Revision and recovery loops are bounded.
5. The Canon Curator proposes typed updates. A deterministic service validates and commits them.
6. Retcons create a new branch or version. History is never erased.
7. Execution stops safely on budget exhaustion, provider outage, missing configuration, unhealthy database, user pause or cancel, or a safety block. Pause happens at checkpoints.
8. Reference-inspired projects use abstract craft and factual constraints only. No long passages copied. No exact style imitation of a named author. Nothing is published or sent outside the local workspace automatically.
9. Quality scores are estimates. Human feedback is calibration data and preference context, not model training.

## Alternatives
Keep human approval per chapter: contradicts the product requirement. Allow drafts to update state: corrupts memory when a draft is rejected.

## Consequences
Quality depends on evaluator design and calibration, so reports carry uncertainty and rubric versions. Budgets are enforced before spending.

## Revisit when
Calibration against human readers shows systematic evaluator bias, or approval gates are requested per project.
