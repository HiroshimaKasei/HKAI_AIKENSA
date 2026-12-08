<#
.SYNOPSIS
  Make AIKENSA start automatically when the station user logs on to Windows.

.DESCRIPTION
  Registers two Task Scheduler tasks for the CURRENT user (no admin rights needed):
    AIKENSA Server   - backend (API + web UI + cameras + PLC) under `aikensa supervise`,
                       which restarts it within seconds if it ever exits or crashes
    AIKENSA Display  - the full-screen station window (waits until the server answers)
  Tasks run in the user's desktop session, which is required for the OK/NG sounds and USB cameras.
  Before the server starts, the server task runs scripts\update.ps1 (git fast-forward from the remote;
  never blocks the start). -NoUpdate registers the task without it; AIKENSA_AUTO_UPDATE=0 in .env disables it.

  For a fully unattended station also enable Windows automatic sign-in for this user
  (netplwiz, or Sysinternals Autologon) - that step is deliberately not scripted because it
  involves the account password.

.EXAMPLE
  .\scripts\install-autostart.ps1 -Station 7go
  .\scripts\install-autostart.ps1 -Station lab -NoDisplay -BindHost 0.0.0.0
  .\scripts\install-autostart.ps1 -Station 7go -WhatIf      # show what would be registered
  .\scripts\install-autostart.ps1 -Uninstall
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Station,
    [int]$Port = 8000,
    [string]$BindHost = '127.0.0.1',
    [switch]$NoDisplay,
    [switch]$NoUpdate,
    [switch]$Uninstall
)
. "$PSScriptRoot\_common.ps1"

$ServerTask  = 'AIKENSA Server'
$DisplayTask = 'AIKENSA Display'
$TaskPath    = '\AIKENSA\'

if ($Uninstall) {
    foreach ($name in $ServerTask, $DisplayTask) {
        $t = Get-ScheduledTask -TaskName $name -TaskPath $TaskPath -ErrorAction SilentlyContinue
        if ($t -and $PSCmdlet.ShouldProcess($name, 'Unregister scheduled task')) {
            Stop-ScheduledTask -InputObject $t -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -InputObject $t -Confirm:$false
            Write-Host "Removed $name"
        }
    }
    return
}

if (-not $Station) { throw 'Give -Station <id> (the config\stations\<id>.yaml this PC runs).' }
Assert-Venv
Invoke-VenvPy -m aikensa config check --station $Station
if (-not (Test-Path (Join-Path $Frontend 'dist\index.html'))) { throw 'Web UI not built. Run scripts\setup.ps1 first.' }

$user = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

# pythonw = no console window; all output goes to data\logs\aikensa.log
$serverAction = New-ScheduledTaskAction -Execute $VenvPyW -WorkingDirectory $Root `
    -Argument "-m aikensa supervise --station $Station --port $Port --host $BindHost"
$serverActions = @($serverAction)
$serverWhat = "$VenvPyW -m aikensa supervise --station $Station --port $Port"
if (-not $NoUpdate) {
    # Task actions run one after the other: first the git update (always exits 0, log: data\logs\update.log),
    # then the server. AIKENSA_AUTO_UPDATE=0 in .env turns the update off without re-registering.
    $updateScript = Join-Path $PSScriptRoot 'update.ps1'
    $updateAction = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $Root `
        -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$updateScript`""
    $serverActions = @($updateAction, $serverAction)
    $serverWhat = "scripts\update.ps1, then $serverWhat"
}
$serverTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user

if ($PSCmdlet.ShouldProcess("$TaskPath$ServerTask", "Register: $serverWhat")) {
    Register-ScheduledTask -TaskName $ServerTask -TaskPath $TaskPath -Action $serverActions -Trigger $serverTrigger `
        -Principal $principal -Settings $settings -Description 'AIKENSA inspection backend' -Force | Out-Null
    Write-Host "Registered $ServerTask"
}

if (-not $NoDisplay) {
    $displayAction = New-ScheduledTaskAction -Execute $VenvPyW -WorkingDirectory $Root `
        -Argument "-m aikensa app --port $Port"
    $displayTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $displayTrigger.Delay = 'PT5S'
    if ($PSCmdlet.ShouldProcess("$TaskPath$DisplayTask", "Register: $VenvPyW -m aikensa app --port $Port")) {
        Register-ScheduledTask -TaskName $DisplayTask -TaskPath $TaskPath -Action $displayAction `
            -Trigger $displayTrigger -Principal $principal -Settings $settings `
            -Description 'AIKENSA full-screen station window' -Force | Out-Null
        Write-Host "Registered $DisplayTask"
    }
}

Write-Host ''
Write-Host "Done. Start now without logging off:  Start-ScheduledTask -TaskPath '$TaskPath' -TaskName '$ServerTask'" -ForegroundColor Green
