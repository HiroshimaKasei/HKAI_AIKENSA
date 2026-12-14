<#
.SYNOPSIS
  Start AIKENSA.

.EXAMPLE
  .\scripts\run.ps1                             # this PC's station: backend + built web UI on http://127.0.0.1:8000
  .\scripts\run.ps1 -App                        # ...and open the full-screen station window
  .\scripts\run.ps1 -Browser                    # ...and open the UI in the default web browser
  .\scripts\run.ps1 -Mode dev -Station dev       # hot-reload backend (new window) + Vite dev server :5173

  Double-click launchers in bat\ call this script: bat\AIKENSA.bat (-App), bat\AIKENSA-browser.bat (-Browser).
  If AIKENSA is already running on the port (e.g. started at logon), -App / -Browser only open the window.
  -App opens the station window first: it shows a loading page at once and follows the start-up steps
  (update check, update, server; data\logs\startup.json). A second start while one is still starting (a second
  double-click) only brings the window to the front: one update and one server at a time.

.PARAMETER Mode
  prod: one process serves API + built UI (what the station runs).
  dev:  backend with --reload in a second window, UI from the Vite dev server with hot reload.
.PARAMETER Station
  Leave out on a line PC: it runs its own station (data\station\station.yaml, made on the first start, named on
  セットアップ). Development: a simulated station of config\stations (dev, devcalib). An old id (7go, 23go, lab) is
  taken over once as this PC's station; any other id is ignored with a warning. Default: AIKENSA_STATION in .env.
.PARAMETER BindHost
  127.0.0.1 = this PC only; 0.0.0.0 = also reachable from office PCs on the LAN.
.PARAMETER NoUpdate
  prod mode runs scripts\update.ps1 first (git fast-forward from the remote, if this folder is a clone).
  -NoUpdate skips it; AIKENSA_AUTO_UPDATE=0 in .env turns it off for good. Never runs in -Mode dev.
#>
param(
    [ValidateSet('prod', 'dev')][string]$Mode = 'prod',
    [string]$Station,
    [int]$Port = 8000,
    [string]$BindHost = '127.0.0.1',
    [switch]$App,
    [switch]$Browser,
    [switch]$Build,
    [switch]$NoUpdate
)
. "$PSScriptRoot\_common.ps1"
Assert-Venv

$url = "http://127.0.0.1:$Port"
function Test-Running {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$url/api/health" | Out-Null; return $true } catch { return $false }
}
function Open-Window {
    if ($App) {
        Write-Step 'Opening station window (loading page until the server answers)'
        Start-Process -FilePath $VenvPyW -ArgumentList @('-m', 'aikensa', 'app', '--port', $Port) -WorkingDirectory $Root | Out-Null
    }
}
function Open-Browser {
    if ($Browser) {
        Write-Step "Opening $url in the web browser once the server answers"
        # a background job: polls the health endpoint, then opens the default browser
        Start-Job -ArgumentList $url -ScriptBlock {
            param($u)
            for ($i = 0; $i -lt 240; $i++) {
                try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$u/api/health" | Out-Null; Start-Process $u; return } catch { Start-Sleep -Milliseconds 500 }
            }
        } | Out-Null
    }
}

if ($Mode -eq 'prod') {
    # One start at a time (held until this script ends). Someone double-clicks again because nothing seemed to
    # happen: that start only brings the window to the front, never a second update check or server.
    $launcher = New-Object System.Threading.Mutex($false, 'Local\AIKENSA-launcher')
    $owned = $false
    try { $owned = $launcher.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
    $windowOpened = $false
    if (-not $owned) {
        Write-Step 'AIKENSA is already starting or running from another window: opening the window'
        Open-Window
        $windowOpened = $true
        # The other start may also be closing (終了 a moment ago): then this start takes over once it has ended.
        # While a server answers, it is running: nothing more to do.
        for ($i = 0; $i -lt 15 -and -not $owned; $i++) {
            if (Test-Running) { break }
            try { $owned = $launcher.WaitOne(2000) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
        }
        if (-not $owned) {
            if ($Browser -and (Test-Running)) { Start-Process $url }
            return
        }
        Write-Step 'The previous AIKENSA has closed: starting'
    }
    # The window first, so it shows up at once; its loading page follows the steps below.
    Reset-StartupStatus
    $env:AIKENSA_STARTUP_SESSION = '1'   # update.ps1 adds its steps to this start
    if (-not $windowOpened) { Open-Window }
}

if ($Mode -eq 'prod' -and ($App -or $Browser) -and (Test-Running)) {
    Write-Step "AIKENSA is already running on $url"
    if ($Browser) { Start-Process $url }
    return
}

$serveArgs = @('-m', 'aikensa', 'serve', '--port', $Port, '--host', $BindHost)
if ($Station) { $serveArgs += @('--station', $Station) }

if ($Mode -eq 'dev') {
    Write-Step "Backend (auto-reload) in a new window on :$Port"
    $cmd = "Set-Location '$Root'; & '$VenvPy' $($serveArgs -join ' ') --reload"
    Start-Process powershell.exe -ArgumentList @('-NoExit', '-Command', $cmd) | Out-Null
    Write-Step 'Web UI dev server on http://localhost:5173 (Ctrl+C to stop)'
    $env:AIKENSA_BACKEND = "http://127.0.0.1:$Port"
    Invoke-Npm run dev
    return
}

# Automatic update (git fast-forward; never blocks the start). Off: -NoUpdate or AIKENSA_AUTO_UPDATE=0 in .env.
if ($NoUpdate) {
    Write-Step 'Automatic update skipped (-NoUpdate)'
    Set-StartupStatus 'update' 'skipped' 'disabled'
}
elseif (Test-Running) { Write-Step "AIKENSA is already running on $url - not updating" }
else {
    Write-Step 'Checking for updates (scripts\update.ps1)'
    try { & "$PSScriptRoot\update.ps1" }
    catch {
        Write-Host "Update check failed, starting the current version: $_" -ForegroundColor Yellow
        Set-StartupStatus 'update' 'warn' 'failed'
    }
}

if ($Build -or -not (Test-Path (Join-Path $Frontend 'dist\index.html'))) {
    Write-Step 'Building web UI'
    Set-StartupStatus 'install' 'running' 'ui'
    try { Invoke-Npm run build }
    catch { Set-StartupStatus 'install' 'failed' 'build_failed'; throw }
    Set-StartupStatus 'install' 'done' 'built'
}
Open-Browser
Write-Step "AIKENSA on http://${BindHost}:$Port  (Ctrl+C to stop)"
Set-Location $Root
# 77 = restart asked from the UI (e.g. another kind of machine on この PC): start again at once
# 75 = another server holds the lock: usually the previous one still closing (終了 a moment ago), so wait for it
$waits = 0
do {
    & $VenvPy @serveArgs
    $again = $LASTEXITCODE -eq 77
    if ($again) { Write-Step 'AIKENSA restarts / 再起動します' }
    elseif ($LASTEXITCODE -eq 75 -and $waits -lt 15) {
        if ($waits -eq 0) { Write-Step 'Waiting for the previous AIKENSA server to close' }
        Set-StartupStatus 'server' 'running' 'closing'
        Start-Sleep -Seconds 2
        $waits++
        $again = $true
    }
} while ($again)
# 76 = quit with the 終了 button in the UI (aikensa.core.lifecycle): a wanted stop, close this window
if ($LASTEXITCODE -eq 76) { Write-Step 'AIKENSA was quit from the UI / 終了しました'; exit 0 }
# the loading page says so instead of waiting (75 = another AIKENSA server already runs on this PC)
$code = $LASTEXITCODE
if ($code -eq 75) { Set-StartupStatus 'server' 'failed' 'another' }
elseif ($code -ne 0) { Set-StartupStatus 'server' 'failed' 'failed' @{ code = $code } }
exit $code
