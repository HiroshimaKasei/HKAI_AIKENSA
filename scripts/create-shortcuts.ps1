<#
.SYNOPSIS
  Create Windows shortcuts that start AIKENSA with a double-click.

.DESCRIPTION
  Creates, for the CURRENT user (no admin rights needed), with the AIKENSA logo (assets\aikensa.ico):
    Desktop\AIKENSA.lnk                    -> bat\AIKENSA.bat          (server + full-screen station window)
    Start menu\AIKENSA\AIKENSA.lnk         -> bat\AIKENSA.bat
    Start menu\AIKENSA\AIKENSA (browser)   -> bat\AIKENSA-browser.bat  (server + UI in the web browser)
  -Browser makes the Desktop shortcut open the web browser instead of the station window.
  The server console starts minimised; closing it stops AIKENSA.
  The shortcut uses a copy data\icons\aikensa-<hash>.ico named after its content: Windows caches icons
  by path, so a changed logo gets a new path and shows at once (run the script again after a logo change).
  Double-click launchers for this script: bat\create-desktop-shortcut.bat, bat\remove-desktop-shortcut.bat.
  For start at Windows logon use install-autostart.ps1 instead (the shortcuts then only open the window).

.EXAMPLE
  .\scripts\create-shortcuts.ps1                 # this PC's station (data\station\station.yaml)
  .\scripts\create-shortcuts.ps1 -Station dev    # development station
  .\scripts\create-shortcuts.ps1 -NoStartMenu -Browser   # Desktop only, opens the web browser
  .\scripts\create-shortcuts.ps1 -WhatIf         # show what would be created
  .\scripts\create-shortcuts.ps1 -Uninstall
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Station,
    [switch]$NoDesktop,
    [switch]$NoStartMenu,
    [switch]$Browser,
    [switch]$Uninstall
)
. "$PSScriptRoot\_common.ps1"

$desktop = [Environment]::GetFolderPath('Desktop')
$menuDir = Join-Path ([Environment]::GetFolderPath('Programs')) 'AIKENSA'
$icon = Join-Path $Root 'assets\aikensa.ico'
$label = 'AIKENSA'
if ($Station) { $label = "AIKENSA $Station" }

$links = @()
$app = @{ Bat = 'bat\AIKENSA.bat'; Desc = 'AIKENSA station window' }
$web = @{ Bat = 'bat\AIKENSA-browser.bat'; Desc = 'AIKENSA in the web browser' }
if ($Uninstall) { $NoDesktop = $false; $NoStartMenu = $false }   # remove every shortcut this script makes
if (-not $NoDesktop) {
    $d = $app; if ($Browser) { $d = $web }
    $links += @{ Path = Join-Path $desktop "$label.lnk"; Bat = $d.Bat; Desc = $d.Desc }
}
if (-not $NoStartMenu) {
    $links += @{ Path = Join-Path $menuDir "$label.lnk"; Bat = $app.Bat; Desc = $app.Desc }
    $links += @{ Path = Join-Path $menuDir "$label (browser).lnk"; Bat = $web.Bat; Desc = $web.Desc }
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

# Windows caches a shortcut's icon by file path: point the shortcut at a copy named after the icon's content,
# so a new logo is a new path and is shown at once (the old cached picture is never reused).
$linkIcon = $null
if (Test-Path $icon) {
    $hash = (Get-FileHash -Algorithm SHA256 $icon).Hash.Substring(0, 10).ToLower()
    $iconDir = Join-Path $Root 'data\icons'
    $linkIcon = Join-Path $iconDir "aikensa-$hash.ico"
    if (-not (Test-Path $linkIcon) -and $PSCmdlet.ShouldProcess($linkIcon, 'Copy the shortcut icon')) {
        if (-not (Test-Path $iconDir)) { New-Item -ItemType Directory -Path $iconDir | Out-Null }
        Copy-Item $icon $linkIcon
    }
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
    if ($linkIcon) { $s.IconLocation = "$linkIcon,0" }
    $s.Save()
    Write-Host "created $($l.Path)"
}

# tell Explorer that icons changed, so open Desktop / Start menu windows redraw with the new picture
if ($links.Count -gt 0 -and -not $WhatIfPreference) {
    Add-Type -Namespace AikensaShell -Name Notify -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("shell32.dll")]
public static extern void SHChangeNotify(int eventId, uint flags, System.IntPtr item1, System.IntPtr item2);
'@
    [AikensaShell.Notify]::SHChangeNotify(0x08000000, 0, [System.IntPtr]::Zero, [System.IntPtr]::Zero)   # SHCNE_ASSOCCHANGED
}
