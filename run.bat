@echo off
setlocal
cd /d "%~dp0"
title Personal File Brain

rem --- Find Python (3.10-3.12 recommended) ---
set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
  echo Python was not found. Install Python 3.11 or 3.12 from https://www.python.org/downloads/
  echo IMPORTANT: tick "Add python.exe to PATH" during installation, then run this file again.
  pause
  exit /b 1
)

rem --- Create virtual environment on first run ---
if not exist ".venv\Scripts\python.exe" (
  echo First run: creating local environment...
  %PY% -m venv .venv
  if errorlevel 1 ( echo Failed to create .venv & pause & exit /b 1 )
)

rem --- Install dependencies if missing ---
".venv\Scripts\python.exe" -c "import flask, pypdf, docx, openpyxl, pptx, PIL, yaml, numpy, fastembed" >nul 2>nul
if errorlevel 1 (
  echo Installing dependencies (first run only, needs internet)...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 ( echo Dependency installation failed. Check your internet and try again. & pause & exit /b 1 )
)

rem --- Check OCR (optional but recommended for screenshots) ---
where tesseract >nul 2>nul
if errorlevel 1 (
  echo.
  echo NOTE: Tesseract OCR was not found. Image/screenshot text search will be OFF.
  echo To enable Arabic+English OCR, install Tesseract from:
  echo   https://github.com/UB-Mannheim/tesseract/wiki
  echo and select the Arabic language pack during installation.
  echo The app still works without it.
  echo.
)

rem --- Start in background (no console window to keep open), open browser ---
echo Starting Personal File Brain at http://127.0.0.1:5004
echo First launch may download the local semantic model (~240 MB) when you index/search.
start "" ".venv\Scripts\pythonw.exe" run.py
timeout /t 3 >nul
start "" "http://127.0.0.1:5004"
echo.
echo Running in the background. To stop it, double-click stop.bat
timeout /t 4 >nul
endlocal
