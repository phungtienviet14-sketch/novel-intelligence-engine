# 02 — Story Architecture and Long-Horizon Planning

## 1. Purpose

This document specifies how NIE plans a novel from its premise to its ending while writing one chapter at a time. The design must work for short novels and very long serial fiction, in any supported language or genre.

The central principle is **hierarchical planning with rolling commitment**: maintain a coherent global story spine, but fully detail only the near future. Re-plan forward as committed chapters reveal better opportunities.

## 2. Planning hierarchy

Use these nested levels:

```text
Writing Project
  ├── Story Promise / Core Dramatic Question
  ├── Theme Set
  ├── World & Character Bible
  ├── Global Story Spine
  │    ├── Volume / Saga
  │    │    ├── Story Arc
  │    │    │    ├── Chapter Plan
  │    │    │    │    └── Scene Plan
  │    │    └── Arc-level payoff and turning points
  │    └── Long-range ending direction
  └── Rolling Horizon (the next configurable N chapters)
```

Recommended defaults:

- Global spine: broad, not a rigid chapter-by-chapter script.
- Volume/arc plan: detailed enough to understand stakes, turns, and endpoints.
- Rolling horizon: plan the next 3–8 chapters in more detail; make this configurable.
- Active chapter: fully specified at scene/beat level before drafting.
- Next chapter after commit: re-evaluate and update the rolling horizon.

Avoid writing a detailed outline for thousands of chapters upfront. It creates brittle plans and encourages the model to force the story into an obsolete outline.

## 3. Story bible

Create a versioned `StoryBible` containing at least:

### 3.1 Identity and promise

- Working title and title history.
- Genre and subgenre.
- Target readership and intended reading experience.
- Core premise/logline.
- Central dramatic question.
- Core story promise: what the reader expects the story to deliver.
- Main themes and thematic tensions.
- Tone and atmosphere.
- Narrative viewpoint, tense, and narrative distance.
- Originality constraints and prohibited clichés, if configured.

### 3.2 World bible

- World model and scope.
- Geography and locations.
- Political/social/economic structures.
- Magic, technology, cultivation, or other capability systems.
- Explicit rules, costs, limits, exceptions, and failure modes.
- History and chronology.
- Terminology and glossary.
- Factions, institutions, and resource systems.

Every rule should have a stable ID, description, status, and source (`user_brief`, `AI_proposed`, `committed_chapter`, or `external_reference`).

### 3.3 Character bible

For every major character:

- Identity and narrative role.
- External goal and internal need.
- Motivation and core beliefs.
- Strengths, flaws, fears, contradictions, and vulnerabilities.
- Agency: what choices the character can plausibly make.
- Voice/dialogue profile.
- Relationships and relationship tensions.
- Arc trajectory and possible transformation.
- Knowledge boundaries: what the character knows, believes, suspects, or misunderstands.
- State at the latest committed chapter.

Avoid reducing characters to static labels such as “smart,” “evil,” or “kind.” Store evidence and behavior patterns from committed scenes.

### 3.4 Narrative device registers

Maintain:

- Foreshadowing ledger: planted clue, chapter/scene, expected payoff window, payoff status.
- Mystery ledger: question, known clues, false leads, reveal plan, status.
- Promise/payoff ledger: reader expectation and its fulfillment or subversion.
- Open-thread ledger: setup, owner, stakes, last progress, next action, closure status.
- Motif/symbol ledger: appearances and evolving meaning.
- Dramatic irony ledger: information known to readers versus characters.

## 4. Global story spine

The Story Architect must create a high-level sequence of meaningful transformations, not merely a list of events.

For each major movement, specify:

- Initial conditions.
- Protagonist objective.
- Opposition and competing forces.
- Stakes and what changes if the protagonist fails.
- Escalation mechanism.
- Main turning point.
- Irreversible consequence.
- Character transformation.
- New question or tension leading forward.
- Threads opened, advanced, and closed.

The global spine must include an intended end-state, but it may evolve. Every material change to the global plan must be stored as a new plan version with a reason and impact analysis.

## 5. Arc planning

Each `StoryArcPlan` should include:

- Arc purpose and central conflict.
- Starting state and desired end state.
- Primary and secondary character goals.
- Antagonistic pressure and escalation ladder.
- Key reversals and revelations.
- Emotional trajectory.
- Causal dependencies.
- Chapters or chapter range estimate.
- Required setups and expected payoffs.
- Exit conditions: what must be true before the next arc can begin.

An arc is not complete just because its estimated chapter count has elapsed. It is complete when its dramatic and state-transition criteria are satisfied.

## 6. Chapter contract

Before drafting a chapter, create a structured `ChapterPlan`:

```yaml
chapter_number: 1
working_title: "..."
chapter_purpose: "What changes because this chapter exists?"
reader_promise: "What should the reader feel, learn, or anticipate?"
pov_character_id: "..."
opening_state_snapshot_id: "..."
setting_ids: []
active_conflicts: []
character_objectives: []
required_beats:
  - beat_id: "..."
    function: "..."
    expected_change: "..."
required_reveals: []
forbidden_reveals: []
threads_to_advance: []
threads_to_close: []
character_state_changes_expected: []
world_rules_to_respect: []
ending_function: "hook | reversal | emotional landing | transition | other"
target_length: null
quality_profile_id: "default"
```

Fields may be adapted to genre and narrative form. The chapter contract is a planning constraint, not an instruction to force unnatural exposition.

## 7. Scene planning

Each scene plan should define:

- Scene goal and narrative function.
- Point-of-view character.
- Location/time.
- Characters present.
- Immediate want and obstacle.
- Conflict or tension source.
- Turn/reversal or meaningful change.
- Information introduced, withheld, or reinterpreted.
- Emotional beat.
- State change at scene end.
- Transition to the next scene.

A scene must change at least one meaningful dimension: information, relationship, danger, goal, resource, belief, location, or emotional state. Atmospheric scenes may be retained when they create deliberate contrast or immersion, but the evaluator must be able to identify their purpose.

## 8. Causal planning and dependency graph

Represent important events as a directed causal graph:

- `CAUSES`
- `ENABLES`
- `PREVENTS`
- `MOTIVATES`
- `REVEALS`
- `CONTRADICTS`
- `PAYS_OFF`

Track prerequisite conditions. A plan cannot use a capability, fact, alliance, object, or character knowledge that has not been established at the planned point in the story.

The planner should distinguish:

- Necessary causal dependency.
- Plausible but optional dependency.
- Coincidence or chance event (must be used intentionally and not as a routine plot repair).

## 9. Rolling re-planning

After each committed chapter:

1. Update the generated canon and story-state snapshot.
2. Compare actual chapter outcomes with the current plan.
3. Mark completed, altered, blocked, or newly created beats.
4. Re-evaluate the next 3–8 chapter horizon.
5. Preserve global promises unless a justified plan revision is recorded.
6. Update foreshadowing, mystery, thread, and payoff registers.
7. Produce a new plan version only where necessary.

Never silently rewrite historical chapters to fit a new plan. If earlier chapters need repair, create an explicit retcon proposal and a new manuscript branch/version.

## 10. Ending design

Maintain ending conditions from early planning. Do not decide the novel has ended solely because the requested chapter count has been reached.

Before ending, test:

- Has the central dramatic question been answered?
- Has the protagonist's core arc reached a meaningful state?
- Have antagonist forces and central conflicts reached a credible resolution or intentional open state?
- Have major promises been paid off or consciously subverted?
- Does the climax result from prior choices and established rules?
- Does the ending create the intended emotional and thematic effect?

Run a final whole-story audit and create an ending report with unresolved but intentional threads clearly listed.
