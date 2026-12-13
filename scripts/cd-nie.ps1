# Các bước riêng của NIE trong một vòng CD. Dot-source sau cd-core.ps1.
# NIE chạy bằng Docker Compose (project "nie"): postgres, migrate (alembic upgrade head), api, worker.
# `docker compose up` tự nâng cơ sở dữ liệu, nên CD so phiên bản DB với migration của bản mới TRƯỚC khi
# đổi gì: cần nâng thì phải có lời duyệt cho đúng phiên bản đích (hoặc bạn đã bật tự nâng) và một bản sao lưu.

$script:NieImage = 'nie-app:local'
$script:NiePrevImage = 'nie-app:cd-prev'
$script:NieReadyUrl = 'http://127.0.0.1:8000/api/v1/health/ready'

function Get-NieConfigPath { param([Parameter(Mandatory)]$Ctx) Join-Path $Ctx.StateDir 'config.json' }
function Get-NieApprovalPath { param([Parameter(Mandatory)]$Ctx) Join-Path $Ctx.StateDir 'approve-migration' }

function Get-NieConfig {
    param([Parameter(Mandatory)]$Ctx)
    $cfg = [ordered]@{ backup_dir = ''; auto_migrate = $false }
    $p = Get-NieConfigPath $Ctx
    if (Test-Path $p) {
        $loaded = Get-Content $p -Raw -Encoding utf8 | ConvertFrom-Json
        foreach ($k in @($cfg.Keys)) {
            if ($loaded.PSObject.Properties.Name -contains $k) { $cfg[$k] = $loaded.$k }
        }
    }
    [pscustomobject]$cfg
}

function Save-NieConfig {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)]$Config)
    $Config | ConvertTo-Json | Set-Content -Path (Get-NieConfigPath $Ctx) -Encoding utf8
}

function Get-AlembicHead {
    <#
    Phiên bản đích (head) từ nội dung các file migration: revision không là down_revision của file nào.
    $Sources: danh sách chuỗi nội dung file. Nhiều head (nhánh migration chưa gộp) thì ném lỗi.
    #>
    param([string[]]$Sources = @())
    $revs = [System.Collections.Generic.List[string]]::new()
    $downs = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($src in $Sources) {
        # -cmatch: phân biệt hoa thường, để không bắt nhầm dòng "Revision ID:" trong docstring.
        if ($src -cmatch '(?m)^revision(?:\s*:\s*[^=\r\n]+)?\s*=\s*["'']([^"'']+)["'']') { $revs.Add($Matches[1]) } else { continue }
        if ($src -cmatch '(?m)^down_revision(?:\s*:\s*[^=\r\n]+)?\s*=\s*(.+)$') {
            foreach ($m in [regex]::Matches($Matches[1], '["'']([^"'']+)["'']')) { [void]$downs.Add($m.Groups[1].Value) }
        }
    }
    $heads = @($revs | Where-Object { -not $downs.Contains($_) } | Select-Object -Unique)
    if ($heads.Count -eq 0) { throw 'Không tìm thấy migration nào.' }
    if ($heads.Count -gt 1) { throw "Có nhiều head migration: $($heads -join ', ')" }
    $heads[0]
}

function Get-NieCodeRevision {
    <# Phiên bản DB mà commit Sha cần, đọc thẳng từ git (chưa đổi thư mục). #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Sha)
    $names = Invoke-Git $Ctx.RepoRoot @('ls-tree', '--name-only', "$($Sha):migrations/versions")
    $sources = foreach ($n in @($names -split "`n" | Where-Object { $_ -like '*.py' })) {
        Invoke-Git $Ctx.RepoRoot @('show', "$($Sha):migrations/versions/$n")
    }
    Get-AlembicHead @($sources)
}

function Invoke-NieCompose {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string[]]$ComposeArgs, [switch]$AllowFail)
    Push-Location $Ctx.RepoRoot
    try { Invoke-Native docker (@('compose') + $ComposeArgs) -AllowFail:$AllowFail } finally { Pop-Location }
}

function Get-NieRunningServices {
    <# Các service đang chạy; Docker Desktop tắt thì trả rỗng. #>
    param([Parameter(Mandatory)]$Ctx)
    $r = Invoke-NieCompose $Ctx @('ps', '--status', 'running', '--services') -AllowFail
    if ($r.ExitCode -ne 0) { return @() }
    @($r.Output -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}

function Get-NieDbRevision {
    param([Parameter(Mandatory)]$Ctx)
    $sql = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1 -c "SELECT version_num FROM alembic_version"'
    $r = Invoke-NieCompose $Ctx @('exec', '-T', 'postgres', 'sh', '-c', $sql)
    ($r.Output -split "`n" | Where-Object { $_ } | Select-Object -Last 1).Trim()
}

function Invoke-NieBackup {
    <# Chạy scripts\backup.ps1 (pg_dump + chép dữ liệu) và trả thư mục bản sao. #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Destination)
    $script = Join-Path $Ctx.RepoRoot 'scripts' 'backup.ps1'
    $r = Invoke-Native pwsh @('-NoProfile', '-NonInteractive', '-File', $script, '-Destination', $Destination)
    $snap = Get-ChildItem (Join-Path $Destination 'snapshots') -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name | Select-Object -Last 1
    if (-not $snap -or -not (Test-Path (Join-Path $snap.FullName 'nie.dump'))) {
        throw "Sao lưu không tạo ra nie.dump. $($r.Output)"
    }
    $snap.FullName
}

function Save-NieImage {
    <# Giữ ảnh đang chạy dưới tên khác để quay về được nếu bản mới hỏng. #>
    param([Parameter(Mandatory)]$Ctx)
    $r = Invoke-Native docker @('image', 'inspect', $script:NieImage) -AllowFail
    if ($r.ExitCode -ne 0) { return $false }
    Invoke-Native docker @('image', 'tag', $script:NieImage, $script:NiePrevImage) | Out-Null
    $true
}

function Restore-NieImage {
    param([Parameter(Mandatory)]$Ctx)
    Invoke-Native docker @('image', 'tag', $script:NiePrevImage, $script:NieImage) | Out-Null
}

function Build-NieImage {
    param([Parameter(Mandatory)]$Ctx)
    Invoke-NieCompose $Ctx @('build') | Out-Null
}

function Start-NieStack {
    <# Dựng lại api và worker bằng ảnh đã build (service migrate chạy alembic upgrade head trước). #>
    param([Parameter(Mandatory)]$Ctx)
    Invoke-NieCompose $Ctx @('up', '-d', '--no-build') | Out-Null
}

function Test-NieHealthy {
    param([Parameter(Mandatory)]$Ctx, [int]$TimeoutSec = 180)
    if (-not (Wait-HttpOk $script:NieReadyUrl $TimeoutSec)) { return $false }
    (Get-NieRunningServices $Ctx) -contains 'worker'
}

function Stop-NieWorker {
    param([Parameter(Mandatory)]$Ctx)
    Invoke-NieCompose $Ctx @('stop', 'worker') -AllowFail | Out-Null
}

function Set-NieApproval {
    <# Ghi lời duyệt nâng DB tới đúng phiên bản đang chờ. #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Revision)
    Set-Content -Path (Get-NieApprovalPath $Ctx) -Value $Revision -Encoding utf8
}

function Test-NieApproved {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Revision)
    $p = Get-NieApprovalPath $Ctx
    (Test-Path $p) -and ((Get-Content $p -Raw -Encoding utf8).Trim() -eq $Revision)
}

function Invoke-NieRound {
    <# Một vòng CD cho NIE. Trả trạng thái cuối (chuỗi). #>
    param([Parameter(Mandatory)]$Ctx)
    $state = Get-CdState $Ctx

    # Stack tắt (hoặc Docker Desktop tắt): không đụng gì. Nếu cập nhật code lúc này, lần bạn tự bật
    # `docker compose up` sau đó có thể nâng DB mà chưa sao lưu.
    $services = @(Get-NieRunningServices $Ctx)
    if (-not ($services -contains 'postgres' -and $services -contains 'api')) {
        Write-CdNotice $Ctx $state 'NIE đang tắt (hoặc Docker Desktop chưa mở): không cập nhật.'
        Save-CdState $Ctx $state -Status 'nie_dang_tat' -Message 'NIE đang tắt'
        return $state.status
    }

    $c = Get-UpdateCandidate $Ctx $state
    if (-not $c.Proceed) { return $state.status }

    $config = Get-NieConfig $Ctx
    $dbBefore = Get-NieDbRevision $Ctx
    $target = Get-NieCodeRevision $Ctx $c.To
    $needsMigration = $dbBefore -ne $target

    if ($needsMigration) {
        $state.pending = [pscustomobject]@{ kind = 'migration'; from = $dbBefore; to = $target; sha = $c.To }
        if (-not $config.auto_migrate -and -not (Test-NieApproved $Ctx $target)) {
            Write-CdNotice $Ctx $state ("Bản $(Short $c.To) cần nâng cơ sở dữ liệu $dbBefore -> $target. Chờ bạn duyệt: " +
                "pwsh -File .\scripts\cd.ps1 approve-migration -BackupDir <thư mục ở ổ khác>") 'WARN'
            Save-CdState $Ctx $state -Status 'cho_duyet_migration' -Message "Cần duyệt nâng DB $dbBefore -> $target"
            return $state.status
        }
        if (-not $config.backup_dir) {
            Write-CdNotice $Ctx $state 'Đã duyệt nâng DB nhưng chưa có nơi sao lưu: chạy lại approve-migration với -BackupDir.' 'WARN'
            Save-CdState $Ctx $state -Status 'thieu_noi_sao_luu' -Message 'Chưa có nơi sao lưu'
            return $state.status
        }
    } else {
        $state.pending = $null
    }

    $changed = @(Get-ChangedFiles $Ctx $c.From $c.To)
    Write-CdLog $Ctx "Cập nhật $(Short $c.From) -> $(Short $c.To) ($($changed.Count) file đổi$(if ($needsMigration) { ", nâng DB $dbBefore -> $target" }))."
    Update-Checkout $Ctx $c.To

    if ($needsMigration) {
        try {
            $snapshot = Invoke-NieBackup $Ctx $config.backup_dir
            $state.last_backup = $snapshot
            Write-CdLog $Ctx "Đã sao lưu trước khi nâng DB: $snapshot"
        } catch {
            Write-CdLog $Ctx "Sao lưu lỗi, không nâng DB: $($_.Exception.Message)" 'ERROR'
            Reset-Checkout $Ctx $c.From
            Save-CdState $Ctx $state -Status 'loi_sao_luu' -Message 'Sao lưu lỗi, chưa cập nhật'
            return $state.status
        }
    }

    $hadImage = Save-NieImage $Ctx
    try {
        Build-NieImage $Ctx
        Start-NieStack $Ctx
        if (-not (Test-NieHealthy $Ctx)) { throw 'API hoặc worker không lên sau khi cập nhật.' }
        $dbAfter = Get-NieDbRevision $Ctx
        if ($dbAfter -ne $target) { throw "DB ở $dbAfter, mong đợi $target." }
    } catch {
        $err = $_.Exception.Message
        Write-CdLog $Ctx "Bản $(Short $c.To) hỏng: $err" 'ERROR'
        Add-BadSha $state $c.To
        $dbNow = '?'
        try { $dbNow = Get-NieDbRevision $Ctx } catch { }
        if ($dbNow -ne $dbBefore) {
            # DB đã đổi: code cũ có thể không chạy với lược đồ mới, nên KHÔNG tự lùi.
            # Dừng bộ viết để không ghi thêm, tạm dừng CD, chờ người xem.
            Stop-NieWorker $Ctx
            New-Item -ItemType File -Force -Path $Ctx.PausePath | Out-Null
            $msg = "DB đã đổi $dbBefore -> $dbNow mà bản mới không lên. Đã dừng worker và tạm dừng CD. " +
                "Bản sao lưu: $($state.last_backup). Xem docs\operations\CD.md mục 'Khi nâng DB hỏng'."
            Write-CdLog $Ctx $msg 'ERROR'
            Save-CdState $Ctx $state -Status 'can_xem_tay' -Message $msg
            return $state.status
        }
        try {
            Reset-Checkout $Ctx $c.From
            if ($hadImage) { Restore-NieImage $Ctx }
            Start-NieStack $Ctx
            $ok = Test-NieHealthy $Ctx
            Write-CdLog $Ctx "Đã quay về bản $(Short $c.From)$(if (-not $ok) { ' nhưng NIE chưa lên lại' })." $(if ($ok) { 'WARN' } else { 'ERROR' })
        } catch {
            Write-CdLog $Ctx "Quay về bản cũ cũng lỗi: $($_.Exception.Message). Tạm dừng CD, cần xem tay." 'ERROR'
            New-Item -ItemType File -Force -Path $Ctx.PausePath | Out-Null
        }
        Save-CdState $Ctx $state -Status 'loi_da_quay_ve' -Message "Bản $(Short $c.To) hỏng: $err"
        return $state.status
    }

    if ($needsMigration) {
        Remove-Item -Force -ErrorAction SilentlyContinue (Get-NieApprovalPath $Ctx)
        Write-CdLog $Ctx "Đã nâng DB $dbBefore -> $target."
    }
    $state.pending = $null
    $state.deployed_sha = $c.To
    $state.last_notice = ''
    Write-CdLog $Ctx "Đã cập nhật lên $(Short $c.To)."
    Save-CdState $Ctx $state -Status 'da_cap_nhat' -Message "Đã cập nhật lên $(Short $c.To)"
    $state.status
}
