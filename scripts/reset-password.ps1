<#
.SYNOPSIS
  Forgotten engineering password (設定 → ロック): remove it on this PC, after a question.

.DESCRIPTION
  Deletes data\settings\engineering.yaml (only the password; no other setting). A running AIKENSA notices at
  once, no restart. The old password cannot be shown: the file only holds a hash.
  Double-click launcher: bat\reset-password.bat.

.EXAMPLE
  .\scripts\reset-password.ps1
#>
[CmdletBinding()]
param([switch]$Yes)
. "$PSScriptRoot\_common.ps1"

if (-not (Test-Path $VenvPy)) { Write-Host 'AIKENSA is not installed here: run bat\setup.bat first.'; exit 1 }
$cmd = @('-m', 'aikensa', 'reset-password')
if ($Yes) { $cmd += '--yes' }
Push-Location $Root
try { & $VenvPy @cmd; $code = $LASTEXITCODE } finally { Pop-Location }
exit $code
