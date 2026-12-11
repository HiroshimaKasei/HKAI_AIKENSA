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
function Open-Ui {
    if ($App) {
        Write-Step 'Opening station window (waits for the server)'
        Start-Process -FilePath $VenvPyW -ArgumentList @('-m', 'aikensa', 'app', '--port', $Port) -WorkingDirectory $Root | Out-Null
    }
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

if ($Mode -eq 'prod' -and ($App -or $Browser) -and (Test-Running)) {
    Write-Step "AIKENSA is already running on $url"
    if ($Browser) { Start-Process $url; $Browser = $false }
    Open-Ui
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
if ($NoUpdate) { Write-Step 'Automatic update skipped (-NoUpdate)' }
elseif (Test-Running) { Write-Step "AIKENSA is already running on $url - not updating" }
else {
    Write-Step 'Checking for updates (scripts\update.ps1)'
    try { & "$PSScriptRoot\update.ps1" } catch { Write-Host "Update check failed, starting the current version: $_" -ForegroundColor Yellow }
}

if ($Build -or -not (Test-Path (Join-Path $Frontend 'dist\index.html'))) {
    Write-Step 'Building web UI'
    Invoke-Npm run build
}
Open-Ui
Write-Step "AIKENSA on http://${BindHost}:$Port  (Ctrl+C to stop)"
Set-Location $Root
# 77 = restart asked from the UI (e.g. another kind of machine on この PC): start again at once
do {
    & $VenvPy @serveArgs
    if ($LASTEXITCODE -eq 77) { Write-Step 'AIKENSA restarts / 再起動します' }
} while ($LASTEXITCODE -eq 77)
# 76 = quit with the 終了 button in the UI (aikensa.core.lifecycle): a wanted stop, close this window
if ($LASTEXITCODE -eq 76) { Write-Step 'AIKENSA was quit from the UI / 終了しました'; exit 0 }
exit $LASTEXITCODE
