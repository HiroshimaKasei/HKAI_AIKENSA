<#
.SYNOPSIS
  Bring this AIKENSA install up to date from its git remote (runs at every start).

.DESCRIPTION
  Called by run.ps1 (prod mode) and by the autostart task before the server starts. It never blocks the
  start and never touches local work:
    - not a git clone / git not installed / no upstream branch  -> one log line, nothing else
    - offline or the remote does not answer within -TimeoutSec   -> warning, start the current version
    - local changes to tracked files, local commits, diverged     -> warning, no update (nothing discarded)
    - otherwise: fast-forward only (git merge --ff-only); never force, reset, stash or rebase
  After an update it re-syncs the backend environment when backend\pyproject.toml / uv.lock changed (same
  extras + PyTorch build as installed, `uv sync --frozen`) and rebuilds the web UI when frontend\ changed.
  If that fails, the previous UI build is restored and a warning says to run scripts\setup.ps1.
  Always exits 0. Log: <data dir>\logs\update.log (AIKENSA_DATA_DIR is honoured).

  Disable with AIKENSA_AUTO_UPDATE=0 in .env (or as an environment variable), or run.ps1 -NoUpdate.

.EXAMPLE
  .\scripts\update.ps1            # update now
  .\scripts\update.ps1 -DryRun    # fetch and show what would change; no merge, no rebuild (same as -WhatIf)
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$DryRun,
    [int]$TimeoutSec = 30
)
. "$PSScriptRoot\_common.ps1"
if ($WhatIfPreference) { $DryRun = $true }
$WhatIfPreference = $false   # -WhatIf = -DryRun; the log file is still written

# --- settings (.env, same precedence as the backend: environment variable first, then .env) ----------
function Get-AikensaSetting([string]$Name) {
    $v = [Environment]::GetEnvironmentVariable($Name)
    if ($v) { return $v }
    $file = Join-Path $Root '.env'
    if (-not (Test-Path -LiteralPath $file)) { return $null }
    $found = $null
    foreach ($line in [IO.File]::ReadAllLines($file)) {
        if ($line -match "^\s*(?:export\s+)?$Name\s*=\s*(.*)$") {
            $val = $Matches[1].Trim()
            if ($val -match '^"(.*)"$' -or $val -match "^'(.*)'$") { $val = $Matches[1] }
            else { $val = ($val -replace '\s+#.*$', '').Trim() }
            $found = $val
        }
    }
    return $found
}

$script:LogFile = $null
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
        $dataDir = Get-AikensaSetting 'AIKENSA_DATA_DIR'
        if (-not $dataDir) { $dataDir = Join-Path $Root 'data' }
        elseif (-not [IO.Path]::IsPathRooted($dataDir)) { $dataDir = Join-Path $Root $dataDir }
        $logs = Join-Path $dataDir 'logs'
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

function Format-GitOut($r, [int]$Max = 5) { return (@($r.Out) | Select-Object -First $Max) -join ' | ' }

# --- after an update ----------------------------------------------------------------------------------
function Update-BackendEnvironment {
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
    try {
        Invoke-Uv @syncArgs | ForEach-Object { Write-UpdateLog 'INFO' "  $_" }
        Write-UpdateLog 'OK' 'backend environment updated'
    } catch {
        Write-UpdateLog 'WARN' "backend dependency update failed ($_): run scripts\setup.ps1"
    }
}

function Update-WebUi([bool]$NpmDeps) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { Write-UpdateLog 'WARN' 'web UI changed but npm is not installed: run scripts\setup.ps1'; return }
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
        return
    }

    $git = Get-Command git.exe -ErrorAction SilentlyContinue
    if (-not $git) { Write-UpdateLog 'INFO' 'skipped: git is not installed'; return }
    $script:GitExe = $git.Source

    $top = Invoke-Git @('rev-parse', '--show-toplevel')
    if ($top.Code -ne 0) { Write-UpdateLog 'INFO' "skipped: $Root is not a git clone"; return }
    $topPath = [IO.Path]::GetFullPath(("$($top.Out[0])" -replace '/', '\')).TrimEnd('\')
    if ($topPath -ne [IO.Path]::GetFullPath($Root).TrimEnd('\')) {
        Write-UpdateLog 'INFO' "skipped: $Root is not the top of a git clone ($topPath is)"; return
    }
    if ((Invoke-Git @('rev-parse', '--verify', '-q', 'HEAD')).Code -ne 0) { Write-UpdateLog 'INFO' 'skipped: the repository has no commits yet'; return }
    $br = Invoke-Git @('symbolic-ref', '-q', '--short', 'HEAD')
    if ($br.Code -ne 0) { Write-UpdateLog 'WARN' 'skipped: detached HEAD (not on a branch)'; return }
    $branch = "$($br.Out[0])".Trim()
    $up = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}')
    if ($up.Code -ne 0) { Write-UpdateLog 'INFO' "skipped: branch '$branch' has no upstream (git branch -u origin/$branch)"; return }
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
        $fetch = Invoke-Git @('-c', 'http.lowSpeedLimit=1000', '-c', 'http.lowSpeedTime=15', 'fetch', '--quiet', $remote) $TimeoutSec
    } finally {
        foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) }
    }
    if ($fetch.Code -ne 0) {
        Write-UpdateLog 'WARN' "could not reach the update server (offline?): $(Format-GitOut $fetch 3). Starting the current version."
        return
    }

    $counts = Invoke-Git @('rev-list', '--left-right', '--count', 'HEAD...@{u}')
    if ($counts.Code -ne 0) { Write-UpdateLog 'WARN' "cannot compare with ${upstream}: $(Format-GitOut $counts)"; return }
    $n = "$($counts.Out[0])".Trim() -split '\s+'
    $ahead = [int]$n[0]; $behind = [int]$n[1]
    $head = "$((Invoke-Git @('rev-parse', '--short', 'HEAD')).Out[0])".Trim()
    if ($behind -eq 0) {
        if ($ahead -gt 0) { Write-UpdateLog 'INFO' "up to date ($head; $ahead local commit(s) not pushed)" }
        else { Write-UpdateLog 'OK' "up to date ($head)" }
        return
    }
    if ($ahead -gt 0) {
        Write-UpdateLog 'WARN' "NOT updated: branch '$branch' and $upstream have diverged ($ahead local / $behind remote commit(s)). Nothing was changed; an engineer must merge by hand."
        return
    }
    $dirty = Invoke-Git @('status', '--porcelain', '--untracked-files=no')
    if ($dirty.Code -ne 0) { Write-UpdateLog 'WARN' "NOT updated: git status failed: $(Format-GitOut $dirty)"; return }
    if (@($dirty.Out).Count -gt 0) {
        Write-UpdateLog 'WARN' "NOT updated: $behind new commit(s) on $upstream, but files were changed locally. Nothing was discarded; commit or revert them, then restart. Changed: $(Format-GitOut $dirty 10)"
        return
    }

    $incoming = Invoke-Git @('log', '--oneline', '--no-decorate', 'HEAD..@{u}')
    $files = @((Invoke-Git @('diff', '--name-only', 'HEAD', '@{u}')).Out)
    if ($DryRun) {
        Write-UpdateLog 'INFO' "DRY RUN: would fast-forward $head by $behind commit(s): $(Format-GitOut $incoming 10)"
        Write-UpdateLog 'INFO' "DRY RUN: $($files.Count) file(s) would change: $(($files | Select-Object -First 20) -join ', ')"
    } else {
        $merge = Invoke-Git @('merge', '--ff-only', '--quiet', '@{u}')
        if ($merge.Code -ne 0) {
            Write-UpdateLog 'WARN' "NOT updated: fast-forward failed, working folder unchanged: $(Format-GitOut $merge 5)"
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
}

try { Invoke-Update }
catch { Write-UpdateLog 'WARN' "update check failed, starting the current version: $_" }
exit 0
