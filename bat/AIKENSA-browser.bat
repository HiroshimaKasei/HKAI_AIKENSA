@echo off
rem Double-click to start AIKENSA: server + the UI in the default web browser.
rem   AIKENSA-browser.bat            this PC's station (data\station\station.yaml)
rem   AIKENSA-browser.bat dev        development: a simulated station of config\stations
rem Keep this window open: it is the server. Closing it stops AIKENSA.
setlocal
title AIKENSA server
set "ARGS=-Browser"
if not "%~1"=="" set "ARGS=-Browser -Station %~1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\run.ps1" %ARGS%
if errorlevel 1 pause
