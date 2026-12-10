# Novel Intelligence Engine (NIE)

Local-first system that (1) turns long-form fiction into an evidence-backed, time-aware knowledge base and (2) autonomously writes new novels in separate Writing Projects. Specifications: `docs/spec/`. Architecture: `docs/architecture/ARCHITECTURE.md`. Decisions: `docs/adr/`.

Target machine: Windows 11, 16 GB RAM, no discrete GPU, external LLM APIs, Docker Desktop with WSL2.

## Write a novel automatically

Vietnamese user guide with screenshots: [`docs/HUONG_DAN_SU_DUNG.md`](docs/HUONG_DAN_SU_DUNG.md).

1. Put your DeepSeek key in `.env` as `NIE_LLM_API_KEY=` (never in chat or Git). Hard budget: `NIE_LLM_BUDGET_USD` (default 5).
2. `docker compose up -d --build`
3. Open <http://127.0.0.1:8000/reader>, create a story, enter a chapter number, press run.

No step waits for a person: code gates and a judge model check each chapter, and a chapter that still fails after 2 rewrites is kept and flagged. Details: `docs/operations/WRITING_RUNBOOK.md`, `docs/adr/ADR-012-automatic-gates-and-budget.md`. Use `NIE_LLM_PROVIDER=mock` for a free dry run. Analysis of existing novels (ingestion, extraction) is postponed.

Prompt context stays bounded: only the last 25 chapter summaries, 120 facts and open threads are sent, so very long novels lose detail from old chapters until summary roll-ups are added.

## Quick start (PowerShell)

```powershell
# 1. Local configuration (never commit .env)
Copy-Item .env.example .env        # then set a password in POSTGRES_PASSWORD and NIE_DATABASE_URL

# 2. Infrastructure
.\scripts\dev.ps1 infra            # docker compose up -d postgres redis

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
docker compose up -d --build       # postgres, redis, migrate, api, worker
docker compose ps
```

All published ports bind to `127.0.0.1`. The API is `http://127.0.0.1:8000/api/v1`.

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
- **Warning: there is no rights or consent gate yet.** Importing a book and starting a run sends its text to the configured external LLM provider. Do not import material you may not send there. A default-deny gate is being added (`docs/plans/p1-safety-plan.md`).
- Ports bind to localhost. Source originals are read-only after import.
