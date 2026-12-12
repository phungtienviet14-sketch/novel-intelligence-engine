#Requires -Version 7.3
<#
.SYNOPSIS
    Prove that a snapshot made by backup.ps1 can be restored. Your real data is not touched.
.DESCRIPTION
    Restores the dump into a new, temporary database, compares row counts with the manifest,
    checks that every book file and model artifact the database refers to is in the backup
    with the right contents, then drops the temporary database it created.
.EXAMPLE
    .\scripts\restore-drill.ps1 -Snapshot D:\nie-backup\snapshots\20261211-120000
#>
param([Parameter(Mandatory)][string]$Snapshot)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "backup-common.ps1")
$Snapshot = (Resolve-Path -LiteralPath $Snapshot).Path
$destination = Split-Path -Parent (Split-Path -Parent $Snapshot)
Set-Location (Split-Path -Parent $PSScriptRoot)
$started = Get-Date

$manifest = Get-Content (Join-Path $Snapshot "manifest.json") -Raw | ConvertFrom-Json -AsHashtable
$dump = Join-Path $Snapshot "nie.dump"
if ((Get-FileHash $dump -Algorithm SHA256).Hash -ne $manifest.dump_sha256) {
    throw "Bản dump đã bị đổi hoặc hỏng: không khớp manifest."
}

function Test-Stored([string]$File, [string]$Sha) {
    (Test-Path -LiteralPath $File) -and (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -eq $Sha
}

$database = "nie_restore_check_$(Get-Date -Format 'yyyyMMddHHmmss')"
docker compose cp $dump postgres:/tmp/nie-restore.dump
Assert-Exit "copy dump"
# createdb fails if the name exists, so only a database made here is ever dropped.
docker compose exec -T postgres sh -c ('createdb -U "$POSTGRES_USER" {0}' -f $database)
Assert-Exit "createdb"
$problems = @()
try {
    docker compose exec -T postgres sh -c ('pg_restore -U "$POSTGRES_USER" -d {0} --exit-on-error /tmp/nie-restore.dump' -f $database)
    Assert-Exit "pg_restore"

    $restored = Get-RowCounts $database
    foreach ($table in $manifest.rows.Keys) {
        if ($restored[$table] -ne $manifest.rows[$table]) {
            $line = "bảng ${table}: manifest $($manifest.rows[$table]), khôi phục $($restored[$table])"
            # Counts are taken outside the dump's snapshot: a running app may have written in between.
            # Manifests made before app_running existed recorded only worker_running.
            if ($manifest.app_running -or $manifest.worker_running) { Write-Warning $line } else { $problems += $line }
        }
    }

    $books = @(Invoke-NieSql "SELECT file_sha256, file_path FROM source_revisions" $database)
    foreach ($line in $books) {
        $sha, $path = $line -split '\|', 2
        if (-not (Test-Stored (Join-Path $destination $path) $sha)) { $problems += "thiếu hoặc hỏng tệp sách $path" }
    }

    $hashes = @()
    if ((Invoke-NieSql "SELECT to_regclass('public.model_invocations') IS NOT NULL" $database) -eq "t") {
        $hashes = @(Invoke-NieSql ("SELECT request_sha256 FROM model_invocations WHERE request_sha256 IS NOT NULL " +
                "UNION SELECT response_sha256 FROM model_invocations WHERE response_sha256 IS NOT NULL") $database)
    }
    foreach ($sha in $hashes) {
        $file = Join-Path $destination "artifacts" $sha.Substring(0, 2) "$sha.json"
        if (-not (Test-Stored $file $sha)) { $problems += "thiếu hoặc hỏng artifact $sha" }
    }
}
finally {
    docker compose exec -T postgres sh -c ('dropdb -U "$POSTGRES_USER" {0}' -f $database)
    docker compose exec -T postgres rm -f /tmp/nie-restore.dump
}

if ($problems) {
    $problems | Select-Object -First 20 | ForEach-Object { Write-Host "  - $_" }
    throw "Khôi phục thử KHÔNG đạt: $($problems.Count) vấn đề."
}
$seconds = [int]((Get-Date) - $started).TotalSeconds
Write-Host ("Khôi phục thử đạt sau {0} giây: {1} bảng, {2} tệp sách, {3} artifact." -f $seconds, $manifest.rows.Count, $books.Count, $hashes.Count)
