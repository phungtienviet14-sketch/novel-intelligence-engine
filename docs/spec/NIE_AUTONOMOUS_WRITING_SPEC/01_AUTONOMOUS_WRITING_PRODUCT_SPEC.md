# 01 — Autonomous Writing Product Specification

## 1. Product objective

Add a reusable **Autonomous Novel Creation Engine** to NIE. The engine should act as a persistent virtual writers' room: it can originate a story, make creative decisions, draft chapters, critique its own work, revise, preserve continuity, and continue over a long horizon.

The user supplies a high-level brief and operating constraints. After that, the AI is expected to make ordinary and major creative decisions autonomously. The user can inspect, pause, resume, redirect, or stop the process, but routine approval is not required.

## 2. Separate the two kinds of project

NIE must distinguish:

### 2.1 Analysis Project

Represents an existing work or collection of source materials. It contains immutable source documents, parsed passages, evidence, extracted entities/events, timelines, and analysis conclusions.

- Source files are read-only after import; revisions are new source revisions.
- Confirmed source facts must remain attributable to source passages.
- The writing engine may query this project as a reference corpus, but must never mutate it.

### 2.2 Writing Project

Represents a new work being created by NIE.

- It owns its story bible, plans, drafts, selected chapters, generated canon, character state, timeline, and decision history.
- Its `based_on_analysis_project_id` is optional. When set, it identifies a reference corpus used for research or continuity constraints; it does not merge source text into generated canon.
- A new, unrelated novel has no source Analysis Project requirement.
- The Writing Project's canon can be updated autonomously after a chapter passes its commit gates.

Never use one table or status field to blur source canon and generated canon.

## 3. User journey

1. User selects **Create Writing Project**.
2. User enters a creative brief or asks the Story Architect to develop one from a short seed.
3. User chooses language, broad genre, target audience, approximate scale, content constraints, and operating budget. All fields except a minimal seed/name may have defaults.
4. User selects **Autonomy: Full** (the default for this request).
5. NIE creates premise candidates and autonomously selects the strongest one using the evaluation framework.
6. NIE develops the story bible and long-horizon architecture.
7. NIE generates a rolling chapter plan. It should not freeze every detail of a thousand-chapter novel upfront.
8. NIE starts the chapter loop: plan → draft → evaluate → revise → commit → update memory → plan next chapter.
9. User can view progress and optionally provide feedback. The system continues even without feedback.
10. NIE detects the ending conditions, writes the ending, and performs a whole-story closure and continuity audit.
11. NIE exports the completed manuscript, story bible, chapter history, and quality report.

## 4. Autonomy contract

### 4.1 Autonomous by default

The system may autonomously:

- Choose among premise, plot, character, setting, and chapter alternatives.
- Resolve ordinary creative ambiguity using established story principles and prior canon.
- Decide when to reveal information, escalate conflict, introduce characters, or close a subplot.
- Re-plan future arcs when the actual story develops differently from the initial plan.
- Generate alternative drafts, critique them, revise, select, and commit the best passing version.
- Update the generated story's canon after commit.
- Continue to the next chapter until a stop condition is reached.
- Decide that a story arc or the whole novel is ready to conclude, subject to closure tests.

### 4.2 Human is optional oversight, not a workflow dependency

The user may:

- Inspect every decision, plan, draft, scorecard, and chapter.
- Pause, resume, stop, or change creative constraints.
- Pin a story fact or set a hard constraint.
- Roll back the current generated story to a prior committed chapter snapshot, creating a new branch/version rather than erasing history.
- Give feedback that influences future decisions.

The engine must not stop after every chapter waiting for user approval.

### 4.3 When the system must pause

Autonomy does not permit spending or operating outside configured boundaries. Pause with a precise reason if:

- The API budget or token budget is exhausted.
- All configured model providers are unavailable after bounded retries.
- A required secret/configuration is missing.
- The database is unhealthy or checkpoint integrity is uncertain.
- A source/reference conflict makes a required hard constraint impossible to satisfy safely.
- The user presses pause or stop.
- A security policy or application safety guard blocks the requested content.

The system should not ask the user routine creative questions. If information is missing, choose a reasonable default, record the assumption, and continue unless the missing information is essential to safe operation.

## 5. New story versus continuation/reference use

Support three project creation types:

- `ORIGINAL`: create a wholly new story from a creative brief.
- `CONTINUATION_OF_USER_OWNED_WORK`: continue a writing project whose committed canon is managed by NIE.
- `REFERENCE_INSPIRED`: use one or more Analysis Projects as research/reference inputs while creating a separate work.

For reference-inspired projects:

- Do not copy long passages from the reference corpus into generated chapters.
- Do not treat a reference character's exact dialogue or prose as reusable content.
- Extract high-level craft concepts, themes, structural patterns, and factual constraints where appropriate.
- Keep the generated work's characters, world, names, plot, and voice distinct unless the user is working on a project they own and explicitly supplies the relevant material.
- Do not imitate a named author's exact prose style. Use abstract traits such as viewpoint, pacing, sentence complexity, atmosphere, dialogue density, and narrative distance.

## 6. Quality objective

The engine optimizes for a coherent and compelling complete work, not merely fluent local paragraphs. It must balance:

- Whole-story promise and thematic coherence.
- Causal plot logic and consequential choices.
- Character agency, motivation, and development.
- Emotional engagement and dramatic tension.
- Pacing and chapter-level forward movement.
- Originality and avoidance of repetitive tropes.
- Clear, effective prose and a consistent project voice.
- Long-range continuity and payoff of planted narrative threads.

There is no universal objective scalar for “literary greatness.” The system uses a multi-dimensional evaluation profile, calibrated against human feedback where available, and reports uncertainty rather than presenting a score as objective truth.

## 7. Definition of autonomous completion

A Writing Project is complete only when:

1. The central dramatic question or story promise has been resolved.
2. Major character arcs have meaningful endpoints or intentional open endings.
3. Major plot threads are resolved, intentionally deferred, or explicitly left open by design.
4. Major foreshadowing promises have payoffs or documented intentional subversions.
5. The ending follows causally from the story rather than appearing abruptly.
6. A final continuity audit finds no unresolved critical contradiction.
7. The final manuscript and its provenance/quality report are exported.

A chapter-count target alone must never trigger completion.
