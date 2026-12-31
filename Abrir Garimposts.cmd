@echo off
title Garimposts
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Falta instalar. Rode instalar.ps1 primeiro.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -X utf8 "app\servidor.py"
if errorlevel 1 pause
