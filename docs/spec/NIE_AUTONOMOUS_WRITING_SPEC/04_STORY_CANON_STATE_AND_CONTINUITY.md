# 04 — Generated Story Canon, State, and Continuity

## 1. Purpose

The engine needs a reliable memory of what has happened in its generated story. It must distinguish committed fictional facts from plans, options, drafts, evaluator opinions, and uncertain hypotheses.

This document applies to **Writing Projects**. The source Analysis Project remains a separate, immutable evidence corpus.

## 2. Canon lifecycle

Use these statuses:

- `PROPOSED`: generated in a plan or draft but not committed.
- `EVALUATED`: reviewed but not yet accepted as a chapter fact.
- `COMMITTED`: part of the current generated-story canon because its chapter passed all commit gates.
- `SUPERSEDED`: replaced by a later authorized story-version change; retained for history.
- `REJECTED`: not accepted; retained for audit but excluded from active canon.
- `UNCERTAIN`: unresolved interpretation; must not be treated as confirmed fact.

A generated chapter becomes canon only through the atomic chapter-commit transaction. Do not update character state or world state from an uncommitted candidate.

## 3. Atomic chapter commit

A commit operation must be transactional and idempotent. It should:

1. Verify the candidate is the selected candidate for the chapter.
2. Verify all hard gates pass.
3. Verify the latest story-state snapshot has not changed since drafting; otherwise re-run relevant checks.
4. Create an immutable `ChapterVersion` record and store the final manuscript text.
5. Add generated canon events/facts with source references to the final chapter's scenes/passages.
6. Apply character, relationship, location, resource, and world-state transitions.
7. Update open narrative threads, clues, mysteries, and payoff registers.
8. Create a new story-state snapshot.
9. Mark the chapter as committed and store evaluation/selection metadata.
10. Advance the writing project's next-chapter pointer.

If any step fails, roll back the transaction. Never leave a partially committed chapter.

## 4. Event-sourced decision history

Keep a durable `DecisionLedger` recording important creative decisions:

- decision ID and writing project ID;
- decision type;
- alternatives considered;
- selected option;
- rationale;
- constraints and evidence used;
- expected consequences;
- confidence/uncertainty;
- originating run/agent;
- plan version and story-state snapshot;
- timestamp;
- reversal/supersession link, if later changed.

Examples: reveal a character's hidden motive, kill or spare a character, move a major confrontation, alter an arc endpoint, introduce a new world rule, or close a long-running mystery.

Routine sentence-level edits do not need a decision-ledger entry. Record decisions proportional to narrative impact.

## 5. Core generated-story state

### 5.1 Character state

Track time-varying state, not one static character row:

- physical condition and location;
- abilities, resources, possessions, and limitations;
- current goals and immediate intentions;
- beliefs, fears, emotional state, and relationship state;
- knowledge, suspicions, false beliefs, and secrets;
- commitments, promises, debts, and obligations;
- arc stage and development trajectory.

Each state assertion must include:

- `character_id`;
- `attribute_key` and typed value;
- `valid_from_chapter` / `valid_to_chapter` or event interval;
- `recorded_at`;
- `source_chapter_version_id` and scene/passage reference;
- confidence and status;
- supersedes link, if applicable.

### 5.2 Character knowledge state

For every important fact, track what each character:

- knows as true;
- believes but may be wrong about;
- suspects;
- has heard but not verified;
- has forgotten or rejected;
- is intentionally concealing.

Do not let a character act on a fact that is only known to the reader or to another character unless a valid information path exists.

### 5.3 World and capability state

Track established rules, exceptions, costs, limitations, resource availability, political conditions, geography, and any state that can change. New rule exceptions must be seeded and justified; do not invent them only to rescue a draft.

### 5.4 Narrative threads

For each open thread:

- setup event and source chapter;
- current status;
- responsible characters/factions;
- reader-facing question or promise;
- clues and false leads;
- planned payoff window;
- last advancement;
- closure criteria;
- resolved/deferred/subverted status.

## 6. Temporal model

Distinguish at least:

- **Story time:** when the event is true in the fictional world.
- **Publication/manuscript order:** where the reader encounters it.
- **Knowledge time:** when a character learns or believes it.
- **System record time:** when NIE extracted or committed the record.

For nonlinear storytelling, do not assume chapter number equals chronological order. Store event chronology separately from chapter position.

Use bitemporal fields where practical:

- `valid_from` / `valid_to` for when the fact applies in-story;
- `recorded_at` / `superseded_at` for when the system recorded or replaced it.

## 7. Memory and context snapshots

Before drafting each chapter, build a versioned `StoryContextSnapshot` containing only relevant information:

- latest story bible version;
- current arc and chapter plan versions;
- latest committed state snapshot;
- relevant character profiles and states;
- relevant world rules;
- causal prerequisites;
- open threads and expected payoffs;
- relevant prior chapter passages;
- forbidden/future information boundaries;
- project voice profile.

Record IDs and hashes for every component. Avoid passing the entire manuscript into every LLM request.

Use summary layers only as navigation aids. When a high-impact fact is used, retrieve its canonical structured record and, where available, the chapter passage that established it.

## 8. Retcons, corrections, and branches

Autonomy does not mean historical continuity can be silently rewritten.

If a committed fact must change:

1. Create a `RetconProposal` with reason and affected chapters/arcs.
2. Run impact analysis across dependent events, character states, knowledge states, and future plans.
3. Create a new story branch/version.
4. Apply the change as a superseding event, retaining old history.
5. Re-run affected continuity tests and mark dependent plans for regeneration.
6. Keep the previous branch recoverable.

For major changes, prefer an explicit alternate branch over destructive rewriting.

## 9. Canon consistency rules

- The latest committed chapter defines the default current state.
- Uncommitted drafts never update active canon.
- A future plan is not a fact that has already happened.
- A character's private knowledge is not global knowledge.
- Rumors and unreliable narration are not automatically confirmed facts.
- A contradiction may be intentional only when explicitly represented as mystery, deception, unreliable narration, or a planned reveal.
- A generated canon fact must point back to a committed chapter version and scene/passage.

## 10. Required database concepts

Reuse existing tables where possible, but ensure the domain model can express:

- `writing_projects`
- `story_bible_versions`
- `story_arc_plans`
- `chapter_plans`
- `scene_plans`
- `chapter_versions`
- `draft_candidates`
- `generated_canon_facts`
- `generated_canon_events`
- `character_state_assertions`
- `character_knowledge_assertions`
- `story_state_snapshots`
- `narrative_threads`
- `foreshadowing_items`
- `decision_ledger`
- `retcon_proposals`

Claude Code may normalize or rename these concepts to fit the existing schema, but must preserve their behavior and document the mapping.
