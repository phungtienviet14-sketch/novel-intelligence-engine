# ADR-007: Bitemporal story state and character knowledge

**Status:** Accepted, 2026-12-06

## Context
Chapter order is not always story chronology. Characters know less than the reader. Corrections must keep history.

## Decision
State and knowledge assertions carry valid time (`valid_from`, `valid_to` as story coordinates, starting with ordered chapter and scene positions) and transaction time (`recorded_at`, `superseded_at`). Corrections supersede, never overwrite. Character knowledge is a separate table from world state, with statuses `knows`, `believes`, `suspects`, `misunderstands`, `does_not_know`, `conceals`. Event chronology is stored separately from chapter position. All retrieval accepts a story-point cutoff and refuses later evidence.

## Alternatives
Latest-value columns on entities: lose history and cannot answer "as of chapter N".

## Consequences
More complex queries and tests, in exchange for temporal correctness. Cutoff and leakage tests are mandatory.

## Revisit when
Non-linear narratives require richer time models than chapter and scene coordinates.
