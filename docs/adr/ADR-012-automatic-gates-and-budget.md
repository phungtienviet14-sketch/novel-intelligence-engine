# ADR-012: Automatic quality gates and a hard LLM budget replace human review

Status: accepted (2026-12-06). Supersedes the human-review parts of the earlier plan for Writing Projects.

## Context

The owner wants novels written fully automatically: no step waits for a person. They accept
that early prose will be mediocre and will be improved iteratively. LLM spend is capped at
5 USD for long runs, with DeepSeek as the provider. Analysis of existing novels (earlier
phases 2-5) is postponed because writing a new novel does not need it.

## Decision

1. **Gates are code and a second model, never a person.**
   - Hard checks in code (`writing/gates.py`): length, enough and long enough scenes, a
     complete final paragraph, no placeholders or model chatter, cliché and 4-gram repetition
     limits, Vietnamese-language and no-CJK checks.
   - A judge LLM checks the chapter against the fact ledger. The judge model is configured
     separately from the writer model; the runner records a decision when they are the same.
   - Scene drafts are compared as an anonymous, shuffled A/B pair.
2. **Bounded revision, then hold (amended by P1 safety; originally "accept and flag").** After the revisions the chapter is held out of the canon and the run waits for the owner. The original text follows.
   **Bounded revision, then accept and flag.** At most 2 rewrites per chapter. When attempts
   run out the best version (fewest blocking issues) is committed with
   `accepted_with_flags` and a decision-log entry. Nothing stops to wait for a human.
3. **Hard budget.** Every call is priced from a table (overridable) and recorded in
   `llm_usage`. Before a call the guard adds the worst case (estimated input plus
   `max_tokens` of output) to the amount already spent and refuses it if the sum would pass
   the project budget. The budget is capped server-side by `NIE_LLM_BUDGET_USD`; the API can
   only lower it. **`NIE_LLM_BUDGET_USD` is also the ceiling for all projects together**
   (added 2026-12-07 after review): otherwise each new project would add another allowance.
   A project stores a budget only when one was given explicitly; otherwise it follows the
   setting (migration `0003`), so raising the setting lets a `budget_exhausted` story go on.
4. **Atomic, idempotent canon commit.** A chapter, its facts, threads and the removal of
   its scene drafts happen in one transaction; `(project_id, number)` is unique, so repeats
   are no-ops.
5. **Self-recovering runs.** Runs live in `writing_runs`, are claimed with
   `FOR UPDATE SKIP LOCKED` and carry a heartbeat. A run with a stale heartbeat is claimed
   again and resumes: committed chapters are skipped and scene drafts are reused. Transient
   failures retry with backoff (30 s to 10 min); a missing key, bad key or empty balance fails
   the run immediately with a readable message.
6. **Secrets.** The API key is read only from the environment. It is never accepted over the
   API, never logged and masked in diagnostics.

## Amendments (2026-12-07, code review)

- The judge is shown the open story threads numbered from 0 and closes them by number.
  Matching free text almost never succeeded, so threads accumulated without end.
- Empty or cut-off drafts, edits and rewrites are discarded; token ceilings were raised
  (scene 4000, rewrite 12000).
- The worker refreshes the heartbeat of its runs while a call or a backoff is in progress, and
  a shutdown request re-queues the run at the next model call.
- The local API refuses unexpected `Host` headers (`NIE_API_ALLOWED_HOSTS`) and sends
  security headers; the reader page has a Content-Security-Policy.
- Dry runs (`NIE_LLM_PROVIDER=mock`) are recorded as `dry-run:<model>` at zero cost. Before,
  they were priced like the real model and used up the real ceiling.
- `checks.models` in `/api/v1/health` reports whether a key is configured; no call is made.

## Consequences

- Quality is as good as the judge prompts and thresholds; they are expected to be tuned
  from reading output. Flags make weak chapters easy to find afterwards.
- The budget guard is conservative: a call that might exceed the budget is refused even if
  its real cost would have fit, so a few cents can stay unused.
- Without a human, factual drift is limited only by the fact ledger and the judge. Very
  long novels will need ledger compaction (not implemented yet).

## Amendment (2026-12-11, migration `0009`)

The ledger is now `model_invocations`, one row per attempt, held as `RESERVED` before the request
and settled once (`OK`, `ERROR` for unbilled failures, `OUTCOME_UNKNOWN` for possibly billed ones,
at the worst case). It replaces `budget_reservations` and takes over from `llm_usage`. Retries
live in the gateway, so each one is gated, held and recorded. Prompts and answers are stored by
hash under `NIE_DATA_ROOT/artifacts`.

