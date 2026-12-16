<#
.SYNOPSIS
  Bring this AIKENSA install up to date from its git remote (runs at every start).

.DESCRIPTION
  Called by run.ps1 (prod mode) and by the autostart task before the server starts. It never blocks the
  start and never touches local work:
    - not a git clone / git not installed / no upstream branch  -> one log line, nothing else
    - the remote does not answer within -ConnectSec (default 60 s; AIKENSA_UPDATE_WAIT_S; 0 = one try)
      -> offline: warning, start the current version. Tried again until then (at logon the network is often late)
    - it answers, but the download takes longer than -TimeoutSec or stalls -> the same
    - local changes to tracked files, local commits, diverged     -> warning, no update (nothing discarded)
    - otherwise: fast-forward only (git merge --ff-only); never force, reset, stash or rebase
  After an update it re-syncs the backend environment when backend\pyproject.toml / uv.lock changed (same
  extras + PyTorch build as installed, `uv sync --frozen`) and rebuilds the web UI when frontend\ changed.
  If that fails, the previous UI build is restored and a warning says to run scripts\setup.ps1.
  Always exits 0. Log: <data dir>\logs\update.log (AIKENSA_DATA_DIR is honoured).
  Progress: <data dir>\logs\startup.json (steps update / install), shown by the station window's loading page.

  Disable with AIKENSA_AUTO_UPDATE=0 in .env (or as an environment variable), or run.ps1 -NoUpdate.

.EXAMPLE
  .\scripts\update.ps1            # update now
  .\scripts\update.ps1 -DryRun    # fetch and show what would change; no merge, no rebuild (same as -WhatIf)
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$DryRun,
    [int]$TimeoutSec = 600,
    [int]$ConnectSec = -1
)
. "$PSScriptRoot\_common.ps1"
if ($WhatIfPreference) { $DryRun = $true }
$WhatIfPreference = $false   # -WhatIf = -DryRun; the log file is still written

$script:LogFile = $null
$script:InstallWarn = $null   # set when the backend / UI update fails: the loading page shows a warning

function Set-UpdateStatus([string]$Step, [string]$State, [string]$Code, [hashtable]$Values = @{}) {
    if (-not $DryRun) { Set-StartupStatus -Step $Step -State $State -Code $Code -Values $Values }
}

function Skip-Update([string]$State, [string]$Code) {
    # no update this time: the loading page shows why, and that nothing is installed
    Set-UpdateStatus 'update' $State $Code
    Set-UpdateStatus 'install' 'skipped' 'none'
}
function Write-UpdateLog([string]$Level, [string]$Message) {
    $line = '{0} {1,-5} {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Level, $Message
    $color = 'Gray'
    if ($Level -eq 'WARN') { $color = 'Yellow' } elseif ($Level -eq 'OK') { $color = 'Green' }
    Write-Host "[update] $Message" -ForegroundColor $color
    if ($script:LogFile) {
        try { Add-Content -LiteralPath $script:LogFile -Value $line -Encoding UTF8 } catch { }
    }
}

function Initialize-UpdateLog {
    try {
        $logs = Join-Path (Get-AikensaDataDir) 'logs'
        New-Item -ItemType Directory -Force $logs | Out-Null
        $script:LogFile = Join-Path $logs 'update.log'
        $item = Get-Item -LiteralPath $script:LogFile -ErrorAction SilentlyContinue
        if ($item -and $item.Length -gt 1MB) { Move-Item -LiteralPath $script:LogFile "$($script:LogFile).1" -Force }
    } catch { $script:LogFile = $null }
}

# --- git ----------------------------------------------------------------------------------------------
function Invoke-Git {
    # Runs git in the install root. Returns @{ Code; Out (string[]) }. TimeoutSec > 0 kills git when it
    # takes longer (network). Never throws.
    param([string[]]$GitArgs, [int]$Timeout = 0)
    $base = @('-c', 'credential.interactive=false', '-c', 'core.quotepath=true')
    if ($Timeout -le 0) {
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try {
            Push-Location -LiteralPath $Root
            $out = @(& git @base @GitArgs 2>&1 | ForEach-Object { "$_" })
            $code = $LASTEXITCODE
        } catch { $out = @("$_"); $code = -1 }
        finally { Pop-Location; $ErrorActionPreference = $eap }
        return @{ Code = $code; Out = $out }
    }
    $quoted = foreach ($a in (@($base) + @($GitArgs))) { if ($a -match '[\s"]') { '"' + ($a -replace '"', '\"') + '"' } else { $a } }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:GitExe
    $psi.Arguments = ($quoted -join ' ')
    $psi.WorkingDirectory = $Root
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    try {
        $p = [System.Diagnostics.Process]::Start($psi)
        $so = $p.StandardOutput.ReadToEndAsync()
        $se = $p.StandardError.ReadToEndAsync()
        if (-not $p.WaitForExit($Timeout * 1000)) {
            try { & taskkill.exe /T /F /PID $p.Id 2>&1 | Out-Null } catch { }
            return @{ Code = -2; Out = @("timed out after $Timeout s") }
        }
        $p.WaitForExit()
        $text = ($so.Result + "`n" + $se.Result).Trim()
        return @{ Code = $p.ExitCode; Out = @($text -split "`r?`n" | Where-Object { $_ }) }
    } catch { return @{ Code = -1; Out = @("$_") } }
}

function Get-ConnectSeconds {
    if ($ConnectSec -ge 0) { return $ConnectSec }
    $v = 0
    if ([int]::TryParse("$(Get-AikensaSetting 'AIKENSA_UPDATE_WAIT_S')".Trim(), [ref]$v) -and $v -ge 0) { return [Math]::Min($v, 600) }
    return 60
}

function Test-Remote([string]$Remote) {
    # Does the remote answer? Tried again until the connect time is over, then this start goes on offline.
    # A refusal (no access, no such repository) does not get better by waiting: one try.
    $limit = Get-ConnectSeconds
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        $left = [int]($limit - $clock.Elapsed.TotalSeconds)
        $r = Invoke-Git @('ls-remote', '--quiet', '--heads', $Remote) ([Math]::Max(5, [Math]::Min(20, $left)))
        if ($r.Code -eq 0) { return $r }
        if ((Format-GitOut $r) -match 'Authentication failed|Permission denied|not found|could not read Username|does not appear to be a git') { return $r }
        if ($clock.Elapsed.TotalSeconds + 5 -ge $limit) { return $r }
        Start-Sleep -Seconds 5
    }
}

function Format-GitOut($r, [int]$Max = 5) { return (@($r.Out) | Select-Object -First $Max) -join ' | ' }

# --- after an update ----------------------------------------------------------------------------------
function Update-BackendEnvironment {
    $script:InstallWarn = 'backend_failed'   # until it succeeds
    if (-not (Test-Path $VenvPy)) { Write-UpdateLog 'WARN' 'backend\.venv missing: run scripts\setup.ps1'; return }
    # Same extras + PyTorch build as installed now (setup.ps1 chose them); a bare `uv sync` would remove torch.
    $probe = "import importlib.metadata as m;d={(x.metadata['Name'] or '').lower().replace('_','-'):x.version for x in m.distributions()};" +
             "print(';'.join(k+'='+d.get(k,'') for k in ['imagingcontrol4','pywebview','ultralytics','mysql-connector-python','torch']))"
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $line = & $VenvPy -c $probe 2>$null | Select-Object -Last 1; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $eap }
    if ($code -ne 0 -or -not $line) { Write-UpdateLog 'WARN' 'could not inspect the backend environment: run scripts\setup.ps1'; return }
    $have = @{}
    foreach ($kv in "$line".Split(';')) { $p = $kv.Split('=', 2); if ($p.Count -eq 2) { $have[$p[0]] = $p[1] } }
    $extras = @()
    foreach ($pair in @(@('ic4', 'imagingcontrol4'), @('desktop', 'pywebview'), @('ml', 'ultralytics'), @('mysql', 'mysql-connector-python'))) {
        if ($have[$pair[1]]) { $extras += $pair[0] }
    }
    $syncArgs = @('sync', '--frozen')
    foreach ($e in $extras) { $syncArgs += @('--extra', $e) }
    if ($extras -contains 'ml') {
        if ("$($have['torch'])" -match '\+(cu128|cu126|cu118|cpu)$') { $syncArgs += @('--extra', "torch-$($Matches[1])") }
        else {
            Write-UpdateLog 'WARN' "PyTorch build not recognised (torch '$($have['torch'])'): run scripts\setup.ps1 to update the backend"
            return
        }
    }
    Write-UpdateLog 'INFO' "backend dependencies changed: uv $($syncArgs -join ' ')"
    Set-UpdateStatus 'install' 'running' 'backend'
    try {
        Invoke-Uv @syncArgs | ForEach-Object { Write-UpdateLog 'INFO' "  $_" }
        Write-UpdateLog 'OK' 'backend environment updated'
        $script:InstallWarn = $null
    } catch {
        Write-UpdateLog 'WARN' "backend dependency update failed ($_): run scripts\setup.ps1"
    }
}

function Update-WebUi([bool]$NpmDeps) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
        Write-UpdateLog 'WARN' 'web UI changed but npm is not installed: run scripts\setup.ps1'
        $script:InstallWarn = 'ui_failed'
        return
    }
    Set-UpdateStatus 'install' 'running' 'ui'
    $dist = Join-Path $Frontend 'dist'
    $backup = Join-Path $Frontend 'dist.previous'
    try {
        if (Test-Path $backup) { Remove-Item -Recurse -Force $backup }
        if (Test-Path $dist) { Copy-Item -Recurse $dist $backup }
        if ($NpmDeps) {
            Write-UpdateLog 'INFO' 'frontend packages changed: npm ci'
            Invoke-Npm ci --no-fund --no-audit | ForEach-Object { Write-UpdateLog 'INFO' "  $_" }
        }
        Write-UpdateLog 'INFO' 'web UI changed: npm run build'
        Invoke-Npm run build | ForEach-Object { Write-UpdateLog 'INFO' "  $_" }
        if (Test-Path $backup) { Remove-Item -Recurse -Force $backup }
        Write-UpdateLog 'OK' 'web UI rebuilt'
    } catch {
        Write-UpdateLog 'WARN' "web UI build failed ($_): keeping the previous build; run scripts\setup.ps1"
        $script:InstallWarn = 'ui_failed'
        try {
            if (Test-Path $backup) {
                if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
                Move-Item $backup $dist
            }
        } catch { Write-UpdateLog 'WARN' "could not restore the previous UI build: $_" }
    }
}

# --- main ---------------------------------------------------------------------------------------------
function Invoke-Update {
    Initialize-UpdateLog
    $flag = Get-AikensaSetting 'AIKENSA_AUTO_UPDATE'
    if ($flag -and $flag.Trim() -match '^(0|false|no|off)$') {
        Write-UpdateLog 'INFO' "skipped: automatic update disabled (AIKENSA_AUTO_UPDATE=$flag)"
        Skip-Update 'skipped' 'disabled'
        return
    }

    $git = Get-Command git.exe -ErrorAction SilentlyContinue
    if (-not $git) { Write-UpdateLog 'INFO' 'skipped: git is not installed'; Skip-Update 'skipped' 'not_git'; return }
    $script:GitExe = $git.Source

    $top = Invoke-Git @('rev-parse', '--show-toplevel')
    if ($top.Code -ne 0) { Write-UpdateLog 'INFO' "skipped: $Root is not a git clone"; Skip-Update 'skipped' 'not_git'; return }
    $topPath = [IO.Path]::GetFullPath(("$($top.Out[0])" -replace '/', '\')).TrimEnd('\')
    if ($topPath -ne [IO.Path]::GetFullPath($Root).TrimEnd('\')) {
        Write-UpdateLog 'INFO' "skipped: $Root is not the top of a git clone ($topPath is)"; Skip-Update 'skipped' 'not_git'; return
    }
    if ((Invoke-Git @('rev-parse', '--verify', '-q', 'HEAD')).Code -ne 0) {
        Write-UpdateLog 'INFO' 'skipped: the repository has no commits yet'; Skip-Update 'skipped' 'not_git'; return
    }
    $br = Invoke-Git @('symbolic-ref', '-q', '--short', 'HEAD')
    if ($br.Code -ne 0) { Write-UpdateLog 'WARN' 'skipped: detached HEAD (not on a branch)'; Skip-Update 'warn' 'diverged'; return }
    $branch = "$($br.Out[0])".Trim()
    $up = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}')
    if ($up.Code -ne 0) {
        Write-UpdateLog 'INFO' "skipped: branch '$branch' has no upstream (git branch -u origin/$branch)"
        Skip-Update 'skipped' 'not_git'
        return
    }
    $upstream = "$($up.Out[0])".Trim()
    $remote = "$((Invoke-Git @('config', '--get', "branch.$branch.remote")).Out | Select-Object -First 1)".Trim()
    if (-not $remote) { $remote = 'origin' }

    # never wait for a password / host-key prompt: fail fast instead
    $saved = @{}
    foreach ($k in 'GIT_TERMINAL_PROMPT', 'GCM_INTERACTIVE', 'GIT_SSH_COMMAND') { $saved[$k] = [Environment]::GetEnvironmentVariable($k) }
    $env:GIT_TERMINAL_PROMPT = '0'
    $env:GCM_INTERACTIVE = 'never'
    $sshCfg = Invoke-Git @('config', '--get', 'core.sshCommand')
    if (-not $saved['GIT_SSH_COMMAND'] -and -not $env:GIT_SSH -and $sshCfg.Code -ne 0) {
        $env:GIT_SSH_COMMAND = 'ssh -o BatchMode=yes -o ConnectTimeout=10'
    }
    try {
        Write-UpdateLog 'INFO' "fetching $remote ($upstream)"
        Set-UpdateStatus 'update' 'running' 'fetch'
        $fetch = Test-Remote $remote
        if ($fetch.Code -eq 0) { $fetch = Invoke-Git @('-c', 'http.lowSpeedLimit=1000', '-c', 'http.lowSpeedTime=30', 'fetch', '--quiet', $remote) $TimeoutSec }
    } finally {
        foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) }
    }
    if ($fetch.Code -ne 0) {
        Write-UpdateLog 'WARN' "could not reach the update server (offline?): $(Format-GitOut $fetch 3). Starting the current version."
        Skip-Update 'warn' 'offline'
        return
    }

    $counts = Invoke-Git @('rev-list', '--left-right', '--count', 'HEAD...@{u}')
    if ($counts.Code -ne 0) { Write-UpdateLog 'WARN' "cannot compare with ${upstream}: $(Format-GitOut $counts)"; Skip-Update 'warn' 'failed'; return }
    $n = "$($counts.Out[0])".Trim() -split '\s+'
    $ahead = [int]$n[0]; $behind = [int]$n[1]
    $head = "$((Invoke-Git @('rev-parse', '--short', 'HEAD')).Out[0])".Trim()
    if ($behind -eq 0) {
        if ($ahead -gt 0) { Write-UpdateLog 'INFO' "up to date ($head; $ahead local commit(s) not pushed)" }
        else { Write-UpdateLog 'OK' "up to date ($head)" }
        Set-UpdateStatus 'update' 'done' 'up_to_date' @{ head = $head }
        Set-UpdateStatus 'install' 'skipped' 'none'
        return
    }
    if ($ahead -gt 0) {
        Write-UpdateLog 'WARN' "NOT updated: branch '$branch' and $upstream have diverged ($ahead local / $behind remote commit(s)). Nothing was changed; an engineer must merge by hand."
        Skip-Update 'warn' 'diverged'
        return
    }
    $dirty = Invoke-Git @('status', '--porcelain', '--untracked-files=no')
    if ($dirty.Code -ne 0) { Write-UpdateLog 'WARN' "NOT updated: git status failed: $(Format-GitOut $dirty)"; Skip-Update 'warn' 'failed'; return }
    if (@($dirty.Out).Count -gt 0) {
        Write-UpdateLog 'WARN' "NOT updated: $behind new commit(s) on $upstream, but files were changed locally. Nothing was discarded; commit or revert them, then restart. Changed: $(Format-GitOut $dirty 10)"
        Skip-Update 'warn' 'local_changes'
        return
    }

    $incoming = Invoke-Git @('log', '--oneline', '--no-decorate', 'HEAD..@{u}')
    $files = @((Invoke-Git @('diff', '--name-only', 'HEAD', '@{u}')).Out)
    if ($DryRun) {
        Write-UpdateLog 'INFO' "DRY RUN: would fast-forward $head by $behind commit(s): $(Format-GitOut $incoming 10)"
        Write-UpdateLog 'INFO' "DRY RUN: $($files.Count) file(s) would change: $(($files | Select-Object -First 20) -join ', ')"
    } else {
        Set-UpdateStatus 'update' 'done' 'behind' @{ n = $behind }
        Set-UpdateStatus 'install' 'running' 'merge'
        $merge = Invoke-Git @('merge', '--ff-only', '--quiet', '@{u}')
        if ($merge.Code -ne 0) {
            Write-UpdateLog 'WARN' "NOT updated: fast-forward failed, working folder unchanged: $(Format-GitOut $merge 5)"
            Set-UpdateStatus 'install' 'warn' 'merge_failed'
            return
        }
        $new = "$((Invoke-Git @('rev-parse', '--short', 'HEAD')).Out[0])".Trim()
        Write-UpdateLog 'OK' "updated $head -> $new ($behind commit(s), $($files.Count) file(s)): $(Format-GitOut $incoming 10)"
    }

    $backendDeps = [bool]($files | Where-Object { $_ -eq 'backend/pyproject.toml' -or $_ -eq 'backend/uv.lock' })
    $uiChanged = [bool]($files | Where-Object { $_ -like 'frontend/*' })
    $npmDeps = [bool]($files | Where-Object { $_ -eq 'frontend/package.json' -or $_ -eq 'frontend/package-lock.json' })
    if ($DryRun) {
        if ($backendDeps) { Write-UpdateLog 'INFO' 'DRY RUN: would re-sync the backend environment (uv sync --frozen, installed extras)' }
        if ($uiChanged) { Write-UpdateLog 'INFO' "DRY RUN: would rebuild the web UI$(if ($npmDeps) { ' (npm ci first)' })" }
        return
    }
    if ($backendDeps) { Update-BackendEnvironment }
    if ($uiChanged) { Update-WebUi $npmDeps }
    if ($files | Where-Object { $_ -like 'scripts/*' -or $_ -like '*.bat' }) {
        Write-UpdateLog 'INFO' 'start scripts changed: the new versions are used from the next start'
    }
    if ($script:InstallWarn) { Set-UpdateStatus 'install' 'warn' $script:InstallWarn }
    else { Set-UpdateStatus 'install' 'done' 'done' @{ from = $head; to = $new } }
}

# run.ps1 starts the loading page's steps itself; started alone (the autostart task) this is a new start
if (-not $DryRun -and -not $env:AIKENSA_STARTUP_SESSION) { Reset-StartupStatus }
try { Invoke-Update }
catch {
    Write-UpdateLog 'WARN' "update check failed, starting the current version: $_"
    Set-UpdateStatus 'update' 'warn' 'failed'
}
exit 0
