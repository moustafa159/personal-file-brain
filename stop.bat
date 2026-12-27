@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" stop.py
) else (
  python stop.py
)
timeout /t 3 >nul
