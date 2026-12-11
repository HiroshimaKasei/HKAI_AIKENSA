@echo off
rem Double-click to start AIKENSA: server + full-screen station window.
rem   AIKENSA.bat            this PC's station (data\station\station.yaml; named on the setup page)
rem   AIKENSA.bat dev        development: a simulated station of config\stations
rem Keep this window open: it is the server. Closing it stops AIKENSA.
setlocal
title AIKENSA server
set "ARGS=-App"
if not "%~1"=="" set "ARGS=-App -Station %~1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\run.ps1" %ARGS%
if errorlevel 1 pause
