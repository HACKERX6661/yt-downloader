@echo off
setlocal
cd /d "%~dp0"

REM Starts the downloader on this PC and opens your page connected to it.
REM Keep this window open while downloading. Close it when you are done.

if not exist ".venv\Scripts\python.exe" (
  echo First run: installing the downloader, this takes a minute...
  python -m venv .venv
  if errorlevel 1 (
    echo.
    echo Python was not found. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup, then run this again.
    pause
    exit /b 1
  )
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
  if errorlevel 1 (
    echo.
    echo Installing the packages failed. Check your internet connection and try again.
    pause
    exit /b 1
  )
)

if /i not "%~1"=="--no-browser" start "" "http://127.0.0.1:5000/"

echo.
echo Downloader is running. Keep this window open, go to the browser tab that opened
echo (http://127.0.0.1:5000/), paste a YouTube link and press Download.
echo.
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
