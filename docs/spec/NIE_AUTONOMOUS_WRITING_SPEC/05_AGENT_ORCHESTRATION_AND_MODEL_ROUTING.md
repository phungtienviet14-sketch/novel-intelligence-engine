# 05 — Agent Orchestration and Model Routing

## 1. Design principle

Use a modular monolith and a resumable workflow graph. “Agents” are logical roles with bounded responsibilities, typed inputs/outputs, and prompt versions. They do not need to run as separate services or maintain free-form hidden memory.

Use LangGraph if it fits the existing implementation; otherwise use an explicit persisted state machine with equivalent checkpoint, retry, resume, and idempotency behavior. Domain logic must not depend directly on LangGraph node internals.

## 2. Logical agent roles

| Role | Responsibility | Writes canon? |
|---|---|---|
| Story Architect | Premise, story promise, theme, story bible, global spine | No; creates plans only |
| Arc Planner | Arc structure, escalation, turning points, payoff schedule | No |
| Chapter Planner | Chapter contract and scene beats | No |
| Draft Writer | Writes scenes/chapter from approved internal plan | No |
| Developmental Editor | Plot, pace, stakes, chapter purpose | No |
| Character Critic | Motivation, agency, emotional/relationship continuity | No |
| Continuity Auditor | Evidence-backed world/time/knowledge checks | No |
| Prose Editor | Clarity, rhythm, voice, dialogue, line-level revision | No |
| Originality Critic | Cliché, repetition, predictability, alternative solutions | No |
| Candidate Selector | Compares candidates and selects or requests revision | No |
| Canon Curator | Converts a passing selected chapter into structured state updates | Only through commit service |
| Ending Auditor | Whole-story closure, promises, arcs, unresolved threads | No |

The Canon Curator must not write directly to the database. It emits a typed commit proposal; a deterministic application service validates and commits atomically.

## 3. Workflow state machine

Implement a persisted workflow similar to:

```text
CREATE_WRITING_PROJECT
  -> GENERATE_PREMISE_CANDIDATES
  -> EVALUATE_PREMISES
  -> SELECT_PREMISE
  -> BUILD_STORY_BIBLE
  -> BUILD_GLOBAL_SPINE
  -> BUILD_INITIAL_ARCS
  -> BUILD_ROLLING_HORIZON
  -> PLAN_NEXT_CHAPTER
  -> BUILD_CONTEXT_SNAPSHOT
  -> GENERATE_DRAFT
  -> RUN_DETERMINISTIC_VALIDATORS
  -> RUN_EVALUATOR_PANEL
  -> SELECT_OR_REVISE
       ├── PASS -> PREPARE_CANON_COMMIT
       ├── REVISE -> GENERATE_REVISION -> RE-EVALUATE
       ├── ALTERNATE -> GENERATE_ALTERNATE_DRAFT -> EVALUATE
       └── QUALITY_BLOCKED -> BOUNDED_RECOVERY
  -> ATOMIC_CHAPTER_COMMIT
  -> UPDATE_STORY_STATE
  -> UPDATE_THREADS_AND_FORESHADOWING
  -> REPLAN_ROLLING_HORIZON
  -> CHECK_STORY_COMPLETION
       ├── NOT_COMPLETE -> PLAN_NEXT_CHAPTER
       └── COMPLETE -> FINAL_STORY_AUDIT -> EXPORT -> COMPLETED
```

Every node must have typed input/output and a persisted status. Every LLM node must be idempotent when possible, using a stable job key derived from project, chapter, stage, input snapshot hash, prompt version, and model profile.

## 4. Workflow control states

At minimum support:

- `QUEUED`
- `RUNNING`
- `WAITING_FOR_PROVIDER`
- `REVISING`
- `COMMITTING`
- `PAUSE_REQUESTED`
- `PAUSED`
- `QUALITY_BLOCKED`
- `BUDGET_BLOCKED`
- `ERROR_RETRYABLE`
- `ERROR_FINAL`
- `COMPLETED`
- `CANCELLED`

Pause should occur at a safe checkpoint. Cancel must stop future work, but preserve committed chapters and all run history.

## 5. Model portfolio

Use task aliases rather than hard-coded model names:

```yaml
models:
  story_architect: ${NIE_MODEL_STORY_ARCHITECT}
  planner: ${NIE_MODEL_PLANNER}
  writer: ${NIE_MODEL_WRITER}
  developmental_critic: ${NIE_MODEL_DEVELOPMENTAL_CRITIC}
  character_critic: ${NIE_MODEL_CHARACTER_CRITIC}
  continuity_critic: ${NIE_MODEL_CONTINUITY_CRITIC}
  prose_editor: ${NIE_MODEL_PROSE_EDITOR}
  originality_critic: ${NIE_MODEL_ORIGINALITY_CRITIC}
  evaluator_judge: ${NIE_MODEL_EVALUATOR_JUDGE}
  embedding: ${NIE_MODEL_EMBEDDING}
```

A single model may serve multiple aliases if the user configures it, but critical evaluation should not rely exclusively on the same model instance/profile that produced the draft.

Provider-specific model IDs, token limits, structured-output support, and prices must be read from configuration or provider metadata. Do not invent model names or pricing.

## 6. API-first inference profile for the target PC

Target machine: Windows desktop, 16 GB RAM, no discrete GPU, external LLM APIs.

- Do not require local model weights, CUDA, Ollama, or llama.cpp.
- Use one provider abstraction behind the NIE model gateway.
- Initial global LLM concurrency: 2 requests across all processes.
- Initial deep-reasoning concurrency: 1 workflow.
- Keep CPU parsing/extraction workers conservative.
- Do not run all critic agents simultaneously if that exceeds the global limit. Queue critics in controlled batches.
- Enforce provider rate limits and per-model context/token limits.
- Include exponential backoff with bounded retries for transient errors.
- Do not retry invalid structured output forever; use one repair attempt, then mark the node failed or request a fallback model.

## 7. Cost and token controls

Implement:

- maximum tokens per request;
- per-stage token budget;
- per-chapter generation budget;
- per-writing-project budget;
- monthly budget;
- soft warning and hard stop thresholds;
- actual usage capture from provider responses;
- estimated cost before expensive workflow stages when prices are configured;
- cancellation of queued nonessential jobs when the hard budget is reached.

The system may continue with cheaper models only when the fallback profile is explicitly configured and meets the minimum capability requirements. Never silently downgrade a critical evaluation model.

## 8. Context assembly

Before each agent call, the `ContextBuilder` must create a task-specific packet. Do not pass the entire story by default.

For a chapter writer, include:

- chapter contract and scene plans;
- relevant story bible sections;
- latest state snapshot;
- involved character states and knowledge boundaries;
- world rules needed in the scene;
- relevant open threads and payoff constraints;
- selected prior passages for voice/continuity;
- project style profile;
- explicit facts the scene must not reveal yet.

For a critic, include:

- the candidate draft;
- chapter contract;
- relevant canonical evidence;
- evaluation rubric and role instructions;
- no hidden candidate/provider identity.

Store context component IDs and hashes, not necessarily the full assembled prompt in ordinary logs. Provide an opt-in secure debug mode for redacted prompt inspection.

## 9. Structured outputs

Require typed Pydantic/JSON-schema outputs for all planning, evaluation, and canon proposals. Validate:

- required fields;
- enums;
- stable IDs;
- evidence references;
- chapter/scene ordering;
- confidence range;
- references belong to the current project;
- no undeclared canon mutations.

If validation fails, perform at most one structured-output repair attempt. Persist the failure for diagnosis.

## 10. Observability

For every node/model invocation store:

- writing project, run, chapter, and node IDs;
- role and task alias;
- provider/model ID;
- prompt and schema version;
- input/context hashes;
- status and retry count;
- latency;
- input/output tokens and cost where returned;
- error category;
- output artifact ID.

Never expose API keys. Do not store whole source documents or sensitive passages in standard logs.

## 11. Failure recovery

- Checkpoint after every expensive or state-changing node.
- Use leases/visibility timeout for queue jobs and recover abandoned jobs.
- Use idempotency keys for chapter commit and provider task records.
- Do not commit a chapter if the state snapshot used to draft it is stale.
- If a provider times out after possibly completing a request, check invocation/job idempotency before re-running.
- If worker or Docker restarts, resume from the latest valid checkpoint.
- Preserve candidate drafts and evaluator reports after failure.
