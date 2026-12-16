<#
.SYNOPSIS
  Install / update everything needed to run AIKENSA on this PC.

.EXAMPLE
  .\scripts\setup.ps1
  .\scripts\setup.ps1 -SamplesFrom "C:\Users\me\Documents\HK_AIKENSA\新しいフォルダー (2)\OK"
  .\scripts\setup.ps1 -Extras ic4,desktop,ml,mysql
  .\scripts\setup.ps1 -Torch cpu        # PC without a supported NVIDIA GPU
  .\scripts\setup.ps1 -Python system   # use an installed Python 3.11 instead of uv's own (see -Python)

.PARAMETER Extras
  Optional backend feature sets: ic4 (camera SDK), desktop (full-screen window), ml (YOLO/SAHI + PyTorch),
  mysql (central MySQL results DB). Default: ic4, desktop, ml, mysql.
.PARAMETER Torch
  PyTorch build for the ml extra. auto (default): detect the NVIDIA GPU + driver and install the matching CUDA
  build (cu128 for driver >= 570.65 - needed by RTX 50xx -, cu126 for >= 560.76, cu118 for >= 452.39); if no
  supported GPU is found, ask before installing the CPU build. cu128 / cu126 / cu118 / cpu force a build.
.PARAMETER Python
  Interpreter for backend\.venv. managed (default): uv's own CPython 3.11, downloaded once into backend\.python
  (gitignored). Every station gets the same interpreter, and the venv is rebuilt on it if it used another one.
  system: an installed Python 3.11. A path: that python.exe. Avoid Anaconda / Miniconda base Pythons: their old
  msvcp140.dll stops torch >= 2.9 from loading (`aikensa ml check` prints a hint).
.PARAMETER SamplesFrom
  Folder of images to copy into data\samples\cam1 for the 'dev' station's replay camera.
.PARAMETER SkipFrontend
  Do not install / build the web UI.
#>
param(
    [string[]]$Extras = @('ic4', 'desktop', 'ml', 'mysql'),
    [ValidateSet('auto', 'cu128', 'cu126', 'cu118', 'cpu')][string]$Torch = 'auto',
    [string]$Python = 'managed',
    [string]$SamplesFrom,
    [int]$SampleCount = 30,
    [switch]$SkipFrontend
)
. "$PSScriptRoot\_common.ps1"

# Prerequisites first: fail in seconds, not after the long backend install
Write-Step 'Prerequisites'
$null = Get-UvCommand   # uv (installed with pip from Python 3.11 when missing)
if (-not $SkipFrontend -and -not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw 'Node.js (npm) not found. Install Node.js LTS from nodejs.org, then run setup again (a new window: PATH changed).'
}
Assert-CanCreateFolders @($Root, $Backend)   # uv, the server and the results need new folders here
Write-Host 'Prerequisites OK.'

$withMl = $Extras -contains 'ml'
$build = $null
if ($withMl) {
    Write-Step 'GPU check (PyTorch build)'
    $gpu = Get-NvidiaGpu
    if ($gpu) { Write-Host ("NVIDIA GPU: {0}, driver {1}, {2} MB" -f $gpu.Name, $gpu.Driver, $gpu.MemoryMB) }
    else { Write-Host 'No NVIDIA GPU / driver found (nvidia-smi).' }
    if ($Torch -eq 'auto') {
        $build = Select-TorchBuild $gpu
        if ($build) { Write-Host "Using the CUDA build: torch-$build" }
        else {
            $why = 'no NVIDIA GPU / driver found'
            if ($gpu) { $why = "driver $($gpu.Driver) is older than $($TorchBuilds['cu118']) (needed by the cu118 build)" }
            if (Confirm-CpuTorch $why) { $build = 'cpu' } else { throw 'Setup stopped: no supported GPU.' }
        }
    } else {
        $build = $Torch
        Write-Host "PyTorch build forced: torch-$build"
    }
}

if ($withMl) {
    # Before the long download: with uv's own Python, torch uses the runtime in System32. Other Pythons may bring their
    # own copy, and the cu118 / cpu builds do not need a new one: there the torch test below decides.
    $runtime = Get-MsvcRuntime
    Write-Host (Format-MsvcRuntime $runtime)
    if ($Python -eq 'managed' -and $build -in 'cu128', 'cu126' -and
        (-not $runtime.File -or $runtime.File -lt $MsvcRuntimeFails)) {
        Write-MsvcRuntimeHelp $runtime
        throw 'Setup stopped: install the Microsoft Visual C++ runtime first (steps above / 上の手順).'
    }
}

if ($Python -eq 'managed') {
    $UvPythonDownloads = 'automatic'
    # inside the install root (gitignored), not %APPDATA%: one self-contained folder per station PC, and no
    # surprises when a packaged (MSIX) app redirects AppData writes
    if (-not $env:UV_PYTHON_INSTALL_DIR) { $env:UV_PYTHON_INSTALL_DIR = Join-Path $Backend '.python' }
}

function Sync-Backend([string]$TorchBuild) {
    $syncArgs = @('sync')
    if ($Python -eq 'managed') { $syncArgs += @('--python', '3.11', '--managed-python') }
    elseif ($Python -and $Python -ne 'system') { $syncArgs += @('--python', $Python) }
    foreach ($e in $Extras) { if ($e) { $syncArgs += @('--extra', $e) } }
    if ($TorchBuild) { $syncArgs += @('--extra', "torch-$TorchBuild") }
    Invoke-Uv @syncArgs
}

Write-Step 'Backend: Python environment (uv sync)'
Sync-Backend $build

if ($withMl) {
    Write-Step 'Checking PyTorch on this PC'
    $requireGpu = @(); if ($build -ne 'cpu') { $requireGpu = @('--require-gpu') }
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $report = & $VenvPy -m aikensa ml check @requireGpu 2>&1 | ForEach-Object { "$_" }; $code = $LASTEXITCODE }
    finally { $ErrorActionPreference = $eap }
    $report | ForEach-Object { Write-Host "  $_" }
    $hint = ($report | Where-Object { $_ -like 'hint*' -and $_ -notmatch '^hint\s+None$' } | Select-Object -First 1)
    $err = ($report | Where-Object { $_ -like 'error*' } | Select-Object -First 1)
    if ("$err" -match 'WinError|c10\.dll') {
        # torch cannot even load its DLLs: not a GPU / driver problem, so no NVIDIA advice and no CPU build
        if ("$hint" -match 'aka\.ms') { Write-MsvcRuntimeHelp (Get-MsvcRuntime) }
        else { Write-Host ''; Write-Host "PyTorch cannot start / PyTorch が起動できません: $($hint -replace '^hint\s+', '')" -ForegroundColor Yellow }
        throw 'Setup stopped: PyTorch cannot load its DLLs (not a GPU problem). See the steps above / 上の手順を見てください。'
    }
    if ($code -eq 2) {
        if (Confirm-CpuTorch "the CUDA build does not run on this GPU ($err)") {
            Write-Step 'Backend: switching to the CPU PyTorch build'
            Sync-Backend 'cpu'
        } else { throw 'Setup stopped: the CUDA build does not run on this GPU.' }
    } elseif ($code -ne 0) { throw "aikensa ml check failed (exit $code)" }
}

if (-not $SkipFrontend) {
    Write-Step 'Frontend: npm install'
    if (Test-Path (Join-Path $Frontend 'package-lock.json')) { Invoke-Npm ci --no-fund --no-audit }
    else { Invoke-Npm install --no-fund --no-audit }
    Write-Step 'Frontend: build (served by the backend)'
    Invoke-Npm run build
}

Write-Step 'Runtime folders'
foreach ($d in 'db', 'images', 'models', 'calibration', 'samples\cam1', 'logs') {
    New-Item -ItemType Directory -Force (Join-Path $Root "data\$d") | Out-Null
}
$envFile = Join-Path $Root '.env'
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $Root '.env.example') $envFile
    Write-Host "Created .env from .env.example. The first start makes this PC's station: name it on セットアップ."
}

if ($SamplesFrom) {
    Write-Step "Copying up to $SampleCount sample images from $SamplesFrom"
    $dest = Join-Path $Root 'data\samples\cam1'
    Get-ChildItem -LiteralPath $SamplesFrom -File -Filter '*.png' |
        Where-Object { $_.Name -notmatch '_katabu' } |
        Sort-Object Name | Select-Object -First $SampleCount |
        Copy-Item -Destination $dest
    Write-Host ("{0} image(s) in {1}" -f (Get-ChildItem $dest -File).Count, $dest)
}

Write-Step 'Validating station configs'
Invoke-VenvPy -m aikensa config check --all
Write-Host ''
Write-Host 'Done. Start with:  .\scripts\run.ps1 -App   (development without hardware: -Station dev)' -ForegroundColor Green
