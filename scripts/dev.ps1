param(
    [Parameter(Position = 0)][string]$Task = "help",
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# Package roots are importable without an editable install.
$env:PYTHONPATH = (@("packages", "apps/api/src", "workers/src") | ForEach-Object { Join-Path $root $_ }) -join [IO.Path]::PathSeparator

switch ($Task) {
    "infra"   { docker compose up -d postgres redis }
    "down"    { docker compose down }
    "status"  { docker compose ps }
    "sync"    { uv sync }
    "migrate" { uv run alembic upgrade head; if ($LASTEXITCODE -eq 0) { uv run python -m nie_core.db.roles } }
    "api"     { uv run uvicorn nie_api.main:create_app --factory --host 127.0.0.1 --port 8000 --reload --reload-dir apps --reload-dir packages }
    "worker"  { uv run python -m nie_worker.main }
    "test"    { uv run pytest @Rest }
    "lint"    { uv run ruff check .; uv run ruff format --check . }
    default   { Write-Host "Usage: .\scripts\dev.ps1 <infra|down|status|sync|migrate|api|worker|test|lint>" }
}
