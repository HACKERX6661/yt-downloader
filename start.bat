@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Direct Downloader

echo.
echo   Direct Downloader
echo   ----------------------------------------------------
echo.

REM ---------- 1. Find Python; install it if missing ----------
set "PYEXE="
where py >nul 2>nul && set "PYEXE=py"
if not defined PYEXE (
  python --version >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  echo Python is missing - installing it now ^(about 1 minute^)...
  winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
  if not defined PYEXE if exist "%WINDIR%\py.exe" set "PYEXE=%WINDIR%\py.exe"
  if not defined PYEXE if exist "%ProgramFiles%\Python312\python.exe" set "PYEXE=%ProgramFiles%\Python312\python.exe"
)
if not defined PYEXE (
  echo.
  echo Could not install Python automatically.
  echo Please install it from https://www.python.org/downloads/
  echo ^(tick "Add python.exe to PATH" during setup^), then run start.bat again.
  pause
  exit /b 1
)

REM ---------- 2. First-time setup in a private .venv folder ----------
if not exist ".venv\Scripts\python.exe" (
  echo Setting up the downloader for the first time...
  "%PYEXE%" -m venv .venv
  if errorlevel 1 goto :failed
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
  if errorlevel 1 goto :failed
)

REM ---------- 3. Find ffmpeg; install it if missing ----------
set "FFMPEG_BIN="
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo ffmpeg is missing - installing it now ^(about 1 minute^)...
  winget install -e --id Gyan.FFmpeg --silent --accept-package-agreements --accept-source-agreements
  for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg_*") do (
    for /d %%E in ("%%D\ffmpeg-*") do (
      if exist "%%E\bin\ffmpeg.exe" set "FFMPEG_BIN=%%E\bin\ffmpeg.exe"
    )
  )
)

REM ---------- 4. Open the page and start the downloader ----------
if /i not "%~1"=="--no-browser" start "" "http://127.0.0.1:5000/"

echo.
echo Downloader is running. Keep this window open while downloading.
echo Go to the browser tab that opened ^(http://127.0.0.1:5000/^),
echo paste a YouTube link and press Download. Close this window when done.
echo.
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
goto :eof

:failed
echo.
echo Setup failed. Check your internet connection and run start.bat again.
pause
exit /b 1
