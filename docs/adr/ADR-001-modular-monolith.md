# ADR-001: Modular monolith for v1

**Status:** Accepted, 2026-12-06

## Context
Single-user Windows desktop with 16 GB RAM, no GPU. Operational simplicity matters more than independent scaling.

## Decision
One repository, one shared domain package (`nie_core`), two processes from one image: `api` and `worker`. Modules communicate by function calls and the database, not by network.

## Alternatives
- Microservices per layer (ingestion, extraction, writing): high RAM and operational cost, no benefit at this scale.
- Single process only: blocks the API during long jobs.

## Consequences
Simple deployment and debugging. Module boundaries must be enforced by convention and tests (domain code does not import FastAPI, provider code stays in `nie_core.llm`).

## Revisit when
A module needs independent scaling or a separate team owns it, or memory limits force process separation.
