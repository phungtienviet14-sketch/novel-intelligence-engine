# Shared by backup.ps1 and restore-drill.ps1 (dot-sourced).

function Assert-Exit([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}

# Runs SQL in the postgres container. -Database defaults to the app's own.
function Invoke-NieSql([string]$Sql, [string]$Database = "") {
    $target = if ($Database) { $Database } else { '"$POSTGRES_DB"' }
    $Sql | docker compose exec -T postgres sh -c ('psql -U "$POSTGRES_USER" -d {0} -At -v ON_ERROR_STOP=1' -f $target)
    Assert-Exit "psql"
}

function Get-RowCounts([string]$Database = "") {
    $tables = @(Invoke-NieSql "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1" $Database)
    $union = ($tables | ForEach-Object { "SELECT '$_', count(*) FROM public.$_" }) -join " UNION ALL "
    $counts = [ordered]@{}
    foreach ($line in Invoke-NieSql "$union ORDER BY 1" $Database) {
        $name, $count = $line -split '\|'
        $counts[$name] = [long]$count
    }
    $counts
}
