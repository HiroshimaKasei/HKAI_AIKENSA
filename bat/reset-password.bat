@echo off
rem Double-click when the engineering password (Settings > Lock) is forgotten: removes it on this PC, after a
rem question. AIKENSA may keep running. Then set a new password on Settings > Lock.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\reset-password.ps1"
pause
