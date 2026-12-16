# Shared helpers for the AIKENSA PowerShell scripts (Windows PowerShell 5.1 compatible).
$ErrorActionPreference = 'Stop'

$Root     = Split-Path -Parent $PSScriptRoot
$Backend  = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$VenvPy   = Join-Path $Backend '.venv\Scripts\python.exe'
$VenvPyW  = Join-Path $Backend '.venv\Scripts\pythonw.exe'

function Write-Step([string]$Message) {
    Write-Host ''
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Assert-CanCreateFolders([string[]]$Dirs) {
    # Windows Security "Controlled folder access" protects Documents / Desktop / Pictures: an unknown program
    # (uv.exe, python.exe, even powershell.exe) then cannot create folders there, and the error it gets is
    # "file not found" (os error 2), not "access denied". Find out in a second, before the long install.
    foreach ($dir in $Dirs) {
        $probe = Join-Path $dir ('.aikensa-write-test-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
        try {
            New-Item -ItemType Directory -Path $probe -ErrorAction Stop | Out-Null
            Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
        } catch {
            $cfa = $null
            try { $cfa = (Get-MpPreference -ErrorAction Stop).EnableControlledFolderAccess } catch { }
            $why = 'Usually Windows Security "Controlled folder access" (ransomware protection), which protects Documents, Desktop and Pictures.'
            if ($cfa -eq 1) { $why = 'Windows Security "Controlled folder access" (ransomware protection) is ON on this PC and protects this folder.' }
            throw ("Windows does not let programs create folders in $dir ($($_.Exception.Message)).`n" +
                "$why`n" +
                "Fix: install AIKENSA outside Documents, e.g.`n" +
                "    git clone https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA`n" +
                "    C:\AIKENSA\bat\setup.bat`n" +
                "(or let IT allow uv.exe, python.exe and powershell.exe in Controlled folder access).")
        }
    }
}

function Find-BasePython {
    # Note: a bare `python` on PATH may be another program's interpreter (e.g. Inkscape). Prefer py -3.11.
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & py -3.11 -c "import sys" 2>$null | Out-Null; $ok = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = $eap
        if ($ok) { return @('py', '-3.11') }
    }
    foreach ($p in @("$env:ProgramData\miniconda3\python.exe", "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe")) {
        if (Test-Path $p) { return @($p) }
    }
    throw ('Python 3.11 not found (needed once, to install uv). Install Python 3.11 (64-bit) from python.org ' +
        '(installer: tick "Add python.exe to PATH" and keep "py launcher"), then run setup again.')
}

function Get-UvCommand {
    # Returns the command (as an array) that runs uv.
    if (Get-Command uv -ErrorAction SilentlyContinue) { return @('uv') }
    # pip --user install, then the standalone uv installer / winget location
    foreach ($userUv in @((Join-Path $env:APPDATA 'Python\Python311\Scripts\uv.exe'),
                          (Join-Path $env:USERPROFILE '.local\bin\uv.exe'))) {
        if (Test-Path $userUv) { return @($userUv) }
    }
    $py = @(Find-BasePython)
    $exe = $py[0]; $pre = @(); if ($py.Count -gt 1) { $pre = $py[1..($py.Count - 1)] }
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $exe @pre -m uv --version 2>$null | Out-Null; $hasUv = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $eap
    if (-not $hasUv) {
        Write-Step 'Installing uv (Python package manager) for the current user'
        & $exe @pre -m pip install --user --quiet uv
        if ($LASTEXITCODE -ne 0) { throw 'pip install uv failed' }
    }
    return @($py) + @('-m', 'uv')
}

function Invoke-Native {
    # Run an external program; fail on a non-zero exit code. Windows PowerShell 5.1 would otherwise
    # turn any stderr output (progress messages of uv / npm) into a terminating error.
    param([string]$WorkDir, [string]$Exe, [string[]]$Arguments)
    Push-Location $WorkDir
    $eap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $eap
        Pop-Location
    }
    if ($code -ne 0) { throw "$Exe $($Arguments -join ' ') failed (exit $code)" }
}

$UvPythonDownloads = 'never'

function Invoke-Uv {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$UvArgs)
    $uv = @(Get-UvCommand)   # @() - PowerShell unrolls a 1-element array returned from a function
    $pre = @(); if ($uv.Count -gt 1) { $pre = $uv[1..($uv.Count - 1)] }
    # use the installed Python 3.11 and never download one, unless setup.ps1 -Python managed asked for it
    $env:UV_PYTHON_DOWNLOADS = $UvPythonDownloads
    Invoke-Native $Backend $uv[0] (@($pre) + @($UvArgs))
}

function Invoke-Npm {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$NpmArgs)
    Invoke-Native $Frontend 'npm.cmd' $NpmArgs
}

function Invoke-VenvPy {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$PyArgs)
    Invoke-Native $Root $VenvPy $PyArgs
}

function Assert-Venv {
    if (-not (Test-Path $VenvPy)) { throw "Backend environment missing. Install first: double-click bat\setup.bat (or run scripts\setup.ps1)." }
}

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

function Get-AikensaDataDir {
    # data folder: AIKENSA_DATA_DIR (relative = from the install root), default <root>\data
    $d = Get-AikensaSetting 'AIKENSA_DATA_DIR'
    if (-not $d) { return (Join-Path $Root 'data') }
    if (-not [IO.Path]::IsPathRooted($d)) { return (Join-Path $Root $d) }
    return $d
}

# --- start-up progress: data\logs\startup.json, shown by the station window's loading page ------------
# Same format as the backend's aikensa.core.startup_status (read it for the steps, states and codes).
# Never throws: showing the progress must never stop a start.
function Get-StartupStatusFile {
    try { return (Join-Path (Join-Path (Get-AikensaDataDir) 'logs') 'startup.json') } catch { return $null }
}

function Write-StartupStatusFile([string]$File, $Data) {
    $dir = Split-Path -Parent $File
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
    $tmp = "$File.$PID.tmp"
    [IO.File]::WriteAllText($tmp, ($Data | ConvertTo-Json -Depth 6 -Compress), (New-Object System.Text.UTF8Encoding $false))
    for ($i = 0; $i -lt 5; $i++) {   # the window may be reading it this very moment
        try { Move-Item -LiteralPath $tmp -Destination $File -Force -ErrorAction Stop; return } catch { Start-Sleep -Milliseconds 50 }
    }
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
}

function Reset-StartupStatus {
    # a new start: forget the steps of the last one
    try {
        $f = Get-StartupStatusFile
        if (-not $f) { return }
        $now = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
        Write-StartupStatusFile $f @{ session = $now; updated = $now; steps = @{} }
    } catch { }
}

function Set-StartupStatus {
    # one step (update / install / server) -> state (running / done / skipped / warn / failed) + message code
    param([string]$Step, [string]$State, [string]$Code = '', [hashtable]$Values = @{})
    try {
        $f = Get-StartupStatusFile
        if (-not $f) { return }
        $now = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
        $session = $now
        $steps = @{}
        if (Test-Path -LiteralPath $f) {
            try {
                $old = [IO.File]::ReadAllText($f) | ConvertFrom-Json
                if ($old.session) { $session = [double]$old.session }
                if ($old.steps) { foreach ($p in $old.steps.PSObject.Properties) { $steps[$p.Name] = $p.Value } }
            } catch { }
        }
        $a = @{}
        foreach ($k in $Values.Keys) { $a[$k] = "$($Values[$k])" }
        $steps[$Step] = @{ state = $State; code = $Code; args = $a }
        Write-StartupStatusFile $f @{ session = $session; updated = $now; steps = $steps }
    } catch { }
}

# --- GPU / PyTorch build selection (used by setup.ps1) ---------------------------------------------
# Minimum NVIDIA (Windows) driver per PyTorch build. CUDA 11.x runs on >= 452.39 (minor-version
# compatibility); the cu126 build is used only with a driver that natively supports CUDA 12.6.
# Newest first: the first build the driver supports wins. cu128 is the first with RTX 50xx (Blackwell, sm_120).
$TorchBuilds = [ordered]@{ 'cu128' = [version]'570.65'; 'cu126' = [version]'560.76'; 'cu118' = [version]'452.39' }

function Find-NvidiaSmi {
    $cmd = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("$env:ProgramFiles\NVIDIA Corporation\NVSMI\nvidia-smi.exe", "$env:SystemRoot\System32\nvidia-smi.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Get-NvidiaGpu {
    # Returns @{ Name; Driver ([version]); MemoryMB } of the first NVIDIA GPU, or $null.
    $smi = Find-NvidiaSmi
    if (-not $smi) { return $null }
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $line = & $smi --query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1 }
    finally { $ErrorActionPreference = $eap }
    if ($LASTEXITCODE -ne 0 -or -not $line) { return $null }
    $f = $line -split ',\s*'
    if ($f.Count -lt 3) { return $null }
    return @{ Name = $f[0].Trim(); Driver = [version]$f[1].Trim(); MemoryMB = [int]$f[2].Trim() }
}

function Select-TorchBuild($Gpu) {
    # Best PyTorch CUDA build for this GPU's driver, or $null when none is supported.
    if (-not $Gpu) { return $null }
    foreach ($b in $TorchBuilds.Keys) { if ($Gpu.Driver -ge $TorchBuilds[$b]) { return $b } }
    return $null
}

# Microsoft Visual C++ runtime: PyTorch 2.9 - 2.14 (the cu128 and cu126 builds) is made with MSVC 14.42. With an older
# System32\msvcp140.dll its c10.dll fails with WinError 1114, which says nothing about the GPU or the driver.
# Documented minimum: 14.40, the same numbers as backend\src\aikensa\inference\environment.py. Tried with torch 2.11:
# 14.34 and older fail, 14.38 works. So only below 14.38 setup stops before the download; between, the torch test decides.
$MsvcRuntimeMin = [version]'14.40'
$MsvcRuntimeFails = [version]'14.38'
$VcRedistUrl = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'

function Get-MsvcRuntime {
    # @{ File ([version] of System32\msvcp140.dll, $null = missing); Registry ([version] the installer wrote, or $null) }
    $sys = 'System32'
    if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) { $sys = 'Sysnative' }
    $file = $null; $reg = $null
    $dll = Join-Path $env:SystemRoot "$sys\msvcp140.dll"
    if (Test-Path -LiteralPath $dll) {
        $i = (Get-Item -LiteralPath $dll).VersionInfo
        $file = New-Object version $i.FileMajorPart, $i.FileMinorPart, $i.FileBuildPart, $i.FilePrivatePart
    }
    try {
        $r = Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction Stop
        if ($r.Installed -eq 1) { $reg = New-Object version $r.Major, $r.Minor, $r.Bld }
    } catch { }
    return @{ File = $file; Registry = $reg }
}

function Format-MsvcRuntime($Runtime) {
    $f = 'missing'; if ($Runtime.File) { $f = "$($Runtime.File)" }
    $r = 'not installed'; if ($Runtime.Registry) { $r = "$($Runtime.Registry)" }
    return "Microsoft Visual C++ runtime: msvcp140.dll $f (installed package: $r)"
}

function Write-MsvcRuntimeHelp($Runtime) {
    # What to do about a missing / old runtime. No NVIDIA or CPU advice: neither is the cause.
    Write-Host ''
    Write-Host 'PyTorch cannot start: the Microsoft Visual C++ runtime of this PC is missing or too old.' -ForegroundColor Yellow
    Write-Host 'PyTorch が起動できません: この PC の Microsoft Visual C++ ランタイムが無いか、古すぎます。' -ForegroundColor Yellow
    Write-Host "  $(Format-MsvcRuntime $Runtime)"
    Write-Host "  Needed / 必要: $MsvcRuntimeMin or newer / 以上"
    Write-Host '  This is not a GPU or NVIDIA driver problem. / GPU や NVIDIA ドライバーの問題ではありません。'
    if ($Runtime.Registry -and $Runtime.Registry -ge $MsvcRuntimeMin) {
        Write-Host '  The new package is installed, but Windows still has the old file:' -ForegroundColor Yellow
        Write-Host '  1. Restart Windows, then run setup again. / Windows を再起動し、もう一度セットアップを実行してください。'
        Write-Host '  2. If this message comes again: run the file below and choose Repair. / 直らない場合は下のファイルで「修復」を選んでください。'
        Write-Host "     $VcRedistUrl" -ForegroundColor Cyan
        return
    }
    Write-Host '  1. Download this file from Microsoft and run it (administrator) / Microsoft から入手して実行 (管理者):'
    Write-Host "     $VcRedistUrl" -ForegroundColor Cyan
    Write-Host '  2. Restart Windows. / Windows を再起動してください。'
    Write-Host '  3. Run setup again. / もう一度セットアップを実行してください。'
}

function Confirm-CpuTorch([string]$Reason) {
    # Ask before falling back to the slow CPU build; never decide it silently.
    Write-Host ''
    Write-Host "GPU not usable for inference: $Reason" -ForegroundColor Yellow
    Write-Host '  Fix: install / update the NVIDIA driver, then run setup.ps1 again.'
    Write-Host '  Or install the CPU-only PyTorch build (works, but inspection is much slower).'
    if (-not [Environment]::UserInteractive) { throw "No supported GPU ($Reason). Re-run with -Torch cpu to install the CPU build." }
    $answer = Read-Host 'Install the CPU-only build instead? [y/N]'
    return ($answer -match '^(y|yes)$')
}
