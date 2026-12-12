#Requires -Version 7.3
<#
.SYNOPSIS
    Back up the database, the imported books and the model artifacts to a folder you choose.
.DESCRIPTION
    Each run adds a snapshot folder under <Destination>\snapshots. Book files and artifacts
    never change once written, so they are copied into shared folders and only new ones move.
    .env and API keys are never copied. Check a snapshot with restore-drill.ps1.
.EXAMPLE
    .\scripts\backup.ps1 -Destination D:\nie-backup
#>
param([Parameter(Mandatory)][string]$Destination)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "backup-common.ps1")
$app = Split-Path -Parent $PSScriptRoot
# Resolve a relative -Destination against where the user stands, before moving to the project.
$Destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
Set-Location $app

if ([IO.Path]::GetPathRoot($Destination) -eq [IO.Path]::GetPathRoot($app)) {
    Write-Warning "Đích nằm cùng ổ với dự án: hỏng ổ là mất cả hai. Nên dùng ổ khác."
}
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$snapshot = Join-Path $Destination "snapshots" $stamp
New-Item -ItemType Directory -Force -Path $snapshot | Out-Null

# The worker and the api both write (chapters, approvals, rights), and the row counts are read
# after the dump, outside its snapshot: while either runs, the counts may differ from the dump.
$running = @(docker compose ps --status running --services)
Assert-Exit "docker compose ps"
$appRunning = [bool]($running | Where-Object { $_ -in "worker", "api" })
if ($appRunning) {
    Write-Warning "Bộ viết hoặc API đang chạy: bản dump vẫn nhất quán, nhưng số hàng ghi trong manifest có thể lệch."
}

# Dump inside the container, then copy: no binary data through the PowerShell pipeline.
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/nie-backup.dump'
Assert-Exit "pg_dump"
docker compose cp postgres:/tmp/nie-backup.dump (Join-Path $snapshot "nie.dump")
Assert-Exit "copy dump"
docker compose exec -T postgres rm -f /tmp/nie-backup.dump
Assert-Exit "remove temporary dump"

$counts = Get-RowCounts

# The database is dumped first: a file is always written before the row that names it.
foreach ($folder in "originals", "artifacts") {
    $source = Join-Path $app "data" $folder
    if (Test-Path $source) {
        robocopy $source (Join-Path $Destination $folder) /E /XF *.tmp /R:2 /W:5 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy $folder failed: $LASTEXITCODE" }  # 0-7 mean success
    }
}

[ordered]@{
    created_at     = (Get-Date).ToUniversalTime().ToString("o")
    dump_sha256    = (Get-FileHash (Join-Path $snapshot "nie.dump") -Algorithm SHA256).Hash
    app_running    = $appRunning
    rows           = $counts
} | ConvertTo-Json | Set-Content (Join-Path $snapshot "manifest.json")

Write-Host "Đã sao lưu vào $snapshot"
Write-Host "Thử khôi phục: .\scripts\restore-drill.ps1 -Snapshot `"$snapshot`""
