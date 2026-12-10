# Novel Intelligence Engine (NIE)
## Technical Blueprint & Execution Instructions for Claude Code

**Document version:** 1.0  
**Status:** Implementation specification  
**Target environment:** Windows desktop, 16 GB RAM, no discrete GPU, external LLM APIs  
**Deployment model:** Local-first, Docker Compose  
**Primary goal:** Build a reusable novel-understanding and novel-writing platform. *Cổ Chân Nhân* is the first evaluation project, not a hard-coded special case.

---

# 0. Instructions to Claude Code

You are implementing the Novel Intelligence Engine in the user's existing PC workspace. Treat this document as the implementation contract. Work incrementally, inspect before changing files, and leave the repository in a runnable and testable state.

## 0.1 Mandatory safety rules

1. **Inspect before editing.** Start by identifying the current directory, repository root, Git branch, `git status`, existing project structure, README files, dependency manifests, Docker files, and tests.
2. **Do not overwrite user work.** Never delete, reset, clean, force-checkout, or mass-format existing files unless the user explicitly authorizes it. Do not run `git reset --hard`, `git clean -fd`, or destructive database commands.
3. **Preserve local modifications.** If the repository has uncommitted work, record it in the audit report and work around it. Do not assume the working tree is disposable.
4. **Do not assume a repository is the correct base.** Audit the current workspace first. If evaluating an upstream project, verify its actual source, license, activity, dependencies, architecture, and security posture before cloning or copying code. Do not rely on repository names or descriptions alone.
5. **Do not commit secrets.** Never write real API keys, passwords, tokens, or private URLs into tracked files, logs, test fixtures, screenshots, or generated documentation. Use `.env.example`; ensure `.env` is ignored by Git.
6. **External API disclosure.** Novel excerpts may be sent to third-party LLM and embedding providers. Make this explicit in configuration and documentation. Do not silently transmit document content. Never log full source passages or API secrets by default.
7. **No fake completion.** Do not leave placeholder functions, fake responses, skipped critical tests, or hard-coded sample results while claiming a feature is implemented. Clearly label deferred features.
8. **Run checks after each phase.** Execute relevant tests, lint/type checks, migration checks, and container health checks. Fix regressions before proceeding.
9. **Keep the system modular.** Implement reusable novel/project abstractions. Do not hard-code *Cổ Chân Nhân*, its characters, terminology, chapter count, or world rules into the engine.
10. **Prefer the smallest working architecture.** Do not add Neo4j, Qdrant, Kafka, Kubernetes, a local model runtime, or microservices in v1 unless a demonstrated requirement justifies the added operational cost.

## 0.2 First action: workspace audit

Before implementing, produce `docs/implementation/WORKSPACE_AUDIT.md` containing:

- Current directory and repository root.
- Git branch and `git status --short` output summary.
- Existing application structure and technologies.
- Existing tests and how to run them.
- Existing Docker/Compose configuration.
- Existing database and migrations, if any.
- Existing LLM/provider integration, if any.
- Candidate upstream repositories already present or proposed, including their licenses and what can realistically be reused.
- Risks, conflicts, and recommended implementation path.

If there is already a compatible application, extend it instead of generating a second competing application. If the workspace is empty, create the structure in section 3.

## 0.3 Git workflow

- Create a feature branch such as `feature/nie-foundation` only after checking the current branch and working tree.
- Do not switch branches if doing so would risk losing local changes.
- Commit only when the user has asked for commits or the workspace's established workflow explicitly requires them.
- Keep changes grouped by phase and report the exact files changed.

## 0.4 Execution order

Implement in this order:

1. Workspace audit and architecture decision records.
2. Minimal runnable backend and database infrastructure.
3. Multi-source ingestion and immutable source provenance.
4. Structured extraction and persisted analysis runs.
5. Temporal and narrative knowledge model.
6. Hybrid retrieval and evidence-backed question answering.
7. Evaluation and review workflow.
8. Writing workflow scaffold, only after the knowledge layer is useful.
9. Frontend integration and operational polish.

Do not build a sophisticated writing interface before ingestion, evidence, and query correctness work.

---

# 1. Product definition

## 1.1 What NIE is

NIE is a local-first, multi-project system that converts long-form fictional works and related materials into a structured, evidence-backed narrative knowledge base. It then uses that knowledge base to answer questions, reason about narrative continuity, plan stories, and draft new chapters under human supervision.

The core product is **not** a generic chatbot and **not** a vector database with a chat interface.

The engine must preserve the chain:

`Original source -> parsed passage -> extracted claim/event -> normalized entity/state -> narrative interpretation -> retrieved evidence -> answer or writing decision`

Every important conclusion must be traceable to source evidence or explicitly marked as an inference/hypothesis.

## 1.2 Multi-novel requirement

The system must support multiple independent novel projects. Each project has its own:

- Source documents and source revisions.
- Chapter/scene structure.
- Entity namespace and aliases.
- Canon policy and source authority rules.
- World rules, terminology, and power systems.
- Events, temporal states, relationships, and narrative threads.
- Analysis configuration and prompt versions.
- Optional style/narrative profile.
- Writing projects, drafts, and approved story decisions.

*Cổ Chân Nhân* is simply the first project used to develop and evaluate the engine. A user must be able to create another project and process it without changing application code.

## 1.3 Multi-source requirement

A project may have multiple related sources, for example:

- Original-language edition.
- One or more translated editions.
- Revised or alternative editions.
- User-authored notes and summaries.
- Glossaries, character lists, timelines, and reference documents.

Never concatenate conflicting editions into one canonical text. Store each source and revision separately. Align corresponding chapters/passages where possible, preserve source provenance, and make the project's source-authority policy configurable.

## 1.4 Quality priorities

Prioritize, in this order:

1. Source fidelity and evidence traceability.
2. Correct entity identity and alias resolution.
3. Correct event ordering and temporal state.
4. Character knowledge/viewpoint correctness.
5. Causal and narrative consistency.
6. Useful retrieval and grounded answers.
7. Creative planning and prose quality.

A fluent but unsupported answer is a failure. An uncertain answer with clear evidence and limitations is preferable.

---

# 2. Fixed deployment decisions

These decisions are fixed for v1 unless the user changes them.

| Area | Decision |
|---|---|
| Host | Windows desktop |
| RAM | 16 GB |
| GPU | No discrete GPU; do not depend on CUDA |
| LLM | External API providers |
| Deployment | Local-first with Docker Compose / Docker Desktop and WSL2 where applicable |
| Backend | Python + FastAPI |
| Frontend | React + TypeScript (reuse existing frontend if present) |
| Primary database | PostgreSQL 16 + pgvector |
| Job queue | Redis + one Python worker framework |
| Workflow orchestration | LangGraph for multi-step analysis workflows where it adds value |
| Model access | Provider adapter / LiteLLM integration behind one internal interface |
| Source files | Local filesystem, immutable originals |
| Canonical structured data | PostgreSQL |
| Vector retrieval | pgvector, not a separate vector database in v1 |
| Graph data | Relational edge/fact tables in PostgreSQL in v1 |
| Analysis mode | Deep multi-pass, asynchronous, checkpointed |
| Writing | Separate from extraction and analysis; human approval required for canon changes |

## 2.1 Resource budget

Do not allocate all 16 GB to containers. Initial targets:

| Component | Initial memory cap / budget |
|---|---:|
| PostgreSQL | 2–3 GB |
| Worker | 1.5–2 GB |
| API | 512–768 MB |
| Redis | 192–256 MB |
| Web app | 256–512 MB if containerized |
| Windows, Docker/WSL2, IDE, browser, reserve | At least 5–7 GB |

Tune based on measurements. A container memory cap is a safety limit, not a prediction of actual usage.

## 2.2 Concurrency defaults

Initial conservative defaults:

```dotenv
NIE_MAX_LLM_CONCURRENCY=2
NIE_MAX_DEEP_REASONING_JOBS=1
NIE_MAX_EXTRACTION_WORKERS=2
NIE_MAX_PARSER_WORKERS=2
NIE_MAX_ACTIVE_ANALYSIS_PROJECTS=1
```

These are global limits across API and worker processes, not independent per-process limits. Use a Redis-backed distributed semaphore or a single central model gateway to enforce the global LLM limit. Do not rely only on an in-process `asyncio.Semaphore`.

Increase concurrency only after observing RAM usage, provider rate limits, token throughput, and retry rates.

---

# 3. Target repository structure

Adapt to an existing repository where sensible. If the workspace is empty, use this structure:

```text
novel-intelligence-engine/
├── apps/
│   ├── api/
│   │   ├── Dockerfile
│   │   └── src/nie_api/
│   │       ├── main.py
│   │       ├── dependencies.py
│   │       ├── routers/
│   │       └── middleware/
│   └── web/
│       ├── Dockerfile
│       └── src/
├── packages/
│   └── nie_core/
│       ├── domain/
│       ├── schemas/
│       ├── ingestion/
│       ├── parsing/
│       ├── source_alignment/
│       ├── extraction/
│       ├── entity_resolution/
│       ├── temporal/
│       ├── narrative/
│       ├── retrieval/
│       ├── reasoning/
│       ├── writing/
│       ├── evaluation/
│       ├── llm/
│       └── orchestration/
├── workers/
│   └── src/nie_worker/
│       ├── main.py
│       └── tasks/
├── migrations/
├── prompts/
│   ├── extraction/
│   ├── verification/
│   ├── analysis/
│   └── writing/
├── configs/
│   ├── model_profiles.example.yaml
│   └── analysis_profiles/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── evaluation/
│   └── fixtures/
├── docs/
│   ├── architecture/
│   ├── implementation/
│   ├── adr/
│   └── operations/
├── data/
│   ├── originals/
│   ├── parsed/
│   ├── exports/
│   ├── checkpoints/
│   ├── cache/
│   └── backups/
├── scripts/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── pyproject.toml
├── README.md
└── Makefile or task runner configuration
```

Keep domain logic out of FastAPI route handlers. Keep provider-specific code out of extraction and narrative modules. Keep prompts versioned and stored separately from business logic.

---

# 4. Core architecture

## 4.1 Application layers

### A. Ingestion layer

Responsibilities:

- Import EPUB, TXT, Markdown, HTML, DOCX, and text-based PDF.
- Preserve original files and source metadata.
- Detect encoding and normalize text without losing original offsets unnecessarily.
- Identify chapters, headings, paragraphs, and probable scenes.
- Compute content hashes for duplicate detection and idempotency.
- Create a source revision for every imported edition/version.

OCR is out of scope for v1 unless a real scanned-PDF requirement is found. If added, keep it optional and CPU-aware.

### B. Structural parsing layer

Represent the text hierarchy as:

`NovelProject -> Source -> SourceRevision -> Chapter -> Scene -> Passage`

Not every parser will detect scenes perfectly. Scene boundaries may initially be heuristic and must be editable. Never pretend a guessed scene boundary is author-confirmed.

### C. Extraction layer

Use task-specific extraction passes with typed structured outputs:

- Entity mentions.
- Canonical entity candidates.
- Aliases and titles.
- Events and participants.
- Relationships.
- Character state changes.
- Character knowledge/belief changes.
- World rules and terminology.
- Narrative thread mentions.
- Foreshadowing/payoff candidates.

Persist raw model output, validated normalized output, prompt version, model id, source references, and validation outcomes. Do not keep only the final prose summary.

### D. Knowledge construction layer

Build the project knowledge base from extracted claims and events. Use explicit statuses:

- `confirmed`: directly supported by the source and accepted by the configured policy/review.
- `inferred`: a reasoned conclusion supported by evidence but not explicitly stated.
- `hypothesis`: a possible interpretation or user/AI proposal not established as canon.
- `rejected`: reviewed and rejected; preserve the decision history.

A hypothesis must never silently become confirmed canon.

### E. Retrieval and reasoning layer

Support a hybrid query plan:

1. Exact lexical search / PostgreSQL full-text search.
2. Vector similarity via pgvector.
3. Entity and relation lookup.
4. Event/temporal query.
5. Narrative-thread lookup.
6. Evidence ranking and contradiction scan.

Use the method that fits the question. A factual question about a chapter should not depend only on vector similarity.

### F. Writing layer

The writing engine is a separate consumer of the knowledge base. Its inputs include:

- Project-specific canon snapshot.
- Chapter boundary / target point in the story.
- Relevant character states and knowledge states.
- Open narrative threads.
- Relevant world rules.
- Evidence-backed prior events.
- User-approved writing brief and constraints.

Writing must be staged: proposal -> plot options -> selected direction -> outline -> scene plan -> draft -> consistency review -> human approval. Draft generation must not mutate canon automatically.

---

# 5. Data model requirements

Use SQLAlchemy 2.x (or an existing equivalent) and Alembic migrations if the workspace is Python-based. Use Pydantic models for API and LLM structured outputs. Use UUIDs for primary identifiers where cross-file/export stability is useful.

The following is a conceptual schema. The implementer may refine table names and normalization, but must preserve the semantics and relationships.

## 5.1 Project and source tables

### `novel_projects`

- `id`
- `slug`
- `title`
- `description` nullable
- `primary_language`
- `status` (`created`, `ingesting`, `analyzing`, `ready`, `archived`)
- `settings_json`
- `created_at`, `updated_at`

### `novel_sources`

- `id`, `novel_id`
- `source_name`
- `source_type` (`original`, `translation`, `alternate_edition`, `notes`, `reference`, `other`)
- `language`
- `publisher_or_origin` nullable
- `authority_rank` / project-configured authority
- `created_at`

### `source_revisions`

- `id`, `source_id`
- `revision_label`
- `file_path` (relative to configured data root; never an arbitrary absolute path from an API request)
- `file_sha256`
- `file_size_bytes`
- `ingestion_status`
- `parser_name`, `parser_version`
- `imported_at`

### `chapters`, `scenes`, `passages`

Every parsed unit must be tied to a source revision.

Minimum passage fields:

- `id`, `novel_id`, `source_revision_id`, `chapter_id`, `scene_id` nullable
- `ordinal_in_chapter`
- `text`
- `normalized_text` if needed
- `char_start`, `char_end` in the source revision's normalized text
- `content_hash`
- `metadata_json`

Do not assume chapter numbers are globally unique across sources or editions. Use source revision + chapter key.

## 5.2 Source alignment

Create explicit alignment records between corresponding chapters/passages from different editions:

- `source_alignment_groups`
- `source_alignment_members`
- alignment method (`exact`, `fuzzy`, `semantic`, `manual`)
- confidence and review status

Do not merge source texts. Alignment expresses correspondence, not identity of wording.

## 5.3 Entity model

### `entities`

- `id`, `novel_id`
- `entity_type` (`character`, `organization`, `location`, `item`, `ability`, `creature`, `concept`, `other`)
- `canonical_name`
- `description` nullable
- `first_known_chapter_id` nullable
- `identity_status` (`candidate`, `confirmed`, `ambiguous`, `rejected`)
- `created_at`, `updated_at`

### `entity_aliases`

- `id`, `entity_id`
- `alias_text`
- `language`
- `source_id` nullable
- `valid_from_chapter_id` nullable
- `valid_to_chapter_id` nullable
- `confidence`
- `review_status`

Entity resolution must not merge two entities solely because their names are similar. Store ambiguous candidate matches for review.

## 5.4 Evidence model

Every extracted claim, event, relation, state change, or narrative inference must be traceable to one or more evidence spans.

### `evidence_spans`

- `id`, `novel_id`, `source_revision_id`, `chapter_id`, `passage_id`
- `char_start`, `char_end` nullable
- `quoted_text` or exact passage reference (avoid unnecessary duplicate storage of long source passages)
- `content_hash`
- `evidence_role` (`supports`, `contradicts`, `context`)

The UI should be able to open the exact source passage from an evidence reference.

## 5.5 Event and relationship model

### `story_events`

- `id`, `novel_id`, `chapter_id`, `scene_id` nullable
- `event_type`
- `summary`
- `event_order` within the chapter/scene
- `story_time_start` and `story_time_end` nullable (in-world time representation)
- `certainty_status`
- `confidence`
- `analysis_run_id`

### `event_participants`

- `event_id`, `entity_id`
- `role` (`actor`, `target`, `witness`, `beneficiary`, `opponent`, `other`)

### `event_relations`

- `from_event_id`, `to_event_id`
- `relation_type` (`causes`, `enables`, `precedes`, `follows`, `contradicts`, `references`)
- `confidence`
- evidence references

### `entity_relations`

- `id`, `novel_id`
- `subject_entity_id`, `predicate`, `object_entity_id`
- `valid_from_chapter_id`, `valid_to_chapter_id` nullable
- `status`, `confidence`
- supporting evidence references

## 5.6 Bitemporal state model

The system must distinguish:

- **Valid time:** when a fact/state is true in the story world.
- **Transaction time:** when NIE recorded or changed that fact.

For chapter-based chronology, valid time may initially use ordered chapter/scene coordinates. Do not assume chapter number equals in-world time.

### `entity_state_assertions`

- `id`, `entity_id`
- `state_type` (`location`, `cultivation`, `health`, `goal`, `emotion`, `belief`, `relationship`, `inventory`, `other`)
- `state_value_json`
- `valid_from_chapter_id`, `valid_to_chapter_id` nullable
- `recorded_at`, `superseded_at` nullable
- `status` (`confirmed`, `inferred`, `hypothesis`, `rejected`)
- `confidence`
- evidence references
- `analysis_run_id`

Use an append-oriented history. Corrections should supersede prior assertions rather than silently overwrite history.

## 5.7 Character knowledge / viewpoint model

Model what a character knows separately from what is true in the world.

### `knowledge_assertions`

- `id`, `character_entity_id`
- `proposition_json` (or reference to a fact/event)
- `knowledge_status` (`knows`, `believes`, `suspects`, `misunderstands`, `does_not_know`, `conceals`)
- `valid_from_chapter_id`, `valid_to_chapter_id` nullable
- `recorded_at`, `superseded_at` nullable
- evidence references explaining when/how the character learned it
- confidence and analysis run

This model is essential to prevent future information leakage. A character must not act on information they have not acquired at the target point in the narrative.

## 5.8 Narrative model

### `narrative_threads`

- `id`, `novel_id`
- `name`, `description`
- `thread_type` (`main_plot`, `subplot`, `mystery`, `conflict`, `relationship`, `foreshadowing`, `theme`, `other`)
- `introduced_chapter_id`
- `status` (`open`, `active`, `resolved`, `abandoned`, `uncertain`)
- `resolution_chapter_id` nullable
- confidence and evidence references

### `thread_events`

- `thread_id`, `event_id`, `role` (`setup`, `development`, `turning_point`, `payoff`, `related`)

### `foreshadowing_links`

- `setup_evidence_id`
- `payoff_evidence_id` nullable
- `interpretation`
- `status` (`candidate`, `confirmed`, `rejected`, `unresolved`)
- confidence and review decision

Do not claim that a detail is a foreshadowing element just because it resembles a later event. Keep candidate and confirmed states separate.

## 5.9 Analysis and provenance tables

### `analysis_runs`

- `id`, `novel_id`
- `pass_name`, `scope_json`
- `input_fingerprint`
- `pipeline_version`
- `prompt_version`
- `model_profile_id`
- `status` (`queued`, `running`, `completed`, `partial`, `failed`, `cancelled`)
- `started_at`, `finished_at`
- `token_usage_json`, `cost_estimate`, `error_summary`

### `model_invocations`

- `id`, `analysis_run_id`
- `provider`, `model_id`, `task_alias`
- `request_fingerprint`
- `input_tokens`, `output_tokens`
- `latency_ms`, `estimated_cost`
- `status`, `retry_count`
- sanitized error data

Never store API keys or full prompts containing source content in ordinary logs. Store prompt templates/version identifiers and only the minimum audited request/result data required by configuration.

### `review_decisions`

- `id`, `novel_id`, `target_type`, `target_id`
- `decision` (`approve`, `reject`, `edit`, `merge`, `split`, `defer`)
- `reviewed_value_json`
- `reviewer` (local user identity if available)
- `created_at`, `reason`

---

# 6. API and domain contracts

Implement typed request/response schemas. Version the API under `/api/v1`.

Initial endpoints:

```text
GET    /api/v1/health
GET    /api/v1/projects
POST   /api/v1/projects
GET    /api/v1/projects/{project_id}
PATCH  /api/v1/projects/{project_id}

POST   /api/v1/projects/{project_id}/sources
GET    /api/v1/projects/{project_id}/sources
POST   /api/v1/sources/{source_id}/revisions
GET    /api/v1/sources/{source_id}/revisions
POST   /api/v1/revisions/{revision_id}/ingest

GET    /api/v1/projects/{project_id}/chapters
GET    /api/v1/chapters/{chapter_id}
GET    /api/v1/passages/{passage_id}

POST   /api/v1/projects/{project_id}/analysis-runs
GET    /api/v1/analysis-runs/{run_id}
POST   /api/v1/analysis-runs/{run_id}/cancel
GET    /api/v1/projects/{project_id}/review-queue
POST   /api/v1/review-decisions

POST   /api/v1/projects/{project_id}/query
GET    /api/v1/projects/{project_id}/entities
GET    /api/v1/entities/{entity_id}
GET    /api/v1/entities/{entity_id}/timeline
GET    /api/v1/projects/{project_id}/events
GET    /api/v1/projects/{project_id}/narrative-threads

POST   /api/v1/projects/{project_id}/writing/briefs
POST   /api/v1/writing/briefs/{brief_id}/options
POST   /api/v1/writing/briefs/{brief_id}/outline
POST   /api/v1/writing/briefs/{brief_id}/draft
POST   /api/v1/writing/drafts/{draft_id}/review
```

Do not implement every endpoint in one pass. Start with health, project CRUD, source import, ingest status, and analysis job status. Add the rest phase-by-phase.

All project-scoped queries must enforce `novel_id` isolation. A request for one novel must never retrieve another novel's passages, entities, embeddings, or canon unless the user explicitly requests cross-project research.

---

# 7. Ingestion and multi-source processing

## 7.1 Supported formats for v1

Priority order:

1. TXT and Markdown.
2. EPUB.
3. DOCX.
4. HTML.
5. Text-based PDF.

For each format, use a maintained parser and add fixture-based tests. Avoid OCR for v1 unless needed.

## 7.2 Ingestion pipeline

```text
Upload / import
    -> validate file type and size
    -> create source revision
    -> compute SHA-256
    -> parse document
    -> detect chapter boundaries
    -> create passages
    -> create provisional scenes (optional)
    -> persist parse report
    -> mark revision ready / partial / failed
```

Requirements:

- Ingestion must be idempotent for the same file hash and parser version.
- A parser failure for one source must not corrupt other sources.
- Preserve original file unchanged.
- Record parser warnings and missing/ambiguous chapter boundaries.
- Allow manual chapter boundary correction later.
- Do not infer that two chapters from separate sources align because their chapter numbers match.

## 7.3 Source alignment

Build alignment as a separate asynchronous job after parsing. Start with:

- normalized title matching;
- chapter order and title matching;
- text fingerprint / fuzzy overlap;
- optional embedding similarity.

Store alignment confidence and method. Low-confidence alignments go to review. The canonical project view may show a preferred source, but all source passages remain available.

---

# 8. LLM provider and inference architecture

## 8.1 Provider abstraction

All calls must pass through an internal interface. Modules must not call a provider SDK directly.

Required internal operations:

```python
class LLMGateway(Protocol):
    async def generate_structured(
        self, *, task: str, schema: type, messages: list, project_id: str, run_id: str | None = None
    ): ...

    async def generate_text(
        self, *, task: str, messages: list, project_id: str, run_id: str | None = None
    ): ...

    async def embed(self, *, texts: list[str], task: str, project_id: str): ...
```

The exact signatures may be adapted to project conventions, but support structured output, text output, embeddings, usage, retries, timeouts, and provider-specific errors.

Use LiteLLM SDK or a small adapter layer around official provider SDKs. Do not introduce a separate LiteLLM Proxy container in the first deployment unless it materially simplifies provider management. Keep provider switching possible.

## 8.2 Task aliases

Use configuration aliases instead of hard-coding provider model names in business logic:

- `extractor`
- `analyst`
- `verifier`
- `writer`
- `embedding`

Each alias maps to provider + model id + limits + capability flags. The actual model IDs must be set by the user in `.env` or a local config file, not guessed in source code.

Example configuration (illustrative only):

```yaml
models:
  extractor:
    provider: openai
    model: ${NIE_EXTRACTOR_MODEL}
    temperature: 0.1
    max_output_tokens: 5000
  analyst:
    provider: openai
    model: ${NIE_ANALYST_MODEL}
    temperature: 0.2
    max_output_tokens: 8000
  verifier:
    provider: openai
    model: ${NIE_VERIFIER_MODEL}
    temperature: 0.0
    max_output_tokens: 5000
  writer:
    provider: openai
    model: ${NIE_WRITER_MODEL}
    temperature: 0.7
    max_output_tokens: 8000
  embedding:
    provider: openai
    model: ${NIE_EMBEDDING_MODEL}
    dimensions: ${NIE_EMBEDDING_DIMENSIONS}
```

Check whether the selected provider/model supports structured output, JSON schema, embeddings, requested context size, and the configured dimension. Fail clearly during validation rather than silently degrading.

## 8.3 Model routing policy

| Task | Default alias | Escalation |
|---|---|---|
| Entity/event extraction | extractor | analyst for low-confidence or conflicting results |
| Alias resolution | extractor | verifier for ambiguous identity merges |
| Character-state extraction | extractor | analyst for complex state transitions |
| Temporal reasoning | analyst | verifier for contradictions |
| Character psychology | analyst | independent verifier on high-impact claims |
| Narrative-thread analysis | analyst | verifier for setup/payoff confirmation |
| Source-grounded QA | analyst or extractor depending on query | verifier if evidence conflicts |
| Chapter drafting | writer | analyst/verifier for continuity check |
| Embeddings | embedding | no LLM fallback; report configuration error |

Do not run verifier on every trivial extraction; use risk-based verification to control costs. High-impact canon claims, identity merges, timeline conflicts, and major plot interpretations should be verified.

## 8.4 Context assembly

Create a dedicated `ContextBuilder`. Do not build prompts by concatenating the whole novel.

For a task, assemble only the necessary context:

- task instructions and output schema;
- current target chapter/scene/passages;
- relevant entity profiles;
- state snapshot at the requested story point;
- relevant events and relations;
- character knowledge state if viewpoint matters;
- related evidence passages;
- contradictory evidence;
- source and edition metadata;
- chapter cutoff policy.

The context builder must report which evidence IDs it selected and why, so the result can be audited.

## 8.5 Token and cost controls

For each model call, record:

- provider/model;
- request fingerprint;
- input/output tokens if provided;
- latency;
- estimated cost if provider pricing is configured;
- retry count;
- task alias and analysis run.

Support configurable limits:

- per-call maximum input/output tokens;
- per-analysis-run token/cost budget;
- per-project budget;
- global daily/monthly budget;
- pause-and-notify behavior when a budget is exhausted.

Never assume token usage/cost metadata is always returned. Mark estimates as estimates. Do not invent current provider pricing in code.

## 8.6 Reliability

Implement:

- bounded retries with exponential backoff and jitter for transient errors;
- explicit handling of 429, timeout, 5xx, malformed structured output, and permanent 4xx;
- request timeout;
- idempotency key / request fingerprint;
- response validation and one constrained repair attempt where appropriate;
- provider fallback only when the fallback has compatible capabilities;
- circuit breaker or temporary provider cooldown for repeated failures.

Do not retry permanent authentication or invalid-model errors repeatedly.

---

# 9. Analysis pipeline: deep multi-pass

The analysis pipeline must be checkpointed and resumable. Use LangGraph for stateful orchestration if its graph/checkpoint behavior is useful in the selected implementation. A simple explicit workflow is acceptable for the earliest MVP, but define nodes and transitions so LangGraph can be added without rewriting domain logic.

## 9.1 Passes

### Pass 0 — Structural validation

- Validate source revision, chapter sequence, duplicate content, missing chapters, parser warnings.
- Build a source coverage report.

### Pass 1 — Entity and alias extraction

- Extract entities and mentions per chapter/scene.
- Produce candidate aliases with evidence.
- Resolve only high-confidence duplicates automatically.
- Send ambiguous merges to review.

### Pass 2 — Event extraction

- Extract atomic events with participant roles, location, action, immediate outcome, and evidence.
- Preserve event order within source/chapter.
- Separate explicit text from model interpretation.

### Pass 3 — Relationship and state extraction

- Extract relation changes and entity state assertions.
- Use valid-time intervals.
- Preserve previous assertions when states change.

### Pass 4 — Character knowledge and viewpoint

- Track what characters know, believe, suspect, misunderstand, conceal, or do not know at different points.
- Record the evidence through which knowledge was acquired.
- Do not infer omniscient knowledge merely because the reader knows something.

### Pass 5 — Temporal reconstruction

- Reconstruct chapter/scene order and in-world chronology where evidence supports it.
- Keep publication/text order separate from story-world time.
- Mark unknown or conflicting chronology rather than forcing an order.

### Pass 6 — Narrative thread analysis

- Identify possible main plots, subplots, mysteries, conflicts, themes, and setup/payoff relationships.
- Keep foreshadowing as `candidate` until supported by later evidence or human review.

### Pass 7 — Causal and consistency analysis

- Identify causal links, enabling conditions, consequences, contradictions, and unresolved uncertainties.
- Distinguish temporal succession from causation.
- Never infer `A causes B` just because A occurs before B.

### Pass 8 — Global synthesis

- Build chapter-, arc-, and project-level summaries from structured data.
- Summaries are navigation aids, not canonical evidence.
- Include coverage gaps, contradictions, uncertain claims, and unresolved threads.

## 9.2 Job state and checkpoints

Every pass/chapter/scope must support:

- queued;
- running;
- completed;
- partial;
- failed;
- cancelled;
- skipped (with explicit reason).

Persist checkpoints after each successfully processed unit. Restarting the application must not cause completed units to run again unless the input, prompt, model, schema, or pipeline version changed.

## 9.3 Idempotency fingerprint

Create a stable fingerprint from at least:

- source revision hash;
- target chapter/scene/passage IDs;
- extraction/analysis pass;
- prompt version;
- schema version;
- model provider/model id;
- pipeline version;
- relevant analysis settings.

If the fingerprint matches a completed run, reuse its result unless the user explicitly requests a forced re-run.

---

# 10. Retrieval and grounded reasoning

## 10.1 Retrieval modes

Support these modes:

- `exact`: exact names, aliases, phrases, chapter references.
- `semantic`: meaning-based passage search.
- `entity`: entity profile, aliases, relations.
- `temporal`: state at chapter/scene/time.
- `event`: event sequence, participants, consequences.
- `narrative`: open threads, setup/payoff, unresolved questions.
- `hybrid`: combine applicable modes.

## 10.2 Evidence-first answer format

A grounded answer should contain:

```json
{
  "answer": "...",
  "claims": [
    {
      "claim": "...",
      "status": "confirmed | inferred | hypothesis",
      "evidence_ids": ["..."],
      "confidence": 0.0
    }
  ],
  "limitations": [],
  "chapter_cutoff": 0
}
```

The UI may render this as natural language, but the structured claim/evidence mapping must remain accessible.

## 10.3 Temporal leakage prevention

Every query that asks about a historical point in the story must pass a `chapter_cutoff` or equivalent story-point constraint.

- Filter evidence and state assertions to those valid/available by the cutoff.
- Do not expose later events to a character-perspective simulation at an earlier point.
- A narrator/reader-level query may explicitly request knowledge from the complete work.
- Include the cutoff in logs and answer metadata.

Add automated tests proving that later chapters cannot influence an earlier-character-knowledge answer.

## 10.4 Contradictions

If sources or claims conflict:

- retrieve both sides;
- show source edition and evidence;
- apply the project's configured authority policy only when appropriate;
- do not silently discard the lower-ranked evidence;
- mark unresolved conflict for review.

---

# 11. Writing engine: novel-agnostic design

Do not implement a writer that only knows *Cổ Chân Nhân*. Writing must operate on a generic `NovelProject` and an optional `WritingProject`.

## 11.1 Writing workflow

```text
User writing brief
    -> select project and target story point
    -> build canon/state snapshot
    -> retrieve relevant characters, events, world rules, and open threads
    -> identify continuity constraints
    -> generate 2-4 plot directions
    -> compare narrative consequences and risks
    -> user selects or edits direction
    -> generate chapter outline
    -> generate scene plan
    -> draft one scene at a time
    -> run canon/temporal/causal consistency checks
    -> revise
    -> user approves draft
```

The user specifically prefers slow, chapter-by-chapter development, not bulk generation of many chapters.

## 11.2 Writing constraints

- Keep drafts separate from confirmed canon.
- Never silently alter source novel data.
- Never automatically accept generated plot ideas as canon.
- Record the story-point snapshot used for every draft.
- Record prompt/model version and relevant context IDs.
- Provide multiple plot alternatives before committing to a major event.
- Allow the user to edit outlines and scenes before the next generation step.
- Flag any proposed event that contradicts existing confirmed canon.

## 11.3 Reusable narrative profile

Do not hard-code one author's voice. Store a project-specific narrative profile with high-level, user-configurable characteristics such as:

- narrative viewpoint;
- tense;
- sentence complexity;
- dialogue density;
- exposition/dialogue/action balance;
- pacing preferences;
- tone and atmosphere;
- use of internal monologue;
- chapter/scene length preferences;
- terminology and glossary rules.

The profile should describe broad craft characteristics and user preferences, not demand exact imitation of a particular author's prose.

---

# 12. Frontend requirements

Reuse an existing frontend if available. Otherwise use React + TypeScript with a restrained, functional interface.

Initial screens:

1. **Project dashboard** — project list, source coverage, analysis status, unresolved review count.
2. **Source manager** — import sources, view revisions, source authority, parser warnings.
3. **Novel reader** — chapter navigation, passage highlighting, source edition selection.
4. **Entity browser** — characters, aliases, organizations, locations, objects.
5. **Character detail** — profile, state timeline, relationships, knowledge timeline, evidence.
6. **Event timeline** — chapter order and story-world chronology kept distinct.
7. **Narrative threads** — open/resolved threads, setup and payoff evidence.
8. **Review center** — approve/reject/edit/merge/split/defer AI-generated assertions.
9. **Ask the novel** — evidence-backed query with citations to chapter and passage.
10. **Writing studio** — brief, plot options, outline, scene drafts, consistency reports.

Do not show confidence as if it were a scientifically calibrated probability unless calibration has been measured. Label it as a model confidence/heuristic score where appropriate.

---

# 13. Docker Compose and local operations

## 13.1 Services in v1

Required:

- `postgres`: PostgreSQL 16 image with pgvector extension.
- `redis`: Redis 7 for task queue and distributed limits.
- `api`: FastAPI.
- `worker`: background processing.

Optional:

- `web`: React frontend container. It may run locally with the frontend dev server during development.

Do not add a local model server. The selected environment uses external APIs.

## 13.2 Compose requirements

Create a valid `docker-compose.yml` that:

- uses named volumes for PostgreSQL and Redis;
- mounts `./data` to a configured data directory;
- binds exposed ports to `127.0.0.1` by default;
- has health checks for PostgreSQL and Redis;
- uses bounded memory limits compatible with 16 GB RAM;
- uses environment variables for secrets;
- does not bake `.env` into images;
- starts API/worker only after dependencies are healthy;
- defines restart policies;
- keeps database data persistent across container recreation.

Suggested starting caps: PostgreSQL 3 GB, worker 2 GB, API 768 MB, Redis 256 MB. Tune only after measurement. Ensure the full stack leaves memory for Windows, Docker Desktop/WSL2, IDE, and browser.

## 13.3 Environment variables

Create `.env.example` with placeholders only. Suggested variables:

```dotenv
# Application
NIE_ENV=development
NIE_LOG_LEVEL=INFO
NIE_DATA_DIR=./data
NIE_ALLOW_EXTERNAL_LLM_CONTENT=false

# PostgreSQL
POSTGRES_DB=nie
POSTGRES_USER=nie
POSTGRES_PASSWORD=CHANGE_ME
DATABASE_URL=postgresql+psycopg://nie:CHANGE_ME@postgres:5432/nie

# Redis
REDIS_URL=redis://redis:6379/0

# LLM gateway
NIE_LLM_PROVIDER=openai
NIE_LLM_API_KEY=
NIE_LLM_BASE_URL=
NIE_EXTRACTOR_MODEL=
NIE_ANALYST_MODEL=
NIE_VERIFIER_MODEL=
NIE_WRITER_MODEL=
NIE_EMBEDDING_MODEL=
NIE_EMBEDDING_DIMENSIONS=

# Limits
NIE_MAX_LLM_CONCURRENCY=2
NIE_MAX_DEEP_REASONING_JOBS=1
NIE_MAX_EXTRACTION_WORKERS=2
NIE_MAX_PARSER_WORKERS=2
NIE_DEFAULT_REQUEST_TIMEOUT_SECONDS=120
NIE_MAX_RETRIES=2

# Cost guardrails
NIE_PROJECT_BUDGET_USD=
NIE_RUN_BUDGET_USD=
NIE_DAILY_BUDGET_USD=
```

The exact database URL may differ between host execution and Docker network execution. Provide separate documented examples if both modes are supported.

`NIE_ALLOW_EXTERNAL_LLM_CONTENT` must default to `false`. The application must block source-content API calls until the user explicitly enables this setting and is shown a clear notice. Provider metadata, model IDs, usage counters, and sanitized errors may be logged without source content.

## 13.4 Windows developer workflow

Document PowerShell commands, for example:

```powershell
# Check Docker
 docker version
 docker compose version

# Create local environment file
Copy-Item .env.example .env

# Start infrastructure
 docker compose up -d postgres redis

# Run migrations (use the actual project command)
 docker compose run --rm api alembic upgrade head

# Start application services
 docker compose up -d api worker

# Inspect status and logs
 docker compose ps
 docker compose logs -f api worker

# Stop without deleting data
 docker compose down
```

Do not use `docker compose down -v` in normal instructions because it removes named volumes and can destroy the database.

---

# 14. Storage, retention, and backup

## 14.1 Local directory policy

Keep original source files outside container writable layers:

```text
data/
├── originals/<project-id>/<source-id>/<revision-id>/
├── parsed/<project-id>/<revision-id>/
├── exports/<project-id>/
├── checkpoints/
├── cache/
└── backups/
```

Use generated IDs for directory names; store human-readable names in the database. Validate file paths to prevent path traversal.

## 14.2 Capacity planning

Reserve approximately 80–100 GB of SSD space for the application if available. Actual usage depends on number/size of editions, parsed copies, embeddings, logs, and backup retention. Do not assume vector storage will always be a fixed percentage of the original text.

## 14.3 Backup policy

- PostgreSQL: daily logical backup initially; document restore procedure.
- Original files: immutable and separately backed up.
- Prompt templates, model profiles, migrations, and source code: Git.
- Analysis artifacts/checkpoints: database-backed; optional periodic export.
- Redis: queue can be reconstructed from durable job records in PostgreSQL; Redis must not be the only copy of job state.

Implement and test a restore procedure. A backup that has never been restored is not a verified backup.

---

# 15. Evaluation and test strategy

The system must have a project-independent evaluation framework. The first test corpus may use selected *Cổ Chân Nhân* passages supplied by the user, but test fixtures should be small, lawful, and sufficient to assert behavior. Do not check an entire copyrighted novel into the repository.

## 15.1 Test categories

### Ingestion

- Supported file imports.
- Encoding detection.
- Chapter boundary extraction.
- Duplicate hash detection.
- Parser warning behavior.
- Source revision isolation.

### Entity resolution

- Same entity with multiple aliases.
- Different entities with similar names.
- Translation aliases.
- Ambiguous identity requiring review.

### Event and temporal reasoning

- Event order within chapter.
- Publication order versus story-world chronology.
- State changes over time.
- Open-ended interval and unknown time.
- Correct bitemporal correction history.

### Character knowledge

- Character learns a fact at a specific point.
- Character does not know a fact before the evidence event.
- Character believes a false proposition.
- Reader knowledge is not confused with character knowledge.

### Narrative reasoning

- Candidate foreshadowing remains unconfirmed.
- Payoff evidence can confirm or reject a candidate.
- Temporal succession is not automatically treated as causation.
- Contradictions are surfaced rather than hidden.

### Retrieval and QA

- Exact passage lookup.
- Alias lookup.
- Evidence citation correctness.
- Chapter cutoff / temporal leakage.
- Cross-project isolation.
- Unsupported-answer refusal/uncertainty.

### Writing

- Draft uses a specified canon snapshot.
- Draft does not mutate canon.
- Continuity checker detects a seeded contradiction.
- User-approved outline is preserved.

## 15.2 Evaluation metrics

Track at least:

- chapter parsing coverage;
- entity precision/recall on a small reviewed set;
- alias merge precision;
- event extraction precision/recall on a reviewed set;
- evidence citation validity;
- temporal leakage failure rate;
- answer groundedness;
- unresolved contradiction count;
- human review acceptance rate;
- model cost per chapter/pass.

Do not claim a model is accurate based only on subjective impressions. Maintain a small gold set of manually reviewed examples and compare each prompt/model change against it.

## 15.3 Required safety tests

- API key does not appear in logs or API responses.
- Source content is not sent externally when external-content permission is disabled.
- Local ports bind to localhost by default.
- Project A query cannot retrieve Project B data.
- A chapter-cutoff query cannot use later evidence.
- Failed jobs can resume without duplicating completed records.

---

# 16. Observability and diagnostics

Provide structured logs with:

- timestamp;
- severity;
- request/job/run ID;
- project ID;
- source revision ID where relevant;
- task/pass name;
- model alias and model ID (not credentials);
- latency and token usage;
- sanitized error category.

Do not log entire source passages, full user documents, API keys, or raw authorization headers by default.

Expose health/readiness checks:

- API process healthy;
- database reachable;
- Redis reachable;
- worker heartbeat / last successful task;
- model configuration valid (without making a costly test call on every health request).

Add a diagnostics command or endpoint that reports service status and configuration presence without revealing secret values.

---

# 17. Security and privacy

- Bind API, database, and Redis ports to localhost by default.
- Do not expose PostgreSQL or Redis to the public internet.
- Keep secrets in local `.env` or a supported secret store; never commit them.
- Validate file types, sizes, and paths.
- Prevent arbitrary filesystem path access through API inputs.
- Sanitize errors returned to the frontend.
- Do not log source text or credentials by default.
- Make external LLM content transmission explicit and opt-in.
- Do not use user documents for model training; the application must not claim that providers do or do not train on data without checking the selected provider's current terms.
- Add a clear warning that API providers receive the content included in each request.

---

# 18. Architecture decisions (ADRs) to create

Create short decision records in `docs/adr/` for at least:

- ADR-001: Modular monolith for v1.
- ADR-002: PostgreSQL + pgvector as canonical store and vector store.
- ADR-003: Relational graph representation before adopting a graph database.
- ADR-004: API-first model execution; no local inference runtime in v1.
- ADR-005: Multi-source, immutable source revisions.
- ADR-006: Evidence-backed canon with confirmed/inferred/hypothesis separation.
- ADR-007: Bitemporal story state and character knowledge state.
- ADR-008: Durable analysis jobs and resumable multi-pass workflow.
- ADR-009: Writing drafts are separate from canon and require human approval.

Each ADR must include context, decision, alternatives, consequences, and revisit conditions.

---

# 19. Implementation phases and acceptance criteria

Do not attempt the entire platform in one uncontrolled change. Each phase must leave the app working.

## Phase 0 — Audit and design

Deliverables:

- `docs/implementation/WORKSPACE_AUDIT.md`
- `docs/architecture/ARCHITECTURE.md`
- initial ADRs
- agreed repository structure

Acceptance:

- Existing user work is preserved.
- No unverified upstream code is blindly imported.
- Implementation plan matches the actual workspace.

## Phase 1 — Runnable foundation

Deliverables:

- Backend package and health endpoint.
- PostgreSQL and Redis Compose services.
- SQLAlchemy models for projects and sources.
- Alembic migration baseline.
- `.env.example` and `.gitignore`.
- Basic README with Windows commands.

Acceptance:

- `docker compose config` succeeds.
- `docker compose up -d postgres redis` succeeds.
- Database health check passes.
- Migration applies to an empty database.
- `GET /api/v1/health` succeeds.
- Unit/integration tests pass.

## Phase 2 — Multi-source ingestion

Deliverables:

- TXT/Markdown first, then EPUB, DOCX, HTML, PDF where practical.
- Source revision management.
- Chapter and passage persistence.
- SHA-256 duplicate detection.
- Import report and parser warnings.

Acceptance:

- Import the same file twice without duplicate chapters/passages.
- Import two editions without merging their raw text.
- Open a stored passage and trace it to source revision and file hash.
- Failed parse leaves source data intact.

## Phase 3 — LLM gateway and extraction

Deliverables:

- Provider abstraction and task aliases.
- External-content opt-in enforcement.
- Token/cost tracking where provider metadata allows.
- Extraction schemas and prompts.
- Durable jobs and checkpointing.
- Entity, alias, and event extraction for a small sample.

Acceptance:

- A configured API call works end-to-end.
- Missing/invalid API key fails clearly.
- External-content disabled blocks source content transmission.
- Invalid model output is caught and recorded.
- Completed extraction is not duplicated on restart.

## Phase 4 — Knowledge and temporal model

Deliverables:

- Evidence spans.
- Entity resolution review queue.
- Events and event relations.
- Entity state assertions.
- Character knowledge assertions.
- Narrative threads and foreshadowing candidates.

Acceptance:

- Every accepted claim has evidence references or an explicit reason why it does not.
- State history is append-oriented and queryable at a chapter cutoff.
- Ambiguous entity merges require review.
- Character knowledge tests pass.

## Phase 5 — Retrieval, reasoning, and evaluation

Deliverables:

- Full-text retrieval.
- pgvector retrieval.
- Entity/event/temporal retrieval.
- ContextBuilder.
- Evidence-backed answer format.
- Evaluation fixture set and metrics.

Acceptance:

- Exact and semantic searches return source references.
- Answers distinguish confirmed facts from inferences.
- Chapter-cutoff tests prove no future leakage.
- Cross-project isolation tests pass.

## Phase 6 — Writing workflow

Deliverables:

- Writing brief and project narrative profile.
- Plot alternatives.
- Outline and scene plan.
- One-scene-at-a-time drafting.
- Continuity review.
- Human approval and draft versioning.

Acceptance:

- Writing works for a newly created sample novel project, not only *Cổ Chân Nhân*.
- Drafts do not mutate canon.
- Every draft records the knowledge snapshot and model/prompt versions used.
- Continuity warnings link to evidence.

## Phase 7 — UI and hardening

Deliverables:

- Project/source manager.
- Reader and evidence panel.
- Entity/timeline/narrative views.
- Review center.
- Writing studio.
- Backup/restore documentation.
- Diagnostics and resource monitoring.

Acceptance:

- A user can create a new project, import sources, run analysis, review assertions, ask grounded questions, and create a draft through the UI.
- Local services remain within the configured resource budget under a representative test.
- Backup and restore are tested.

---

# 20. Definition of Done for the first usable release

The first usable release does **not** need every advanced feature. It must, however, reliably do the following:

1. Start locally with documented Docker Compose commands on the target Windows PC.
2. Create multiple independent novel projects.
3. Import multiple source editions for a project.
4. Parse chapters/passages and preserve source provenance.
5. Run an API-backed extraction job with checkpointing.
6. Store entities and events with evidence references.
7. Query a character/event and receive grounded answers with chapter references.
8. Track at least basic character state over chapter order.
9. Prevent cross-project leakage and temporal leakage in tested scenarios.
10. Resume after process/container restart without duplicating completed work.
11. Keep API keys and document content out of ordinary logs.
12. Provide a clear path to extend into narrative analysis and chapter-by-chapter writing.

Do not claim the platform can reliably analyze an entire long novel until the evaluation corpus and coverage reports support that claim.

---

# 21. What Claude must report after implementation

At the end of each work session, report:

1. What was inspected.
2. What was implemented.
3. Files created/modified.
4. Commands executed.
5. Tests and results, including failures.
6. Current service status.
7. Known limitations and unresolved decisions.
8. The exact next implementation step.

Do not state that Docker, database migrations, model calls, or tests succeeded unless you actually executed and observed them.

---

# 22. Immediate task for Claude Code

Start with **Phase 0 — Workspace Audit and Design**. Do not begin by generating the entire application.

Perform these steps:

1. Inspect the current working directory and Git state.
2. Identify whether an existing NIE project or candidate base repository is already present.
3. Read existing README, dependency manifests, tests, Docker configuration, and relevant source modules.
4. If candidate upstream repositories are being considered, verify their current source and license before recommending a fork. Do not clone or merge them automatically.
5. Create `docs/implementation/WORKSPACE_AUDIT.md` and the initial architecture/ADR documents.
6. Propose the smallest safe Phase 1 change set based on the actual workspace.
7. Implement Phase 1 only after the audit is complete and no destructive conflict exists.
8. Run the acceptance checks and report exact results.

**Primary engineering principle:** build a reusable narrative intelligence platform with evidence-backed knowledge and temporal correctness. Use *Cổ Chân Nhân* as the first demanding test case, but ensure the engine can ingest, understand, and support the creation of entirely different novels without code changes.
