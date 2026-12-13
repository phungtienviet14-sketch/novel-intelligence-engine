#Requires -Version 7.3
<#
.SYNOPSIS
    Tự động cập nhật NIE trên máy này khi nhánh main có bản mới đã qua CI.
.DESCRIPTION
    run               Một vòng kiểm và cập nhật (tác vụ Task Scheduler gọi lệnh này).
    status            Trạng thái, việc đang chờ bạn, và log gần nhất.
    approve-migration Duyệt một lần nâng cơ sở dữ liệu đang chờ (luôn sao lưu trước). Cần -BackupDir lần đầu.
    pause / resume    Tạm dừng / bật lại tự cập nhật.
    install           Đăng ký tác vụ 'nie-cd' chạy mỗi -IntervalMinutes phút khi bạn đăng nhập.
                      -BackupDir: nơi sao lưu trước mỗi lần nâng DB (nên ở ổ khác).
                      -AutoMigrate: tự nâng DB (vẫn sao lưu trước) mà không chờ duyệt từng lần. Mặc định tắt.
    uninstall         Gỡ tác vụ (không xoá log, không đụng dữ liệu).
    Chi tiết: docs\operations\CD.md
.EXAMPLE
    .\scripts\cd.ps1 install -BackupDir D:\nie-backup
    .\scripts\cd.ps1 status
    .\scripts\cd.ps1 approve-migration
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('run', 'status', 'approve-migration', 'pause', 'resume', 'install', 'uninstall')]
    [string]$Action = 'status',
    [int]$IntervalMinutes = 10,
    [string]$BackupDir = '',
    [switch]$AutoMigrate
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'cd-core.ps1')
. (Join-Path $PSScriptRoot 'cd-nie.ps1')

$repo = Split-Path -Parent $PSScriptRoot
$ctx = Initialize-CdContext -RepoRoot $repo -Name 'nie' -Branch 'main' -RequiredChecks @('check')

function Set-BackupDirIfGiven {
    if (-not $BackupDir) { return }
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupDir)
    New-Item -ItemType Directory -Force -Path $full | Out-Null
    if ([IO.Path]::GetPathRoot($full) -eq [IO.Path]::GetPathRoot($repo)) {
        Write-Warning 'Nơi sao lưu nằm cùng ổ với dự án: hỏng ổ là mất cả hai. Nên dùng ổ khác.'
    }
    $cfg = Get-NieConfig $ctx
    $cfg.backup_dir = $full
    Save-NieConfig $ctx $cfg
    Write-Host "Nơi sao lưu: $full"
}

switch ($Action) {
    'run' {
        $lock = Enter-CdLock 'nie'
        if (-not $lock) { Write-Host 'Một vòng khác đang chạy.'; exit 0 }
        try {
            Invoke-NieRound $ctx | Out-Null
        } catch {
            Write-CdLog $ctx "Vòng CD lỗi: $($_.Exception.Message)" 'ERROR'
            $state = Get-CdState $ctx
            Save-CdState $ctx $state -Status 'loi' -Message $_.Exception.Message
            exit 1
        } finally {
            Exit-CdLock $lock
        }
    }
    'status' {
        Show-CdStatus $ctx
        $cfg = Get-NieConfig $ctx
        Write-Host "`nNơi sao lưu: $(if ($cfg.backup_dir) { $cfg.backup_dir } else { '(chưa đặt)' })   Tự nâng DB: $(if ($cfg.auto_migrate) { 'bật' } else { 'tắt, chờ duyệt từng lần' })"
    }
    'approve-migration' {
        Set-BackupDirIfGiven
        $state = Get-CdState $ctx
        if (-not $state.pending -or $state.pending.kind -ne 'migration') {
            Write-Host 'Không có lần nâng DB nào đang chờ. Chạy `.\scripts\cd.ps1 run` để kiểm bản mới trước.'
            exit 0
        }
        if (-not (Get-NieConfig $ctx).backup_dir) {
            throw 'Chưa có nơi sao lưu: chạy lại với -BackupDir <thư mục ở ổ khác>.'
        }
        Set-NieApproval $ctx $state.pending.to
        $state.last_notice = ''
        Save-CdState $ctx $state
        Write-CdLog $ctx "Bạn đã duyệt nâng DB $($state.pending.from) -> $($state.pending.to) (sẽ sao lưu trước)."
        Write-Host 'Vòng tới sẽ sao lưu rồi nâng DB. Muốn làm ngay: .\scripts\cd.ps1 run'
    }
    'pause' {
        New-Item -ItemType File -Force -Path $ctx.PausePath | Out-Null
        Write-CdLog $ctx 'Bạn đã tạm dừng tự cập nhật.'
    }
    'resume' {
        Remove-Item -Force -ErrorAction SilentlyContinue $ctx.PausePath
        $state = Get-CdState $ctx
        $state.bad_shas = @()
        $state.last_notice = ''
        Save-CdState $ctx $state -Status 'cho_vong_sau' -Message 'Đã bật lại'
        Write-CdLog $ctx 'Bạn đã bật lại tự cập nhật (xoá danh sách bản hỏng).'
    }
    'install' {
        Set-BackupDirIfGiven
        if ($AutoMigrate) {
            $cfg = Get-NieConfig $ctx
            if (-not $cfg.backup_dir) { throw 'Tự nâng DB cần nơi sao lưu: thêm -BackupDir.' }
            $cfg.auto_migrate = $true
            Save-NieConfig $ctx $cfg
            Write-Host 'Đã bật tự nâng DB (vẫn sao lưu trước mỗi lần).'
        }
        Register-CdTask -TaskName 'nie-cd' -ScriptPath (Join-Path $PSScriptRoot 'cd.ps1') -IntervalMinutes $IntervalMinutes `
            -Description 'Tự cập nhật NIE từ GitHub khi main có bản mới đã qua CI.'
        Write-Host "Đã đăng ký tác vụ 'nie-cd' (mỗi $IntervalMinutes phút khi bạn đăng nhập)."
        Write-Host 'Xem tình hình: .\scripts\cd.ps1 status'
    }
    'uninstall' {
        if (Get-ScheduledTask -TaskName 'nie-cd' -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName 'nie-cd' -Confirm:$false
            Write-Host "Đã gỡ tác vụ 'nie-cd'."
        }
    }
}
