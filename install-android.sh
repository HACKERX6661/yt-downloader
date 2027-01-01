#!/usr/bin/env bash
# Direct Downloader - installer for Android (Termux).
# 1. Install Termux (free) from F-Droid: https://f-droid.org/packages/com.termux/
# 2. Open Termux, go to the extracted folder and run:  bash install-android.sh
set -u

SRC="$(cd "$(dirname "$0")" && pwd)"
INSTALL_DIR="$HOME/direct-downloader"
PREFIX_DIR="${PREFIX:-/data/data/com.termux/files/usr}"
BIN_DIR="$PREFIX_DIR/bin"
SHORTCUT_DIR="$HOME/.shortcuts"

note() { printf '%s\n' "$*"; }

if [ -z "${TERMUX_VERSION:-}" ] && [ ! -d "/data/data/com.termux" ]; then
  note "This installer is for Termux on Android."
  note "On a computer use install-linux.sh (Linux) or install-mac.command (macOS)."
  exit 1
fi

note ""
note "  Direct Downloader - Installer for Android (Termux)"
note "  ----------------------------------------------------"
note "  This installs the downloader for your user account:"
note "    $INSTALL_DIR"
note "  and adds a 'direct-downloader' command."
note ""
note "Updating Termux packages (can take a few minutes the first time)..."
pkg update -y >/dev/null 2>&1 || true

note "Installing Python and ffmpeg..."
pkg install -y python ffmpeg </dev/null || true

PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  note "Installing Python again..."
  pkg install -y python </dev/null || true
  PY="$(command -v python3 || command -v python || true)"
fi
if [ -z "$PY" ]; then
  note ""
  note "Could not install Python. Check your internet connection and run install-android.sh again."
  exit 1
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  note "ffmpeg is still missing - try:  pkg install ffmpeg"
fi

# ---------- Copy the app files ----------
if ! mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$SHORTCUT_DIR"; then
  note "Could not create $INSTALL_DIR. Keep this folder in Termux's home (e.g. ~/download) and try again."
  exit 1
fi
for f in app.py index.html i18n.js requirements.txt version.json qjs icon.ico icon.png manifest.webmanifest sw.js icon-192.png icon-512.png icon-maskable-512.png apple-touch-icon.png uninstall-android.sh; do
  if [ -f "$SRC/$f" ]; then cp -f "$SRC/$f" "$INSTALL_DIR/$f"; fi
done
if [ ! -f "$INSTALL_DIR/app.py" ]; then
  note "Could not copy the app files. Keep this folder intact and run install-android.sh again."
  exit 1
fi

# ---------- Install the Python packages ----------
note "Installing the downloader's Python packages (about a minute)..."
"$PY" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
if ! "$PY" -m pip install --quiet -r "$INSTALL_DIR/requirements.txt"; then
  note "Setup failed. Check your internet connection and run install-android.sh again."
  exit 1
fi

# ---------- Launcher command + Termux:Widget home screen shortcut ----------
cat > "$BIN_DIR/direct-downloader" <<'LAUNCH'
#!/data/data/com.termux/files/usr/bin/sh
cd "$HOME/direct-downloader" || exit 1
if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock; fi
exec python app.py --open
LAUNCH
chmod +x "$BIN_DIR/direct-downloader"

# With the free "Termux:Widget" app you can put this on your home screen.
cat > "$SHORTCUT_DIR/Direct Downloader" <<'LAUNCH'
#!/data/data/com.termux/files/usr/bin/sh
cd "$HOME/direct-downloader" || exit 1
if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock; fi
exec python app.py --open
LAUNCH
chmod +x "$SHORTCUT_DIR/Direct Downloader"

# ---------- Start it (in the background, so Termux can be closed) ----------
note "Starting Direct Downloader..."
if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock >/dev/null 2>&1 || true; fi
( cd "$INSTALL_DIR" && nohup "$PY" app.py --open >/dev/null 2>&1 & )

note ""
note "  Done! Direct Downloader is installed."
note ""
note "  Next time, type:  direct-downloader"
note "  The page opens in your phone's browser in a few seconds"
note "  (address: http://127.0.0.1:5000/). Keep the Termux notification"
note "  running while you download; if Android closes it, turn off battery"
note "  optimisation for Termux in Android Settings -> Apps -> Termux."
note ""
note "  Tip: install the free 'Termux:Widget' app (F-Droid) and add the"
note "  'Direct Downloader' shortcut to your home screen."
note ""
note "  To remove it later, run:  bash \"$INSTALL_DIR/uninstall-android.sh\""
note ""
