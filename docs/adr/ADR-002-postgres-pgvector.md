# ADR-002: PostgreSQL + pgvector as canonical and vector store

**Status:** Accepted, 2026-12-06

## Context
Need relational integrity, transactions for atomic commits, full-text search, and vector similarity, with minimal services.

## Decision
PostgreSQL 16 using the `pgvector/pgvector:pg16` image. Extensions: `vector`, `pg_trgm`, `pgcrypto` if needed. Full-text uses the `simple` configuration plus trigram indexes so CJK text is searchable without word segmentation. Embeddings live in a separate table with an unconstrained `vector` column per model alias. No ANN index until measured need.

## Alternatives
- Separate vector database (Qdrant): extra service and consistency problem.
- SQLite: no pgvector, weaker concurrency for workers.

## Consequences
One backup unit. Vector search is an exact scan at first, which is fine for tens of thousands of passages per project.

## Revisit when
Exact vector search exceeds the latency target at real corpus size. Then add HNSW per model alias.
