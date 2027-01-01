@echo off
setlocal EnableExtensions
title Uninstall Direct Downloader

set "INSTALL_DIR=%LOCALAPPDATA%\Programs\Direct Downloader"

echo.
echo   Uninstall Direct Downloader
echo   ----------------------------------------
echo.
echo   This removes the app, its shortcut and its settings from your PC.
echo   Downloaded videos in your Downloads folder are NOT touched.
echo.
set "ANSWER="
set /p "ANSWER=Type Y and press Enter to uninstall: "
if /i not "%ANSWER%"=="Y" (
  echo Cancelled.
  pause
  exit /b 0
)

echo Stopping the downloader...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$dir = (Join-Path $env:LOCALAPPDATA 'Programs\Direct Downloader'); Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($dir, [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Sleep -Milliseconds 800"

powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { foreach ($n in @('Direct Downloader.lnk', 'Uninstall Direct Downloader.lnk')) { $p = Join-Path $d $n; if (Test-Path $p) { Remove-Item $p -Force -ErrorAction SilentlyContinue } } }"

echo Removing files...
cd /d "%TEMP%"
if exist "%INSTALL_DIR%" rmdir /s /q "%INSTALL_DIR%"
if exist "%LOCALAPPDATA%\DirectDownloader" rmdir /s /q "%LOCALAPPDATA%\DirectDownloader"

echo.
echo   Direct Downloader was removed. Bye!
echo.
pause
