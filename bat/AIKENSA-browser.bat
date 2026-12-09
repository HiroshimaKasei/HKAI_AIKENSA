@echo off
rem Double-click to start AIKENSA: server + the UI in the default web browser.
rem   AIKENSA-browser.bat            station from .env (AIKENSA_STATION)
rem   AIKENSA-browser.bat 7go        a specific station (config\stations\7go.yaml)
rem Keep this window open: it is the server. Closing it stops AIKENSA.
setlocal
title AIKENSA server
set "ARGS=-Browser"
if not "%~1"=="" set "ARGS=-Browser -Station %~1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\run.ps1" %ARGS%
if errorlevel 1 pause
