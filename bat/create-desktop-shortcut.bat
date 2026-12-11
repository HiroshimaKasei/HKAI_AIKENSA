@echo off
rem Double-click once: puts an "AIKENSA" shortcut (with the AIKENSA logo) on the Desktop of this Windows user.
rem Double-clicking that shortcut then starts AIKENSA: the server (minimised window) and the full-screen
rem AIKENSA window. Run it again after moving the AIKENSA folder. No admin rights needed.
rem   create-desktop-shortcut.bat             this PC's station (the usual one)
rem   create-desktop-shortcut.bat dev         shortcut "AIKENSA dev" for a development station
rem   create-desktop-shortcut.bat -Browser    open the UI in the web browser instead of the AIKENSA window
rem   create-desktop-shortcut.bat -StartMenu  also add it to the Start menu
setlocal
set "MENU=-NoStartMenu"
set "WEB="
set "STATION="
:next
if "%~1"=="" goto run
if /I "%~1"=="-Browser" (set "WEB=-Browser") else if /I "%~1"=="-StartMenu" (set "MENU=") else (set "STATION=-Station %~1")
shift
goto next
:run
set "ARGS=%MENU% %WEB% %STATION%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\create-shortcuts.ps1" %ARGS%
pause
