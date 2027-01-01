#!/bin/bash
# Direct Downloader - uninstaller for macOS.
set -u

INSTALL_DIR="$HOME/Library/Application Support/Direct Downloader"
APP_DIR="$HOME/Applications/Direct Downloader.app"

printf '\n'
printf '  Uninstall Direct Downloader\n'
printf '  ----------------------------------------\n\n'
printf '  This removes the app and its settings from your Mac.\n'
printf '  Downloaded videos in your Downloads folder are NOT touched.\n\n'
read -r -p "Type Y and press Enter to uninstall: " ANSWER || true
if [ "$ANSWER" != "Y" ] && [ "$ANSWER" != "y" ]; then
  echo "Cancelled."
  exit 0
fi

echo "Stopping the downloader..."
if command -v pgrep >/dev/null 2>&1; then
  pgrep -f "$INSTALL_DIR/.venv" 2>/dev/null | while read -r PID; do
    kill "$PID" 2>/dev/null || true
  done
fi
sleep 1

echo "Removing files..."
rm -rf "$INSTALL_DIR" "$APP_DIR"

printf '\n'
printf '  Direct Downloader was removed. Bye!\n\n'
read -r -p "Press Enter to close..." _ || true
