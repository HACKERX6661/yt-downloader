#!/usr/bin/env bash
# Direct Downloader - installer for Linux.
# Run it in a terminal:  bash install-linux.sh
set -u

SRC="$(cd "$(dirname "$0")" && pwd)"
INSTALL_DIR="$HOME/.local/share/direct-downloader"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/512x512/apps"

note() { printf '%s\n' "$*"; }

note ""
note "  Direct Downloader - Installer"
note "  ----------------------------------------------------"
note "  This installs the downloader for your user account:"
note "    $INSTALL_DIR"
note "  and adds a Direct Downloader entry to your app menu."
note ""

SUDO=""
if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then SUDO="sudo"; fi

pkg_install_python() {
  if command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get update -y >/dev/null 2>&1
    $SUDO apt-get install -y python3 python3-venv python3-pip
  elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y python3 python3-pip
  elif command -v yum >/dev/null 2>&1; then
    $SUDO yum install -y python3 python3-pip
  elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -Sy --noconfirm python python-pip
  elif command -v zypper >/dev/null 2>&1; then
    $SUDO zypper --non-interactive install python3 python3-pip
  elif command -v apk >/dev/null 2>&1; then
    $SUDO apk add python3 py3-pip
  else
    return 1
  fi
}

pkg_install_ffmpeg() {
  if command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get install -y ffmpeg
  elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y ffmpeg || $SUDO dnf install -y ffmpeg-free
  elif command -v yum >/dev/null 2>&1; then
    $SUDO yum install -y ffmpeg
  elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -S --noconfirm ffmpeg
  elif command -v zypper >/dev/null 2>&1; then
    $SUDO zypper --non-interactive install ffmpeg
  elif command -v apk >/dev/null 2>&1; then
    $SUDO apk add ffmpeg
  else
    return 1
  fi
}

# Static ffmpeg build for systems where the package manager has no ffmpeg.
download_static_ffmpeg() {
  case "$(uname -m)" in
    x86_64|amd64) URL="https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz" ;;
    aarch64|arm64) URL="https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz" ;;
    *) return 1 ;;
  esac
  TMP="$(mktemp -d)"
  if curl -fL --retry 2 -s -o "$TMP/ffmpeg.tar.xz" "$URL" && tar -xJf "$TMP/ffmpeg.tar.xz" -C "$TMP" 2>/dev/null; then
    FOUND="$(find "$TMP" -type f -name ffmpeg -perm -u+x | head -n 1)"
    if [ -n "$FOUND" ]; then
      cp -f "$FOUND" "$INSTALL_DIR/ffmpeg" && chmod +x "$INSTALL_DIR/ffmpeg" && rm -rf "$TMP"
      return 0
    fi
  fi
  rm -rf "$TMP"
  return 1
}

find_python() {
  for c in python3 python3.13 python3.12 python3.11 python3.10 python3.9 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      command -v "$c"; return 0
    fi
  done
  return 1
}

# ---------- 1. Find Python 3 (9 or newer); install it if missing ----------
PY="$(find_python || true)"
if [ -z "$PY" ]; then
  note "Python 3 is missing - installing it now (you may be asked for your password)..."
  pkg_install_python || true
  PY="$(find_python || true)"
fi
if [ -z "$PY" ]; then
  note ""
  note "Could not install Python automatically."
  note "Please install Python 3.9 or newer (for example: sudo apt install python3 python3-venv python3-pip)"
  note "and run install-linux.sh again."
  exit 1
fi

# ---------- 2. Copy the app files ----------
mkdir -p "$INSTALL_DIR" || { note "Could not create $INSTALL_DIR"; exit 1; }
for f in app.py index.html i18n.js requirements.txt version.json qjs icon.ico icon.png manifest.webmanifest sw.js icon-192.png icon-512.png icon-maskable-512.png apple-touch-icon.png uninstall-linux.sh; do
  if [ -f "$SRC/$f" ]; then cp -f "$SRC/$f" "$INSTALL_DIR/$f"; fi
done
if [ ! -f "$INSTALL_DIR/app.py" ]; then
  note "Could not copy the app files. Keep this folder intact and run install-linux.sh again."
  exit 1
fi

# ---------- 3. First-time setup in a private .venv folder ----------
if [ ! -x "$INSTALL_DIR/.venv/bin/python" ]; then
  note "Setting up the downloader (first time only, about a minute)..."
  if ! "$PY" -m venv "$INSTALL_DIR/.venv" 2>/dev/null; then
    note "The Python venv module is missing - installing it..."
    pkg_install_python || true
    "$PY" -m venv "$INSTALL_DIR/.venv" || { note "Could not create the Python environment. On Debian/Ubuntu try: sudo apt install python3-venv"; exit 1; }
  fi
  "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet --upgrade pip
  if ! "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet -r "$INSTALL_DIR/requirements.txt"; then
    note "Setup failed. Check your internet connection and run install-linux.sh again."
    exit 1
  fi
fi

# ---------- 4. Find ffmpeg; install it if missing ----------
if command -v ffmpeg >/dev/null 2>&1 || [ -x "$INSTALL_DIR/ffmpeg" ]; then
  :
else
  note "ffmpeg is missing - installing it now (you may be asked for your password)..."
  if pkg_install_ffmpeg >/dev/null 2>&1 && command -v ffmpeg >/dev/null 2>&1; then
    note "ffmpeg installed."
  elif download_static_ffmpeg; then
    note "ffmpeg installed."
  else
    note "Could not install ffmpeg automatically. Downloads still work, but merging"
    note "video + audio and clips need it. Install it with your package manager (e.g. sudo apt install ffmpeg)."
  fi
fi

# ---------- 5. Launcher command, app menu entry and icon ----------
note "Adding Direct Downloader to your app menu..."
mkdir -p "$BIN_DIR" "$APPS_DIR" "$ICON_DIR" "$HOME/.local/share/icons/hicolor/512x512/apps"

cat > "$BIN_DIR/direct-downloader" <<'LAUNCH'
#!/bin/sh
exec "$HOME/.local/share/direct-downloader/.venv/bin/python" "$HOME/.local/share/direct-downloader/app.py" --open "$@"
LAUNCH
chmod +x "$BIN_DIR/direct-downloader"

ICON_PATH="$ICON_DIR/direct-downloader.png"
if [ -f "$INSTALL_DIR/icon-512.png" ]; then cp -f "$INSTALL_DIR/icon-512.png" "$ICON_PATH"; fi

cat > "$APPS_DIR/direct-downloader.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Direct Downloader
Comment=Download YouTube videos
Exec="$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/app.py" --open
Icon=$ICON_PATH
Terminal=false
Categories=Network;AudioVideo;
StartupNotify=false
DESKTOP
chmod +x "$APPS_DIR/direct-downloader.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true

# ---------- 6. Start it ----------
note "Starting Direct Downloader..."
nohup "$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/app.py" --open >/dev/null 2>&1 &

note ""
note "  Done! Direct Downloader is installed."
note ""
note "  Start it any time from your app menu (Direct Downloader) or by"
note "  running:  direct-downloader"
note "  The page opens in your browser in a few seconds; the address is"
note "  http://127.0.0.1:5000/ (it runs quietly in the background)."
note ""
note "  To remove it later, run:  bash \"$INSTALL_DIR/uninstall-linux.sh\""
note ""
