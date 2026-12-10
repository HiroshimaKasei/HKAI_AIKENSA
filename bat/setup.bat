@echo off
rem Double-click to install / update AIKENSA on this PC (backend Python environment, PyTorch, web UI).
rem Run it once on a new PC and again after every update. Takes several minutes the first time (downloads).
rem The window stays open at the end so you can read the result or the error.
rem   setup.bat                 default (GPU detected automatically)
rem   setup.bat -Torch cpu      PC without a supported NVIDIA GPU
setlocal
title AIKENSA setup
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\scripts\setup.ps1" %*
if errorlevel 1 (
  echo.
  echo SETUP FAILED - read the red error message above.
) else (
  echo.
  echo SETUP OK.
)
pause
