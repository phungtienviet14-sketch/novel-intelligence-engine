# Writing runbook

## One-time setup

1. `Copy-Item .env.example .env` (already done on this machine).
2. Open `.env` in an editor and fill `NIE_LLM_API_KEY=` with your DeepSeek key. Do not paste
   the key into chat or commit the file. Check `NIE_LLM_BUDGET_USD` (default `5`).
3. Start everything:

```powershell
docker compose up -d --build
docker compose ps
```

After editing `.env`, run `docker compose up -d` again so the containers pick it up.

## Write a novel

Open <http://127.0.0.1:8000/reader>.

1. **Truyện mới**: give a title; every other field is optional.
2. Grant the right to send the story to the provider (see "Rights grants"); a mock run needs none.
3. Enter a chapter number (for example 5) and press **Viết đến chương này**.
4. The worker writes unattended. The page shows status, cost against the budget, chapters
   and the decision log. Click a chapter to read it. A flag marks chapters that were accepted
   after the automatic checks ran out of rewrites; the reader lists the reasons.

Press the same button with a larger number to continue; finished chapters are skipped.

## Rights grants

Without an active grant for the provider's host name no call leaves the machine, and the run ends
as `failed` with a message naming the host. Grant, list and revoke over the API
(`GET`/`POST`/`DELETE /api/v1/writing/projects/{id}/rights`, examples in the README) or on the
command line:

```powershell
docker compose exec api python -m nie_core.rights_cli grant <story-id> --provider api.deepseek.com --basis OWN_WORK --attest "I am the author of this story"
docker compose exec api python -m nie_core.rights_cli status <story-id>
docker compose exec api python -m nie_core.rights_cli revoke <story-id>
```

- Revoking stops the next call, including a retry of the call in progress. What was already sent
  cannot be recalled.
- `DELETE` and `revoke` withdraw every grant of the story. A revoked grant stays on record.
- A continuation of an imported book cannot be granted as `OWN_WORK`.
- `RESEARCH_EXCEPTION` is not accepted as a basis for any grant: a grant covers the one
  `EXTERNAL_PROCESSING` operation, which includes generating chapters, and that basis never allows it.
- `--expires-days` must be 1 or more (leave it out for a grant that lasts until revoked), and each
  `--provider` must be a bare host name such as `api.deepseek.com`; it is stored in lower case.
- Over the API, 403 means the request carried an `Origin` other than the API's own: use the same
  address (scheme, host and port) as the page, or a script that sends no `Origin`. 415 means the
  body was not sent as `application/json`. Behind a proxy that changes the scheme or `Host`,
  browser requests are refused.

## Dry run without spending money

Set `NIE_LLM_PROVIDER=mock` in `.env`, restart, and run. The text is nonsense but the whole
pipeline, gates and storage are exercised. Switch back to `openai_compat` for real writing.

## Statuses

| Status | Meaning | What to do |
|---|---|---|
| `active` | worker is writing | wait |
| `idle` | target reached or run cancelled | start another run |
| `budget_exhausted` | next call could pass the story's budget or the total ceiling | see "Budget" below |
| run `waiting_for_input` | a chapter failed review, or the right to send was withdrawn | decide on the chapter in the reader; or record the right again and press run |
| `failed` | see the error under the run | bad/missing key, no balance, or repeated errors; fix and run again |

## Budget

`NIE_LLM_BUDGET_USD` limits **all stories together**. Stories created in the reader have no
budget of their own and follow it, so to continue after `budget_exhausted`: raise the value in
`.env`, run `docker compose up -d`, and start the run again. A story created through the API
with an explicit `budget_usd` keeps that smaller limit.

Every attempt of a model call is one row in `model_invocations`, written before the request is
sent. An attempt that failed but may have been billed (timeout, server error, unreadable answer,
or a process that died) counts at its worst-case price with status `OUTCOME_UNKNOWN`, so the
total can read higher than the provider's invoice, never lower. Check the provider's own page
for the real bill. `llm_usage` is the old table, kept read-only and no longer written.

With the least-privilege role on (below), the database also stores this ceiling and applies the
smaller of the two. `docker compose up -d` updates it; for processes run directly on this machine
run `.\scripts\dev.ps1 migrate` after changing the value.

## Least-privilege database role (optional)

By default the app connects as the database owner and could rewrite its own spend. With the role
on, the API and worker connect as `nie_app`: the ledger (`model_invocations`, `llm_usage`,
`budget_account`) is read-only for it and is written only through database functions, spend
and egress records cannot be deleted, and it cannot change the schema.

It does not protect against everything: the app still reports the cost of each call itself, sets
each story's own limit and records rights grants (it can add and revoke them, not edit or delete). Only the all-stories ceiling and the records
already written are out of its reach.

Turn it on:

1. In `.env` set both `NIE_APP_DB_USER=nie_app` and `NIE_APP_DB_PASSWORD=` (a new password,
   letters and digits only).
2. `docker compose up -d --build`. The `migrate` service creates or updates the role, then the API
   and worker connect with it. Check with `docker compose logs migrate`.

For processes run directly on this machine, also set `NIE_MIGRATION_DATABASE_URL` to the owner URL
and `NIE_DATABASE_URL` to the same URL with the role's name and password, then run
`.\scripts\dev.ps1 migrate` before `api` and `worker`.

Turn it off:

1. Remove both lines from `.env` (on this machine: also restore the owner URL in
   `NIE_DATABASE_URL`).
2. `docker compose up -d` (on this machine: `.\scripts\dev.ps1 migrate`). This also clears the
   stored ceiling.
3. Optional, to remove the role itself, as the owner in `psql`:
   `DROP OWNED BY nie_app; DROP ROLE nie_app;`

After updating the code, run the migrations (`docker compose up -d --build`, or
`.\scripts\dev.ps1 migrate`) before starting a run: the budget guard needs the database functions.

## Stopping and restarting

`docker compose stop` gives the worker 90 seconds to finish the current model call and put the
run back in the queue. Pressing **Dừng lượt chạy** on a run whose worker is gone cancels it
once its heartbeat is stale, so the story is never locked.

If you serve the API under another host name, add it to `NIE_API_ALLOWED_HOSTS` (JSON list);
requests with other `Host` headers get HTTP 400.

## Recovery

Nothing needs manual repair. If the worker or machine stops mid-chapter, restart the stack.
The unfinished run is picked up again after its heartbeat goes stale (2 minutes) and resumes
from the last accepted scene. Answers already received for the unfinished chapter are kept
(`call_checkpoints`) and reused, so at most the call that was in flight is paid again. A chapter
that failed for a reason other than the network is asked from scratch.

## Backup and restore

`.\scripts\backup.ps1 -Destination <folder on another disk>` dumps the database and copies
`data/originals` and `data/artifacts`. `.\scripts\restore-drill.ps1 -Snapshot <folder>\snapshots\<stamp>`
restores that dump into a temporary database, checks row counts and file hashes, and drops it
again. Run the drill about once a month. Old snapshots are never deleted by these scripts.

The row counts in `manifest.json` are read right after the dump, not inside its snapshot, so
a running `api` or `worker` can add a row in between. `backup.ps1` records `app_running` when
either service is up, and the drill then reports a count mismatch as a warning instead of a
failure. For an exact comparison, stop both (`docker compose stop api worker`) before the backup.
A relative `-Destination` is resolved against the folder you run the script from.

## Where things are

- Cost per role and model: `GET /api/v1/writing/projects/{id}/usage`
- Why a choice was made: decision log in the reader or `/decisions`
- What was reviewed and decided: `/drafts` (findings, dismissals), `/canon/commits` (who approved each change)
- Fix wording in a written chapter: "Sửa chương" in the reader, or `PUT .../chapters/{n}`; earlier
  texts are at `.../chapters/{n}/revisions`. Canon facts and threads are not changed by this.
- Every model call behind a chapter: `GET /api/v1/writing/projects/{id}/chapters/{n}/trace`
- Which code, prompts and models made a call: `release_id` in the trace, then
  `GET /api/v1/writing/releases/{release_id}`. A changed deployment gives a new release by itself.
- The exact prompt and answer of a call: `data/artifacts/<first 2 characters>/<hash>.json`,
  where the hash is `request_sha256` or `response_sha256` from the trace. These files hold
  story text; back them up with the database.
- API docs: <http://127.0.0.1:8000/api/docs>
- Worker logs: `docker compose logs -f worker` (JSON, secrets redacted)
