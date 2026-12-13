# Novel Intelligence Engine (NIE)

Local-first system that (1) turns long-form fiction into an evidence-backed, time-aware knowledge base and (2) autonomously writes new novels in separate Writing Projects. Specifications: `docs/spec/`. Architecture: `docs/architecture/ARCHITECTURE.md`. Decisions: `docs/adr/`.

Target machine: Windows 11, 16 GB RAM, no discrete GPU, external LLM APIs, Docker Desktop with WSL2.

## Write a novel automatically

Vietnamese user guide with screenshots: [`docs/HUONG_DAN_SU_DUNG.md`](docs/HUONG_DAN_SU_DUNG.md).

1. Put your DeepSeek key in `.env` as `NIE_LLM_API_KEY=` (never in chat or Git). Hard budget: `NIE_LLM_BUDGET_USD` (default 5).
2. `docker compose up -d --build`
3. Open <http://127.0.0.1:8000/reader>, create a story and note its id.
4. Record your right to send that story to the provider (default is deny, nothing leaves the machine without it). The reader page has a rights panel for this; the API (see [Rights grants](#rights-grants)) and the CLI do the same:
   `docker compose exec api python -m nie_core.rights_cli grant <story-id> --provider api.deepseek.com --basis OWN_WORK --attest "I am the author of this story"`.
   A continuation of an imported book cannot claim `OWN_WORK`; use `LICENSE`, `PUBLIC_DOMAIN` or `WRITTEN_PERMISSION`. `RESEARCH_EXCEPTION` is not accepted for any grant: a grant also covers writing new chapters, which that basis never allows. `LICENSE` and `WRITTEN_PERMISSION` also need `--evidence` (where the proof is kept). List grants with `... rights_cli status <story-id>`, withdraw them with `... rights_cli revoke <story-id>`.
5. Enter a chapter number and press run.

Code gates and a judge model check each chapter. A chapter that still fails after 2 rewrites (or whose judge never answers) is **not** added to the story: the run waits for your decision (`POST /writing/projects/{id}/runs/held` with `accept` or `rewrite`, or cancel). The latest chapter can be removed again with `DELETE /writing/projects/{id}/chapters/{n}`; its facts and threads are rolled back. Details: `docs/operations/WRITING_RUNBOOK.md`, `docs/adr/ADR-012-automatic-gates-and-budget.md`. Use `NIE_LLM_PROVIDER=mock` for a free dry run. Analysis of existing novels (ingestion, extraction) is postponed.

Prompt context stays bounded: only the last 25 chapter summaries, 120 facts and open threads are sent, so very long novels lose detail from old chapters until summary roll-ups are added.

## Rights grants

Content of a story is sent to an external provider only while an active grant names that provider's host name (the host of `NIE_LLM_BASE_URL`). The gate is checked before every attempt of every call and each decision is recorded. Starting a run without a grant is refused; withdrawing the grant during a run parks it (`waiting_for_input`), and starting it again after a new grant resumes the work. The mock provider needs no grant.

`GET /api/v1/writing/provider` returns that host name (`host`) and whether stories leave the machine at all (`external`, false for the mock provider).

| Request under `/api/v1/writing/projects/{id}/rights` | Effect |
|---|---|
| `GET` | Every grant of the story, newest first; `active` is false once revoked or expired |
| `POST` | Add a grant; 201 |
| `DELETE` | Revoke every grant of the story; returns `{"revoked": n}` |

```powershell
$url = "http://127.0.0.1:8000/api/v1/writing/projects/<story-id>/rights"
$body = @{ basis = "OWN_WORK"; providers = @("api.deepseek.com"); attestation = "I am the author of this story" } | ConvertTo-Json
Invoke-RestMethod $url -Method Post -ContentType "application/json; charset=utf-8" -Body $body
Invoke-RestMethod $url              # list
Invoke-RestMethod $url -Method Delete
```

`POST` fields (anything else is refused): `basis` (`OWN_WORK`, `LICENSE`, `PUBLIC_DOMAIN` or `WRITTEN_PERMISSION`), `providers` (1 to 10 bare host names, without scheme, port or path), `attestation` (at least 10 non-blank characters, at most 2000), `evidence_ref` (required for `LICENSE` and `WRITTEN_PERMISSION`: a file name, mail or link where the proof is kept) and optionally `expires_days` (1 to 3650; omit it for a grant that lasts until revoked). Grants made this way are recorded as created by `api`.

The API has no login. To keep a web page you visit from granting or revoking through your browser, `POST` and `DELETE` answer 403 to any `Origin` other than the API's own (the entries of `NIE_API_CORS_ORIGINS` are not accepted here either), and `POST` answers 415 unless the body is `application/json`. Scripts send no `Origin` and are unaffected. These checks do not stop other programs on your machine.

## Quick start (PowerShell)

```powershell
# 1. Local configuration (never commit .env)
Copy-Item .env.example .env        # then set a password in POSTGRES_PASSWORD and NIE_DATABASE_URL

# 2. Infrastructure
.\scripts\dev.ps1 infra            # docker compose up -d postgres

# 3. Python environment and schema
.\scripts\dev.ps1 sync             # uv sync
.\scripts\dev.ps1 migrate          # alembic upgrade head

# 4. Run
.\scripts\dev.ps1 api              # http://127.0.0.1:8000/api/docs
.\scripts\dev.ps1 worker           # in a second terminal

# 5. Check
.\scripts\dev.ps1 test             # pytest (integration tests need step 2)
.\scripts\dev.ps1 lint
```

Run everything in containers instead:

```powershell
docker compose up -d --build       # postgres, migrate, api, worker
docker compose ps
```

All published ports bind to `127.0.0.1`. The API is `http://127.0.0.1:8000/api/v1`.

## Automatic updates on the Windows machine

`pwsh -File .\scripts\cd.ps1 install -BackupDir <folder on another disk>` registers a Task Scheduler job that pulls `main` once CI is green, rebuilds, restarts `api` and `worker`, checks health and rolls back on failure. A database migration always waits for `cd.ps1 approve-migration` (or `-AutoMigrate`) and a backup first. Vietnamese guide: [`docs/operations/CD.md`](docs/operations/CD.md).

## Layout

| Path | Content |
|---|---|
| `apps/api/src/nie_api` | FastAPI app (thin routers) |
| `apps/web` | React + TypeScript UI (later phase) |
| `packages/nie_core` | Domain, persistence, services |
| `workers/src/nie_worker` | Background worker |
| `migrations` | Alembic migrations |
| `prompts`, `configs` | Versioned prompts, model profiles |
| `data` | Local sources, exports, checkpoints (ignored by Git) |
| `tests` | `unit`, `integration`, `evaluation`, `fixtures` |

## Safety defaults

- Secrets live only in `.env`. API keys and source passages are not logged.
- Default-deny rights gate: no story or book text reaches an external provider without a [rights grant](#rights-grants) for it. A grant is your own statement; the system cannot check it, so do not grant material you may not send there.
- The API is unauthenticated: keep it on localhost.
- Ports bind to localhost. Source originals are read-only after import.
