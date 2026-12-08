@echo off
rem Double-click to create AIKENSA shortcuts on the Desktop and in the Start menu.
rem   create-shortcuts.bat 7go          shortcuts for a specific station
rem   create-shortcuts.bat -Uninstall   remove them again
setlocal
set "ARGS="
if not "%~1"=="" (
  if /I "%~1"=="-Uninstall" (set "ARGS=-Uninstall") else (set "ARGS=-Station %~1")
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\create-shortcuts.ps1" %ARGS%
pause
