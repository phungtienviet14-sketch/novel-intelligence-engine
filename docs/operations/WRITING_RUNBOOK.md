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
2. Enter a chapter number (for example 5) and press **Viết đến chương này**.
3. The worker writes unattended. The page shows status, cost against the budget, chapters
   and the decision log. Click a chapter to read it. A flag marks chapters that were accepted
   after the automatic checks ran out of rewrites; the reader lists the reasons.

Press the same button with a larger number to continue; finished chapters are skipped.

## Dry run without spending money

Set `NIE_LLM_PROVIDER=mock` in `.env`, restart, and run. The text is nonsense but the whole
pipeline, gates and storage are exercised. Switch back to `openai_compat` for real writing.

## Statuses

| Status | Meaning | What to do |
|---|---|---|
| `active` | worker is writing | wait |
| `idle` | target reached or run cancelled | start another run |
| `budget_exhausted` | next call could pass the story's budget or the total ceiling | see "Budget" below |
| `failed` | see the error under the run | bad/missing key, no balance, or repeated errors; fix and run again |

## Budget

`NIE_LLM_BUDGET_USD` limits **all stories together**. Stories created in the reader have no
budget of their own and follow it, so to continue after `budget_exhausted`: raise the value in
`.env`, run `docker compose up -d`, and start the run again. A story created through the API
with an explicit `budget_usd` keeps that smaller limit.

## Stopping and restarting

`docker compose stop` gives the worker 90 seconds to finish the current model call and put the
run back in the queue. Pressing **Dừng lượt chạy** on a run whose worker is gone cancels it
once its heartbeat is stale, so the story is never locked.

If you serve the API under another host name, add it to `NIE_API_ALLOWED_HOSTS` (JSON list);
requests with other `Host` headers get HTTP 400.

## Recovery

Nothing needs manual repair. If the worker or machine stops mid-chapter, restart the stack.
The unfinished run is picked up again after its heartbeat goes stale (2 minutes) and resumes
from the last accepted scene.

## Where things are

- Cost per role and model: `GET /api/v1/writing/projects/{id}/usage`
- Why a choice was made: decision log in the reader or `/decisions`
- API docs: <http://127.0.0.1:8000/api/docs>
- Worker logs: `docker compose logs -f worker` (JSON, secrets redacted)
