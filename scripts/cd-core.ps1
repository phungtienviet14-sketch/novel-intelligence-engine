# Phần dùng chung của tự động cập nhật (CD) kiểu "kéo" trên một máy Windows.
# Được dot-source bởi cd.ps1 và bởi bộ test Pester. Không tự chạy gì khi nạp.
#
# Ý tưởng: Task Scheduler gọi cd.ps1 vài phút một lần. Mỗi vòng chỉ cập nhật khi
#   - thư mục đang ở nhánh chính và không có sửa đổi chưa commit (đang có phiên sửa code thì bỏ qua),
#   - bản mới trên GitHub là fast-forward của bản đang chạy,
#   - CI của đúng commit đó đã xanh,
# rồi cài, kiểm, và quay về bản cũ nếu hỏng. Không cần mở cổng, không cần runner trên máy.

Set-StrictMode -Version 3.0

function Invoke-Native {
    <# Chạy lệnh ngoài, gom stdout+stderr, ném lỗi khi mã thoát khác 0 (trừ khi -AllowFail). #>
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [switch]$AllowFail
    )
    $PSNativeCommandUseErrorActionPreference = $false
    $output = & $FilePath @ArgumentList 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $text = ($output -join "`n").Trim()
    if ($code -ne 0 -and -not $AllowFail) {
        throw "$FilePath $($ArgumentList -join ' ') lỗi (mã $code): $text"
    }
    [pscustomobject]@{ ExitCode = $code; Output = $text }
}

function Invoke-Git {
    param([Parameter(Mandatory)][string]$Repo, [Parameter(Mandatory)][string[]]$GitArgs)
    (Invoke-Native git (@('-C', $Repo) + $GitArgs)).Output
}

function Initialize-CdContext {
    <# Gom đường dẫn và cấu hình của một vòng CD vào một đối tượng. #>
    param(
        [Parameter(Mandatory)][string]$RepoRoot,
        [Parameter(Mandatory)][string]$Name,
        [string]$Branch = 'main',
        [string[]]$RequiredChecks = @(),
        [string]$StateDir = ''
    )
    if (-not $StateDir) { $StateDir = Join-Path $RepoRoot 'data' 'deploy' }
    New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
    [pscustomobject]@{
        Name           = $Name
        RepoRoot       = (Resolve-Path $RepoRoot).Path
        Branch         = $Branch
        RequiredChecks = $RequiredChecks
        StateDir       = $StateDir
        LogPath        = Join-Path $StateDir 'cd.log'
        StatePath      = Join-Path $StateDir 'state.json'
        PausePath      = Join-Path $StateDir 'PAUSE'
    }
}

function Write-CdLog {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Message, [ValidateSet('INFO', 'WARN', 'ERROR')][string]$Level = 'INFO')
    # Giữ log gọn: quá 1 MB thì dời sang cd.log.1 (chỉ giữ một bản cũ).
    if ((Test-Path $Ctx.LogPath) -and (Get-Item $Ctx.LogPath).Length -gt 1MB) {
        Move-Item -Force $Ctx.LogPath "$($Ctx.LogPath).1"
    }
    $line = '{0} [{1}] {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Level, $Message
    Add-Content -Path $Ctx.LogPath -Value $line -Encoding utf8
    Write-Host $line
}

function Get-CdState {
    param([Parameter(Mandatory)]$Ctx)
    $default = [ordered]@{
        deployed_sha  = ''
        status        = 'chua_chay'
        message       = ''
        updated_at    = ''
        bad_shas      = @()
        last_notice   = ''
        pending       = $null   # việc đang chờ bạn (vd. duyệt nâng cơ sở dữ liệu)
        last_backup   = ''
    }
    if (-not (Test-Path $Ctx.StatePath)) { return [pscustomobject]$default }
    try {
        $loaded = Get-Content $Ctx.StatePath -Raw -Encoding utf8 | ConvertFrom-Json
    } catch {
        return [pscustomobject]$default
    }
    foreach ($k in $default.Keys) {
        if (-not ($loaded.PSObject.Properties.Name -contains $k)) {
            $loaded | Add-Member -NotePropertyName $k -NotePropertyValue $default[$k]
        }
    }
    $loaded.bad_shas = @($loaded.bad_shas)
    $loaded
}

function Save-CdState {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)]$State, [string]$Status, [string]$Message)
    if ($Status) { $State.status = $Status }
    if ($PSBoundParameters.ContainsKey('Message')) { $State.message = $Message }
    $State.updated_at = (Get-Date).ToString('o')
    $tmp = "$($Ctx.StatePath).tmp"
    $State | ConvertTo-Json -Depth 5 | Set-Content -Path $tmp -Encoding utf8
    Move-Item -Force $tmp $Ctx.StatePath
}

function Write-CdNotice {
    <# Ghi một thông báo lặp lại (đang chờ CI, đang chờ duyệt...) chỉ một lần cho mỗi nội dung, để log không phình. #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)]$State, [Parameter(Mandatory)][string]$Message, [string]$Level = 'INFO')
    if ($State.last_notice -ne $Message) {
        Write-CdLog $Ctx $Message $Level
        $State.last_notice = $Message
    }
}

function Enter-CdLock {
    <# Khoá theo tên: hai vòng không chạy chồng nhau. Trả $null nếu vòng khác đang giữ. #>
    param([Parameter(Mandatory)][string]$Name)
    $mutex = [System.Threading.Mutex]::new($false, "Local\cd-$Name")
    try {
        if ($mutex.WaitOne(0)) { return $mutex }
    } catch [System.Threading.AbandonedMutexException] {
        return $mutex   # vòng trước chết giữa chừng: khoá vẫn về tay mình
    }
    $mutex.Dispose()
    $null
}

function Exit-CdLock {
    param($Mutex)
    if ($Mutex) {
        try { $Mutex.ReleaseMutex() } catch { }
        $Mutex.Dispose()
    }
}

function Get-CheckoutProblem {
    <# Trả lý do không được đụng vào thư mục (đang ở nhánh khác, có sửa đổi chưa commit), hoặc $null. #>
    param([Parameter(Mandatory)]$Ctx)
    $branch = Invoke-Git $Ctx.RepoRoot @('rev-parse', '--abbrev-ref', 'HEAD')
    if ($branch -ne $Ctx.Branch) {
        return "thư mục đang ở nhánh '$branch', không phải '$($Ctx.Branch)' (có thể đang có phiên sửa code)"
    }
    $dirty = Invoke-Git $Ctx.RepoRoot @('status', '--porcelain', '--untracked-files=no')
    if ($dirty) {
        return 'có file đã sửa mà chưa commit trong thư mục (có thể đang có phiên sửa code)'
    }
    $null
}

function Get-RemoteHead {
    param([Parameter(Mandatory)]$Ctx)
    Invoke-Git $Ctx.RepoRoot @('fetch', '--quiet', 'origin', $Ctx.Branch) | Out-Null
    Invoke-Git $Ctx.RepoRoot @('rev-parse', "origin/$($Ctx.Branch)")
}

function Get-LocalHead {
    param([Parameter(Mandatory)]$Ctx)
    Invoke-Git $Ctx.RepoRoot @('rev-parse', 'HEAD')
}

function Test-FastForward {
    <# $true khi From là tổ tiên của To (cập nhật không viết lại lịch sử). #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$From, [Parameter(Mandatory)][string]$To)
    (Invoke-Native git @('-C', $Ctx.RepoRoot, 'merge-base', '--is-ancestor', $From, $To) -AllowFail).ExitCode -eq 0
}

function Get-ChangedFiles {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$From, [Parameter(Mandatory)][string]$To)
    $out = Invoke-Git $Ctx.RepoRoot @('diff', '--name-only', $From, $To)
    if (-not $out) { return @() }
    @($out -split "`n" | Where-Object { $_ })
}

function Update-Checkout {
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Sha)
    Invoke-Git $Ctx.RepoRoot @('merge', '--ff-only', '--quiet', $Sha) | Out-Null
}

function Reset-Checkout {
    <# Quay nhánh chính về bản cũ. Chỉ gọi sau khi đã kiểm thư mục sạch ở đầu vòng. #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Sha)
    Invoke-Git $Ctx.RepoRoot @('reset', '--hard', '--quiet', $Sha) | Out-Null
}

function Get-GitHubSlug {
    <# "owner/repo" từ URL của origin (https hoặc ssh), hoặc $null nếu không phải GitHub. #>
    param([Parameter(Mandatory)][string]$RemoteUrl)
    if ($RemoteUrl -match 'github\.com[:/]+([^/\s]+)/([^/\s]+?)(\.git)?/?$') {
        return "$($Matches[1])/$($Matches[2])"
    }
    $null
}

function Resolve-CiVerdict {
    <#
    Quyết định CI của một commit từ danh sách check run (dạng trả về của GitHub API).
    success: mọi check bắt buộc đều có và xanh, không check nào đỏ.
    pending: còn check đang chạy, hoặc check bắt buộc chưa xuất hiện.
    failure: có check kết thúc đỏ.
    #>
    param([object[]]$CheckRuns = @(), [string[]]$RequiredChecks = @())
    $ok = @('success', 'skipped', 'neutral')
    $runs = @($CheckRuns | Where-Object { $_ })
    foreach ($run in $runs) {
        if ($run.status -eq 'completed' -and $run.conclusion -notin $ok) { return 'failure' }
    }
    if (@($runs | Where-Object { $_.status -ne 'completed' }).Count -gt 0) { return 'pending' }
    if ($runs.Count -eq 0) { return 'pending' }
    foreach ($name in $RequiredChecks) {
        $match = @($runs | Where-Object { $_.name -eq $name })
        if ($match.Count -eq 0) { return 'pending' }
        if (@($match | Where-Object { $_.conclusion -ne 'success' }).Count -gt 0) { return 'failure' }
    }
    'success'
}

function Get-CiVerdict {
    <# Hỏi GitHub (repo công khai, không cần khoá; có $env:GITHUB_TOKEN thì dùng để tăng hạn mức). #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)][string]$Sha)
    $url = Invoke-Git $Ctx.RepoRoot @('remote', 'get-url', 'origin')
    $slug = Get-GitHubSlug $url
    if (-not $slug) { throw "origin không phải GitHub: không kiểm được CI" }
    $headers = @{ Accept = 'application/vnd.github+json'; 'User-Agent' = "cd-$($Ctx.Name)" }
    if ($env:GITHUB_TOKEN) { $headers.Authorization = "Bearer $env:GITHUB_TOKEN" }
    $resp = Invoke-RestMethod -Uri "https://api.github.com/repos/$slug/commits/$Sha/check-runs?per_page=100" -Headers $headers -TimeoutSec 30
    Resolve-CiVerdict -CheckRuns @($resp.check_runs) -RequiredChecks $Ctx.RequiredChecks
}

function Wait-HttpOk {
    <# Chờ một địa chỉ cục bộ trả 2xx trong tối đa TimeoutSec giây. #>
    param([Parameter(Mandatory)][string]$Url, [int]$TimeoutSec = 120)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    do {
        try {
            $r = Invoke-WebRequest -Uri $Url -TimeoutSec 5 -SkipHttpErrorCheck
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300) { return $true }
        } catch { }
        Start-Sleep -Seconds 3
    } while ((Get-Date) -lt $deadline)
    $false
}

function Short { param([string]$Sha) if ($Sha.Length -gt 7) { $Sha.Substring(0, 7) } else { $Sha } }

function Get-UpdateCandidate {
    <#
    Phần chung đầu mỗi vòng: tạm dừng, thư mục, bản mới, fast-forward, sha đã hỏng, CI.
    Trả @{ Proceed = $true; From; To } khi được cập nhật; ngược lại Proceed = $false (đã ghi log/trạng thái).
    #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)]$State)
    $no = [pscustomobject]@{ Proceed = $false; From = ''; To = '' }
    if (Test-Path $Ctx.PausePath) {
        Write-CdNotice $Ctx $State 'Đang tạm dừng (có file PAUSE): không cập nhật.'
        Save-CdState $Ctx $State -Status 'tam_dung' -Message 'Đang tạm dừng'
        return $no
    }
    $problem = Get-CheckoutProblem $Ctx
    if ($problem) {
        Write-CdNotice $Ctx $State "Bỏ qua: $problem." 'WARN'
        Save-CdState $Ctx $State -Status 'bo_qua' -Message $problem
        return $no
    }
    $local = Get-LocalHead $Ctx
    $remote = Get-RemoteHead $Ctx
    if ($local -eq $remote) {
        if ($State.deployed_sha -ne $local) { $State.deployed_sha = $local }
        Save-CdState $Ctx $State -Status 'moi_nhat' -Message "Đang chạy bản mới nhất $(Short $local)"
        return $no
    }
    if ($remote -in $State.bad_shas) {
        Write-CdNotice $Ctx $State "Bản $(Short $remote) đã hỏng ở lần trước: chờ bản mới hơn." 'WARN'
        Save-CdState $Ctx $State -Status 'cho_ban_sua' -Message "Bản $(Short $remote) đã hỏng, chờ bản mới hơn"
        return $no
    }
    if (-not (Test-FastForward $Ctx $local $remote)) {
        Write-CdNotice $Ctx $State "Bỏ qua: bản trên máy ($(Short $local)) có commit không nằm trên GitHub, không cập nhật thẳng được." 'WARN'
        Save-CdState $Ctx $State -Status 'bo_qua' -Message 'Lịch sử lệch với GitHub'
        return $no
    }
    $verdict = Get-CiVerdict $Ctx $remote
    switch ($verdict) {
        'pending' {
            Write-CdNotice $Ctx $State "Bản $(Short $remote) đang chờ CI."
            Save-CdState $Ctx $State -Status 'cho_ci' -Message "Bản $(Short $remote) đang chờ CI"
            return $no
        }
        'failure' {
            Write-CdNotice $Ctx $State "Bản $(Short $remote) có CI đỏ: không cập nhật." 'WARN'
            Save-CdState $Ctx $State -Status 'ci_do' -Message "CI của $(Short $remote) đỏ"
            return $no
        }
    }
    [pscustomobject]@{ Proceed = $true; From = $local; To = $remote }
}

function Add-BadSha {
    param([Parameter(Mandatory)]$State, [Parameter(Mandatory)][string]$Sha)
    $State.bad_shas = @(@($State.bad_shas) + $Sha | Select-Object -Unique | Select-Object -Last 20)
}

function Show-CdStatus {
    param([Parameter(Mandatory)]$Ctx, [int]$Lines = 15)
    $state = Get-CdState $Ctx
    Write-Host "Trạng thái : $($state.status)"
    Write-Host "Ghi chú    : $($state.message)"
    Write-Host "Bản đang chạy: $(Short $state.deployed_sha)   (cập nhật lúc $($state.updated_at))"
    Write-Host "Tạm dừng   : $(if (Test-Path $Ctx.PausePath) { 'CÓ' } else { 'không' })"
    if ($state.pending) { Write-Host "Đang chờ bạn: $($state.pending | ConvertTo-Json -Compress)" }
    if ($state.last_backup) { Write-Host "Sao lưu gần nhất: $($state.last_backup)" }
    if (Test-Path $Ctx.LogPath) {
        Write-Host "`n$Lines dòng log cuối ($($Ctx.LogPath)):"
        Get-Content $Ctx.LogPath -Tail $Lines -Encoding utf8
    }
}

function Register-CdTask {
    <# Đăng ký tác vụ Task Scheduler chạy cd.ps1 mỗi IntervalMinutes phút khi bạn đăng nhập. #>
    param(
        [Parameter(Mandatory)][string]$TaskName,
        [Parameter(Mandatory)][string]$ScriptPath,
        [int]$IntervalMinutes = 10,
        [string]$Description = ''
    )
    $pwsh = (Get-Command pwsh -ErrorAction Stop).Source
    $action = New-ScheduledTaskAction -Execute $pwsh -WorkingDirectory (Split-Path -Parent (Split-Path -Parent $ScriptPath)) `
        -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ScriptPath`" run"
    # Lặp mãi (10 năm) kể từ lúc cài, cộng một vòng ngay khi bạn đăng nhập.
    $trigger = @(
        (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
            -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)),
        (New-ScheduledTaskTrigger -AtLogOn -User ([Security.Principal.WindowsIdentity]::GetCurrent().Name))
    )
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Hours 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) `
        -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description $Description -Force | Out-Null
}
