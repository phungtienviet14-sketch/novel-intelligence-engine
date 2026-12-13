# Pester 5. Chạy: Invoke-Pester -Path scripts/cd.Tests.ps1 -Output Detailed  (CI chạy trên windows-latest)
# Repo git tạm thay cho GitHub; Docker, sao lưu và GitHub API được giả lập.

BeforeAll {
    . (Join-Path $PSScriptRoot 'cd-core.ps1')
    . (Join-Path $PSScriptRoot 'cd-nie.ps1')

    function New-Commit([string]$Repo, [hashtable]$Files) {
        foreach ($k in $Files.Keys) {
            $path = Join-Path $Repo $k
            New-Item -ItemType Directory -Force (Split-Path -Parent $path) | Out-Null
            Set-Content -Path $path -Value $Files[$k]
        }
        git -C $Repo add -A | Out-Null
        git -C $Repo -c user.name=t -c user.email=t@example.invalid commit -q -m 'edit' | Out-Null
        (git -C $Repo rev-parse HEAD).Trim()
    }

    function Migration([string]$Rev, [string]$Down) {
        $d = if ($Down) { "`"$Down`"" } else { 'None' }
        "`"`"`"doc`n`nRevision ID: $Rev`nRevises: $Down`n`"`"`"`nrevision = `"$Rev`"`ndown_revision = $d`n"
    }

    function New-Fixture {
        $root = Join-Path ([IO.Path]::GetTempPath()) ("niecd-" + [guid]::NewGuid().ToString('N'))
        $origin = Join-Path $root 'origin.git'
        $work = Join-Path $root 'work'
        $dev = Join-Path $root 'dev'
        New-Item -ItemType Directory -Force $root | Out-Null
        git init -q --bare -b main $origin | Out-Null
        git clone -q $origin $dev 2>$null | Out-Null
        git -C $dev checkout -q -b main 2>$null | Out-Null
        New-Commit $dev @{
            'migrations/versions/0001_a.py' = (Migration '0001' '')
            'migrations/versions/0002_b.py' = (Migration '0002' '0001')
            'app.py'                        = 'v1'
        } | Out-Null
        git -C $dev push -q origin main 2>$null | Out-Null
        git clone -q $origin $work 2>$null | Out-Null
        $ctx = Initialize-CdContext -RepoRoot $work -Name 'nietest' -RequiredChecks @('check') -StateDir (Join-Path $root 'state')
        [pscustomobject]@{ Root = $root; Dev = $dev; Work = $work; Ctx = $ctx }
    }

    function Push-Dev($F, [hashtable]$Files = @{ 'app.py' = 'v2' }) {
        $sha = New-Commit $F.Dev $Files
        git -C $F.Dev push -q origin main 2>$null | Out-Null
        $sha
    }

    function Push-Migration($F) {
        Push-Dev $F @{ 'migrations/versions/0003_c.py' = (Migration '0003' '0002'); 'app.py' = 'v2' }
    }

    function Head($F) { (git -C $F.Work rev-parse HEAD).Trim() }
}

Describe 'Get-AlembicHead' {
    It 'tìm head của chuỗi tuyến tính, không bắt nhầm docstring' {
        Get-AlembicHead @((Migration '0001' ''), (Migration '0002' '0001'), (Migration '0003' '0002')) | Should -Be '0003'
    }
    It 'hiểu down_revision dạng tuple (migration gộp)' {
        $merge = "revision = 'm1'`ndown_revision = ('0002', 'x1')`n"
        Get-AlembicHead @((Migration '0001' ''), (Migration '0002' '0001'), (Migration 'x1' '0001'), $merge) | Should -Be 'm1'
    }
    It 'hiểu chú thích kiểu: revision: str = ...' {
        Get-AlembicHead @("revision: str = `"a`"`ndown_revision: str | None = None", "revision: str = `"b`"`ndown_revision: str | None = `"a`"") | Should -Be 'b'
    }
    It 'báo lỗi khi có hai head' {
        { Get-AlembicHead @((Migration '0001' ''), (Migration '0002' '0001'), (Migration 'x1' '0001')) } | Should -Throw '*nhiều head*'
    }
    It 'đọc đúng head 0019 từ các migration thật của repo' {
        $files = Get-ChildItem (Join-Path $PSScriptRoot '..' 'migrations' 'versions') -Filter *.py
        Get-AlembicHead @($files | ForEach-Object { Get-Content $_ -Raw }) | Should -Match '^\d{4}$'
    }
}

Describe 'Invoke-NieRound' {
    BeforeEach {
        $script:F = New-Fixture
        $script:Db = '0002'
        $script:Calls = [System.Collections.Generic.List[string]]::new()
        Mock Get-CiVerdict { 'success' }
        Mock Get-NieRunningServices { @('postgres', 'api', 'worker') }
        Mock Get-NieDbRevision { $script:Db }
        Mock Invoke-NieBackup { $script:Calls.Add('backup'); 'D:\b\snapshots\1' }
        Mock Save-NieImage { $script:Calls.Add('save'); $true }
        Mock Restore-NieImage { $script:Calls.Add('restore') }
        Mock Build-NieImage { $script:Calls.Add('build') }
        Mock Start-NieStack {
            $script:Calls.Add('up')
            # Bản code trên đĩa quyết định DB được nâng tới đâu, như service migrate thật.
            $script:Db = Get-AlembicHead @(Get-ChildItem (Join-Path $script:F.Work 'migrations/versions') -Filter *.py | ForEach-Object { Get-Content $_ -Raw })
        }
        Mock Test-NieHealthy { $true }
        Mock Stop-NieWorker { $script:Calls.Add('stopworker') }
    }
    AfterEach {
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $script:F.Root
    }

    It 'không làm gì khi NIE đang tắt' {
        Mock Get-NieRunningServices { @() }
        Push-Dev $F | Out-Null
        Invoke-NieRound $F.Ctx | Should -Be 'nie_dang_tat'
        Should -Invoke Get-CiVerdict -Exactly -Times 0
    }

    It 'cập nhật bản không đổi DB mà không sao lưu' {
        $new = Push-Dev $F
        Invoke-NieRound $F.Ctx | Should -Be 'da_cap_nhat'
        Head $F | Should -Be $new
        $Calls | Should -Not -Contain 'backup'
        ($Calls -join ',') | Should -Be 'save,build,up'
    }

    It 'chờ duyệt khi bản mới cần nâng DB, không đổi gì' {
        $old = Head $F
        $new = Push-Migration $F
        Invoke-NieRound $F.Ctx | Should -Be 'cho_duyet_migration'
        Head $F | Should -Be $old
        $Calls.Count | Should -Be 0
        $p = (Get-CdState $F.Ctx).pending
        $p.from | Should -Be '0002'
        $p.to | Should -Be '0003'
        $p.sha | Should -Be $new
    }

    It 'đã duyệt nhưng chưa có nơi sao lưu thì vẫn chờ' {
        Push-Migration $F | Out-Null
        Set-NieApproval $F.Ctx '0003'
        Invoke-NieRound $F.Ctx | Should -Be 'thieu_noi_sao_luu'
        $Calls.Count | Should -Be 0
    }

    It 'lời duyệt cho phiên bản khác không có tác dụng' {
        Push-Migration $F | Out-Null
        Save-NieConfig $F.Ctx ([pscustomobject]@{ backup_dir = 'D:\b'; auto_migrate = $false })
        Set-NieApproval $F.Ctx '0099'
        Invoke-NieRound $F.Ctx | Should -Be 'cho_duyet_migration'
    }

    It 'đã duyệt: sao lưu trước, rồi build và nâng DB, rồi xoá lời duyệt' {
        $new = Push-Migration $F
        Save-NieConfig $F.Ctx ([pscustomobject]@{ backup_dir = 'D:\b'; auto_migrate = $false })
        Set-NieApproval $F.Ctx '0003'
        Invoke-NieRound $F.Ctx | Should -Be 'da_cap_nhat'
        ($Calls -join ',') | Should -Be 'backup,save,build,up'
        Head $F | Should -Be $new
        $Db | Should -Be '0003'
        Test-Path (Get-NieApprovalPath $F.Ctx) | Should -BeFalse
        $s = Get-CdState $F.Ctx
        $s.pending | Should -BeNullOrEmpty
        $s.last_backup | Should -Be 'D:\b\snapshots\1'
    }

    It 'tự nâng DB khi đã bật, vẫn sao lưu trước' {
        Push-Migration $F | Out-Null
        Save-NieConfig $F.Ctx ([pscustomobject]@{ backup_dir = 'D:\b'; auto_migrate = $true })
        Invoke-NieRound $F.Ctx | Should -Be 'da_cap_nhat'
        $Calls[0] | Should -Be 'backup'
    }

    It 'sao lưu lỗi thì không nâng DB và quay code về' {
        $old = Head $F
        Push-Migration $F | Out-Null
        Save-NieConfig $F.Ctx ([pscustomobject]@{ backup_dir = 'D:\b'; auto_migrate = $false })
        Set-NieApproval $F.Ctx '0003'
        Mock Invoke-NieBackup { throw 'đĩa đầy' }
        Invoke-NieRound $F.Ctx | Should -Be 'loi_sao_luu'
        Head $F | Should -Be $old
        Should -Invoke Build-NieImage -Exactly -Times 0
        (Get-CdState $F.Ctx).bad_shas | Should -BeNullOrEmpty
    }

    It 'build lỗi: quay về code và ảnh cũ, đánh dấu bản hỏng' {
        $old = Head $F
        Mock Build-NieImage { throw 'build lỗi' }
        $bad = Push-Dev $F
        Invoke-NieRound $F.Ctx | Should -Be 'loi_da_quay_ve'
        Head $F | Should -Be $old
        $Calls | Should -Contain 'restore'
        (Get-CdState $F.Ctx).bad_shas | Should -Contain $bad
        Invoke-NieRound $F.Ctx | Should -Be 'cho_ban_sua'
    }

    It 'không lên sau khi cập nhật (DB không đổi): quay về' {
        $old = Head $F
        Mock Test-NieHealthy { $false }
        Push-Dev $F | Out-Null
        Invoke-NieRound $F.Ctx | Should -Be 'loi_da_quay_ve'
        Head $F | Should -Be $old
        ($Calls -join ',') | Should -Be 'save,build,up,restore,up'
    }

    It 'không lên sau khi đã nâng DB: KHÔNG lùi code, dừng worker, tạm dừng CD' {
        $new = Push-Migration $F
        Save-NieConfig $F.Ctx ([pscustomobject]@{ backup_dir = 'D:\b'; auto_migrate = $false })
        Set-NieApproval $F.Ctx '0003'
        Mock Test-NieHealthy { $false }
        Invoke-NieRound $F.Ctx | Should -Be 'can_xem_tay'
        Head $F | Should -Be $new
        $Calls | Should -Contain 'stopworker'
        $Calls | Should -Not -Contain 'restore'
        Test-Path $F.Ctx.PausePath | Should -BeTrue
        Invoke-NieRound $F.Ctx | Should -Be 'tam_dung'
    }

    It 'bỏ qua khi thư mục đang ở nhánh khác (phiên sửa code)' {
        Push-Dev $F | Out-Null
        git -C $F.Work checkout -q -b fix/x
        Invoke-NieRound $F.Ctx | Should -Be 'bo_qua'
        $Calls.Count | Should -Be 0
    }
}
