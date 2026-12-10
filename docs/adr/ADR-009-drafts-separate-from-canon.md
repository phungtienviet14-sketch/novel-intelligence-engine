# ADR-009: Writing drafts are separate from canon

**Status:** Accepted, 2026-12-06. Amended by ADR-011 (approval rule).

## Context
Generated plans and drafts are proposals, not facts.

## Decision
Drafts, plans, options and evaluator opinions are stored as candidates and never change canon or state. Canon changes only through a commit operation. The blueprint's "human approval required" rule is kept for source-analysis assertions (review queue). For generated canon it is replaced by automated commit gates and optional human oversight (ADR-011).

## Alternatives
Writing straight into canon: contaminates memory with rejected material.

## Consequences
Every draft records the snapshot, plan version, context hash, prompt and model versions used.

## Revisit when
Never for the separation itself. The approval policy is configurable per writing project.
