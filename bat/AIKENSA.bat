@echo off
rem Double-click to start AIKENSA: server + full-screen station window.
rem   AIKENSA.bat            station from .env (AIKENSA_STATION)
rem   AIKENSA.bat 7go        a specific station (config\stations\7go.yaml)
rem Keep this window open: it is the server. Closing it stops AIKENSA.
setlocal
title AIKENSA server
set "ARGS=-App"
if not "%~1"=="" set "ARGS=-App -Station %~1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\run.ps1" %ARGS%
if errorlevel 1 pause
