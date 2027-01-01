@echo off
setlocal EnableExtensions
title Direct Downloader - Installer

set "INSTALL_DIR=%LOCALAPPDATA%\Programs\Direct Downloader"

echo.
echo   Direct Downloader - Installer
echo   ----------------------------------------------------
echo   This installs the downloader for your user account:
echo     %INSTALL_DIR%
echo   and puts a "Direct Downloader" shortcut on your Desktop
echo   and in the Start Menu. No admin rights needed.
echo.

REM ---------- 1. Find Python; install it if missing ----------
call :find_python
if not defined PYEXE (
  echo Python is missing - installing it now ^(about 1 minute^)...
  winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
  call :find_python
)
if not defined PYEXE (
  echo.
  echo Could not install Python automatically.
  echo Please install it from https://www.python.org/downloads/
  echo ^(tick "Add python.exe to PATH" during setup^), then run install.bat again.
  pause
  exit /b 1
)

REM ---------- 2. Copy the app files ----------
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
if not exist "%INSTALL_DIR%" (
  echo Could not create "%INSTALL_DIR%".
  pause
  exit /b 1
)
for %%F in (app.py index.html i18n.js requirements.txt version.json qjs.exe icon.ico uninstall.bat manifest.webmanifest sw.js icon.png icon-192.png icon-512.png icon-maskable-512.png apple-touch-icon.png) do (
  if exist "%~dp0%%F" copy /y "%~dp0%%F" "%INSTALL_DIR%\%%F" >nul
)
if not exist "%INSTALL_DIR%\app.py" (
  echo Could not copy the app files. Keep this folder intact and run install.bat again.
  pause
  exit /b 1
)

REM ---------- 3. First-time setup in a private .venv folder ----------
if not exist "%INSTALL_DIR%\.venv\Scripts\python.exe" (
  echo Setting up the downloader ^(first time only, about a minute^)...
  "%PYEXE%" -m venv "%INSTALL_DIR%\.venv"
  if errorlevel 1 goto :failed
  "%INSTALL_DIR%\.venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
)
REM Also on an existing install: a new version may need a new package.
"%INSTALL_DIR%\.venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r "%INSTALL_DIR%\requirements.txt"
if errorlevel 1 goto :failed

REM ---------- 4. Find ffmpeg; install it if missing ----------
set "HAVE_FFMPEG="
where ffmpeg >nul 2>nul && set "HAVE_FFMPEG=1"
if not defined HAVE_FFMPEG if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" set "HAVE_FFMPEG=1"
if not defined HAVE_FFMPEG (
  for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg_*") do (
    for /d %%E in ("%%D\ffmpeg-*") do (
      if exist "%%E\bin\ffmpeg.exe" set "HAVE_FFMPEG=1"
    )
  )
)
if not defined HAVE_FFMPEG (
  echo ffmpeg is missing - installing it now ^(about 1 minute^)...
  winget install -e --id Gyan.FFmpeg --silent --accept-package-agreements --accept-source-agreements
)

REM ---------- 5. Desktop + Start Menu shortcuts ----------
echo Creating shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = New-Object -ComObject WScript.Shell; $pyw = Join-Path $env:INSTALL_DIR '.venv\Scripts\pythonw.exe'; $icon = Join-Path $env:INSTALL_DIR 'icon.ico'; foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { $lnk = $s.CreateShortcut((Join-Path $d 'Direct Downloader.lnk')); $lnk.TargetPath = $pyw; $lnk.Arguments = 'app.py --open'; $lnk.WorkingDirectory = $env:INSTALL_DIR; $lnk.IconLocation = $icon + ',0'; $lnk.Description = 'Direct Downloader'; $lnk.Save() }; $u = $s.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Uninstall Direct Downloader.lnk')); $u.TargetPath = Join-Path $env:INSTALL_DIR 'uninstall.bat'; $u.WorkingDirectory = $env:INSTALL_DIR; $u.IconLocation = $icon + ',0'; $u.Save()"

REM ---------- 6. Start it ----------
echo Starting Direct Downloader...
start "" /d "%INSTALL_DIR%" "%INSTALL_DIR%\.venv\Scripts\pythonw.exe" app.py --open

echo.
echo   Done! Direct Downloader is installed.
echo.
echo   Open it any time from the "Direct Downloader" icon on your
echo   Desktop or in the Start Menu. The page should open in your
echo   browser in a few seconds (no black window - it runs quietly
echo   in the background).
echo.
echo   To remove it later, use "Uninstall Direct Downloader" in the
echo   Start Menu.
echo.
pause
goto :eof

:find_python
set "PYEXE="
where py >nul 2>nul && set "PYEXE=py"
if not defined PYEXE (
  python --version >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
if not defined PYEXE if exist "%WINDIR%\py.exe" set "PYEXE=%WINDIR%\py.exe"
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE if exist "%ProgramFiles%\Python312\python.exe" set "PYEXE=%ProgramFiles%\Python312\python.exe"
goto :eof

:failed
echo.
echo Setup failed. Check your internet connection and run install.bat again.
pause
exit /b 1
