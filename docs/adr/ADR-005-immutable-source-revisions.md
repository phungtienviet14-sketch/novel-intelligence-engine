# ADR-005: Multi-source, immutable source revisions

**Status:** Accepted, 2026-12-06

## Context
A project can have an original, translations and alternate editions. Chapter numbers differ across them and texts can conflict.

## Decision
`novel_projects` own `novel_sources`, which own `source_revisions`. Each revision stores a copy of the imported file under the data root (relative path), its SHA-256 and size. Revisions are never edited. A new file is a new revision. Chapters and passages belong to one revision and are identified by revision plus chapter key. Cross-edition correspondence is stored in alignment tables with a method and confidence, never by merging text. API inputs never carry arbitrary absolute paths.

## Alternatives
One merged canonical text: loses provenance and hides edition conflicts.

## Consequences
Re-import of the same hash is a no-op. Evidence always resolves to one revision and character range.

## Revisit when
Large-corpus storage needs deduplication across revisions.
