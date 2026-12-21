<#
.SYNOPSIS
  AGC 検査機 (branch agc): Windows ファイアウォールで PLC の Modbus TCP 接続 (受信) を許可します。

.DESCRIPTION
  AIKENSA is the Modbus TCP server on the AGC machine (設定 → AGC: address / port, default 502); the PLC connects
  to it. Windows Firewall blocks inbound connections by default, so without this rule the PLC never reaches
  AIKENSA. Run once per PC as administrator. -Remove takes the rule away; -WhatIf only shows what would happen.

.EXAMPLE
  .\scripts\agc-firewall.ps1
  .\scripts\agc-firewall.ps1 -RemoteAddress 192.168.3.20     # only the PLC's address
  .\scripts\agc-firewall.ps1 -Remove
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [int]$Port = 502,
    [string]$RemoteAddress = "Any",
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$name = "AIKENSA AGC Modbus TCP $Port"

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin -and -not $WhatIfPreference) {
    Write-Host "管理者として実行してください (PowerShell を右クリック → 管理者として実行)。" -ForegroundColor Red
    Write-Host "Run this script as administrator." -ForegroundColor Red
    exit 1
}

$existing = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
if ($Remove) {
    if ($null -eq $existing) {
        Write-Host "ルールはありません: $name"
        exit 0
    }
    if ($PSCmdlet.ShouldProcess($name, "Remove firewall rule")) {
        Remove-NetFirewallRule -DisplayName $name
        Write-Host "削除しました: $name" -ForegroundColor Green
    }
    exit 0
}

if ($null -ne $existing) {
    if ($PSCmdlet.ShouldProcess($name, "Replace firewall rule")) {
        Remove-NetFirewallRule -DisplayName $name
    }
}
if ($PSCmdlet.ShouldProcess($name, "Allow inbound TCP $Port from $RemoteAddress")) {
    New-NetFirewallRule -DisplayName $name -Description "PLC -> AIKENSA (AGC, Modbus TCP server)" `
        -Direction Inbound -Protocol TCP -LocalPort $Port -RemoteAddress $RemoteAddress `
        -Action Allow -Profile Any | Out-Null
    Write-Host "許可しました: TCP $Port (受信, 相手: $RemoteAddress)" -ForegroundColor Green
}
