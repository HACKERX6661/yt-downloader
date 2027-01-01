#!/usr/bin/env bash
# Direct Downloader - uninstaller for Android (Termux).
set -u

INSTALL_DIR="$HOME/direct-downloader"
PREFIX_DIR="${PREFIX:-/data/data/com.termux/files/usr}"

printf '\n'
printf '  Uninstall Direct Downloader\n'
printf '  ----------------------------------------\n\n'
printf '  This removes the app from Termux.\n'
printf '  Videos you downloaded are NOT touched.\n\n'
read -r -p "Type Y and press Enter to uninstall: " ANSWER || true
if [ "$ANSWER" != "Y" ] && [ "$ANSWER" != "y" ]; then
  echo "Cancelled."
  exit 0
fi

echo "Stopping the downloader..."
if command -v pkill >/dev/null 2>&1; then
  pkill -f "$INSTALL_DIR/app.py" 2>/dev/null || true
fi
sleep 1

echo "Removing files..."
rm -rf "$INSTALL_DIR"
rm -f "$PREFIX_DIR/bin/direct-downloader" "$HOME/.shortcuts/Direct Downloader"

printf '\n'
printf '  Direct Downloader was removed. Bye!\n\n'
