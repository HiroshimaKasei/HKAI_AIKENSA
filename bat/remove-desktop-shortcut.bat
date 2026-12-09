@echo off
rem Double-click to remove the AIKENSA shortcuts made by create-desktop-shortcut.bat (Desktop and Start menu).
rem   remove-desktop-shortcut.bat         the "AIKENSA" shortcut
rem   remove-desktop-shortcut.bat 7go     the "AIKENSA 7go" shortcut
setlocal
set "ARGS=-Uninstall"
if not "%~1"=="" set "ARGS=-Uninstall -Station %~1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\create-shortcuts.ps1" %ARGS%
pause
