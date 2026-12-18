<#
.SYNOPSIS
  Everything CI would run: lint, format check, tests, config validation, API types, UI typecheck + build.
  Run before every commit. Exit code 0 = all good.
#>
param([switch]$Fix)
. "$PSScriptRoot\_common.ps1"
Assert-Venv
$failed = @()

function Invoke-Check([string]$Name, [scriptblock]$Block) {
    Write-Step $Name
    try {
        & $Block
} catch {
        Write-Host "FAILED: $Name ($_)" -ForegroundColor Red
        $script:failed += $Name
}
}

if ($Fix) {
    Invoke-Native $Backend $VenvPy @('-m', 'ruff', 'check', 'src', 'tests', '--fix')
    Invoke-Native $Backend $VenvPy @('-m', 'ruff', 'format', 'src', 'tests')
}
Invoke-Check 'ruff lint'         { Invoke-Native $Backend $VenvPy @('-m', 'ruff', 'check', 'src', 'tests') }
Invoke-Check 'ruff format'       { Invoke-Native $Backend $VenvPy @('-m', 'ruff', 'format', '--check', 'src', 'tests') }
Invoke-Check 'pytest'            { Invoke-Native $Backend $VenvPy @('-m', 'pytest') }
Invoke-Check 'station configs'   { Invoke-Native $Backend $VenvPy @('-m', 'aikensa', 'config', 'check', '--all') }
Invoke-Check 'OpenAPI export'    { Invoke-Native $Backend $VenvPy @('-m', 'aikensa', 'openapi', '--out', 'openapi.json') }

Invoke-Check 'API types (gen:api)'  { Invoke-Npm run gen:api }
Invoke-Check 'UI tests'           { Invoke-Npm run test }
Invoke-Check 'UI typecheck + build' { Invoke-Npm run build }

Write-Host ''
if ($failed.Count) {
    Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host 'All checks passed.' -ForegroundColor Green
