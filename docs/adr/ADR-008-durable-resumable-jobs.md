# ADR-008: Durable analysis jobs and resumable multi-pass workflow

**Status:** Accepted, 2026-12-06

## Context
Analysis of a long novel takes many LLM calls over hours. Processes and containers will restart.

## Decision
Work is split into idempotent units with a stable fingerprint over scope, input hash, prompt version, schema version and model profile. Each unit and each run has persisted status in PostgreSQL. Completed units are skipped on rerun. Expensive and state-changing steps write checkpoints. Abandoned jobs are recovered through leases and visibility timeouts. Provider timeouts check for an existing invocation record before retrying. Raw model output, validated output and validation outcome are all stored.

## Alternatives
In-memory pipelines: lose progress. Re-running everything on failure: wastes money.

## Consequences
Restarts do not duplicate completed work. Storage of raw outputs grows and is covered by retention policy.

## Revisit when
Throughput needs more than one worker host.
