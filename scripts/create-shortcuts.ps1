<#
.SYNOPSIS
  Create Windows shortcuts that start AIKENSA with a double-click.

.DESCRIPTION
  Creates, for the CURRENT user (no admin rights needed):
    Desktop\AIKENSA.lnk                    -> AIKENSA.bat          (server + full-screen station window)
    Start menu\AIKENSA\AIKENSA.lnk         -> AIKENSA.bat
    Start menu\AIKENSA\AIKENSA (browser)   -> AIKENSA-browser.bat  (server + UI in the web browser)
  The server console starts minimised; closing it stops AIKENSA.
  For start at Windows logon use install-autostart.ps1 instead (the shortcuts then only open the window).

.EXAMPLE
  .\scripts\create-shortcuts.ps1                 # station from .env
  .\scripts\create-shortcuts.ps1 -Station 7go
  .\scripts\create-shortcuts.ps1 -WhatIf         # show what would be created
  .\scripts\create-shortcuts.ps1 -Uninstall
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Station,
    [switch]$NoDesktop,
    [switch]$NoStartMenu,
    [switch]$Uninstall
)
. "$PSScriptRoot\_common.ps1"

$desktop = [Environment]::GetFolderPath('Desktop')
$menuDir = Join-Path ([Environment]::GetFolderPath('Programs')) 'AIKENSA'
$icon = Join-Path $Root 'assets\aikensa.ico'
$label = 'AIKENSA'
if ($Station) { $label = "AIKENSA $Station" }

$links = @()
if (-not $NoDesktop) {
    $links += @{ Path = Join-Path $desktop "$label.lnk"; Bat = 'AIKENSA.bat'; Desc = 'AIKENSA station window' }
}
if (-not $NoStartMenu) {
    $links += @{ Path = Join-Path $menuDir "$label.lnk"; Bat = 'AIKENSA.bat'; Desc = 'AIKENSA station window' }
    $links += @{ Path = Join-Path $menuDir "$label (browser).lnk"; Bat = 'AIKENSA-browser.bat'; Desc = 'AIKENSA in the web browser' }
}

if ($Uninstall) {
    foreach ($l in $links) {
        if ((Test-Path $l.Path) -and $PSCmdlet.ShouldProcess($l.Path, 'Remove shortcut')) {
            Remove-Item $l.Path; Write-Host "removed $($l.Path)"
        }
    }
    if ((Test-Path $menuDir) -and -not (Get-ChildItem $menuDir) -and $PSCmdlet.ShouldProcess($menuDir, 'Remove empty folder')) {
        Remove-Item $menuDir
    }
    return
}

$shell = New-Object -ComObject WScript.Shell
foreach ($l in $links) {
    $target = Join-Path $Root $l.Bat
    if (-not (Test-Path $target)) { throw "$target not found" }
    if (-not $PSCmdlet.ShouldProcess($l.Path, "Create shortcut to $($l.Bat)")) { continue }
    $dir = Split-Path -Parent $l.Path
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    $s = $shell.CreateShortcut($l.Path)
    $s.TargetPath = $target
    $s.Arguments = $Station
    $s.WorkingDirectory = $Root
    $s.WindowStyle = 7        # minimised: the console is the server log
    $s.Description = $l.Desc
    if (Test-Path $icon) { $s.IconLocation = "$icon,0" }
    $s.Save()
    Write-Host "created $($l.Path)"
}
