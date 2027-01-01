#!/usr/bin/env bash
# Direct Downloader - uninstaller for Linux.
set -u

INSTALL_DIR="$HOME/.local/share/direct-downloader"
BIN_FILE="$HOME/.local/bin/direct-downloader"
DESKTOP_FILE="$HOME/.local/share/applications/direct-downloader.desktop"
ICON_FILE="$HOME/.local/share/icons/hicolor/512x512/apps/direct-downloader.png"

printf '\n'
printf '  Uninstall Direct Downloader\n'
printf '  ----------------------------------------\n\n'
printf '  This removes the app and its settings.\n'
printf '  Downloaded videos in your Downloads folder are NOT touched.\n\n'
read -r -p "Type Y and press Enter to uninstall: " ANSWER || true
if [ "$ANSWER" != "Y" ] && [ "$ANSWER" != "y" ]; then
  echo "Cancelled."
  exit 0
fi

echo "Stopping the downloader..."
if command -v pkill >/dev/null 2>&1; then
  pkill -f "$INSTALL_DIR/.venv" 2>/dev/null || true
fi
sleep 1

echo "Removing files..."
rm -rf "$INSTALL_DIR"
rm -f "$BIN_FILE" "$DESKTOP_FILE" "$ICON_FILE"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true

printf '\n'
printf '  Direct Downloader was removed. Bye!\n\n'
