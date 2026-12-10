# ADR-006: Evidence-backed canon with confirmed / inferred / hypothesis separation

**Status:** Accepted, 2026-12-06

## Context
A fluent but unsupported answer is a failure. Interpretation must stay distinguishable from stated fact.

## Decision
Every claim, event, relation and state assertion has evidence spans, or an explicit reason it has none. Statuses: `confirmed`, `inferred`, `hypothesis`, `rejected`. Confirmation requires supporting evidence and passes the project's review policy (auto-accept threshold or reviewer decision, configurable). A hypothesis never becomes confirmed without a recorded review decision. Rejected items stay for audit. Confidence is labelled as a model heuristic, not a calibrated probability.

## Alternatives
Single "fact" table with no status: cannot separate inference from source text.

## Consequences
Extra review workload in exchange for traceability. Answers show which parts are confirmed and which are inferred.

## Revisit when
Calibration data justifies auto-accept thresholds per claim type.
