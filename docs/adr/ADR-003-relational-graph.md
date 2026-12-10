# ADR-003: Relational graph representation before a graph database

**Status:** Accepted, 2026-12-06

## Context
Entities, events and threads form a graph, but queries are mostly bounded (chapter cutoffs, entity neighborhoods, causal chains of limited depth).

## Decision
Represent the graph with edge tables (`entity_relations`, `event_relations`, `event_participants`, `thread_events`) in PostgreSQL. Use recursive CTEs for bounded traversal.

## Alternatives
Neo4j or similar: extra service, second consistency domain, no demonstrated need.

## Consequences
Temporal and evidence constraints stay in the same transactions as everything else.

## Revisit when
Multi-hop traversals dominate workloads and recursive CTEs miss latency targets on real data.
