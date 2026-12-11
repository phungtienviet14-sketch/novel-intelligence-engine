# ADR-010: Persisted state machine and PostgreSQL job queue

**Status:** Accepted, 2026-12-06

## Context
The blueprint suggests LangGraph and "Redis + one worker framework". The addendum (05) allows an equivalent persisted state machine if checkpoint, retry, resume and idempotency are preserved. Python 3.14 is new and wheel coverage of large frameworks is uncertain.

## Decision
- Workflows are explicit state machines: typed node inputs and outputs, status persisted per node, transitions validated by a table of legal moves. Domain logic does not depend on any workflow library.
- The job queue is a PostgreSQL table claimed with `FOR UPDATE SKIP LOCKED`, with lease expiry, attempt counts and bounded retries.
- Redis provides the cross-process LLM concurrency semaphore (lease-based), rate limiting, cache and wake-up notifications. Losing Redis never loses work, it only delays it.

## Alternatives
LangGraph checkpointer: workable but adds dependency risk. Celery/RQ/arq: second source of truth for job state.

## Consequences
Fewer dependencies and one transactional store. We own the queue code and must test lease recovery.

## Revisit when
Workflow complexity or throughput justifies a dedicated engine.

## Amendment, 2026-12-11 (OD-07)
Redis is removed. Nothing used it beyond a health check: one worker process bounds its own concurrency, and everything durable is in PostgreSQL. It comes back only if a second process that calls models needs a shared limit.
