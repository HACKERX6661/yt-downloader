#!/bin/bash
# Direct Downloader - installer for macOS.
# Double-click this file in Finder. If macOS refuses to open it, right-click it -> Open,
# or open Terminal, cd into this folder and run:  bash install-mac.command
set -u

SRC="$(cd "$(dirname "$0")" && pwd)"
INSTALL_DIR="$HOME/Library/Application Support/Direct Downloader"
APP_DIR="$HOME/Applications/Direct Downloader.app"

note() { printf '%s
' "$*"; }
pause() { read -r -p "Press Enter to close..." _ || true; }

note ""
note "  Direct Downloader - Installer"
note "  ----------------------------------------------------"
note "  This installs the downloader for your user account:"
note "    $INSTALL_DIR"
note "  and adds Direct Downloader to ~/Applications."
note ""

# ---------- 1. Find Python 3 (9 or newer); ask Apple to install it if missing ----------
find_python() {
  for c in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      command -v "$c"; return 0
    fi
  done
  return 1
}

PY="$(find_python || true)"
if [ -z "$PY" ]; then
  note "Python is missing - opening the Apple installer for it..."
  xcode-select --install >/dev/null 2>&1 || true
  note ""
  note "Finish that installation (a window from Apple should appear),"
  note "then double-click install-mac.command again."
  note ""
  pause
  exit 1
fi

# ---------- 2. Copy the app files ----------
mkdir -p "$INSTALL_DIR" || { note "Could not create $INSTALL_DIR"; pause; exit 1; }
for f in app.py index.html i18n.js requirements.txt version.json qjs icon.ico icon.png manifest.webmanifest sw.js icon-192.png icon-512.png icon-maskable-512.png apple-touch-icon.png uninstall-mac.command; do
  if [ -f "$SRC/$f" ]; then cp -f "$SRC/$f" "$INSTALL_DIR/$f"; fi
done
if [ ! -f "$INSTALL_DIR/app.py" ]; then
  note "Could not copy the app files. Keep this folder intact and run install-mac.command again."
  pause
  exit 1
fi

# ---------- 3. First-time setup in a private .venv folder ----------
if [ ! -x "$INSTALL_DIR/.venv/bin/python" ]; then
  note "Setting up the downloader (first time only, about a minute)..."
  "$PY" -m venv "$INSTALL_DIR/.venv" || { note "Could not create the Python environment."; pause; exit 1; }
  "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet --upgrade pip
  if ! "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet -r "$INSTALL_DIR/requirements.txt"; then
    note "Setup failed. Check your internet connection and run install-mac.command again."
    pause
    exit 1
  fi
fi

# ---------- 4. Find ffmpeg; install it if missing ----------
if command -v ffmpeg >/dev/null 2>&1 || [ -x "$INSTALL_DIR/ffmpeg" ]; then
  :
else
  note "ffmpeg is missing - installing it (about a minute)..."
  if command -v brew >/dev/null 2>&1 && brew install ffmpeg >/dev/null 2>&1; then
    note "ffmpeg installed with Homebrew."
  else
    case "$(uname -m)" in
      arm64) FF_URL="https://github.com/eugeneware/ffmpeg-static/releases/download/b6.0/ffmpeg-darwin-arm64" ;;
      *)     FF_URL="https://github.com/eugeneware/ffmpeg-static/releases/download/b6.0/ffmpeg-darwin-x64" ;;
    esac
    if curl -fL --retry 2 -s -o "$INSTALL_DIR/ffmpeg" "$FF_URL" && chmod +x "$INSTALL_DIR/ffmpeg" && "$INSTALL_DIR/ffmpeg" -version >/dev/null 2>&1; then
      note "ffmpeg installed."
    else
      rm -f "$INSTALL_DIR/ffmpeg"
      note "Could not install ffmpeg automatically. Downloads still work, but merging"
      note "video + audio and clips need it. Install it with:  brew install ffmpeg"
    fi
  fi
fi

# ---------- 5. Create the app in ~/Applications ----------
note "Creating the Direct Downloader app..."
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"

# The launcher starts the downloader quietly in the background and opens the page.
cat > "$APP_DIR/Contents/MacOS/Direct Downloader" <<'LAUNCHER'
#!/bin/bash
APP_DIR="$HOME/Library/Application Support/Direct Downloader"
PY="$APP_DIR/.venv/bin/python"
[ -x "$PY" ] || exit 1
cd "$APP_DIR" || exit 1
nohup "$PY" app.py --open >/dev/null 2>&1 &
exit 0
LAUNCHER
chmod +x "$APP_DIR/Contents/MacOS/Direct Downloader"

# Icon: build icon.icns from the PNG with macOS's own sips + iconutil.
ICON_PNG="$INSTALL_DIR/icon-512.png"
if [ -f "$ICON_PNG" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  TMPDIR_ICON="$(mktemp -d)"
  ICONSET="$TMPDIR_ICON/DirectDownloader.iconset"
  mkdir -p "$ICONSET"
  for size in 16 32 128 256 512; do
    double=$((size * 2))
    sips -z $size $size "$ICON_PNG" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null 2>&1
    sips -z $double $double "$ICON_PNG" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null 2>&1
  done
  iconutil -c icns "$ICONSET" -o "$APP_DIR/Contents/Resources/icon.icns" >/dev/null 2>&1 || true
  rm -rf "$TMPDIR_ICON"
fi

cat > "$APP_DIR/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Direct Downloader</string>
  <key>CFBundleDisplayName</key><string>Direct Downloader</string>
  <key>CFBundleIdentifier</key><string>com.hackerx6661.direct-downloader</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Direct Downloader</string>
  <key>CFBundleIconFile</key><string>icon.icns</string>
  <key>LSMinimumSystemVersion</key><string>10.15</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

# Let Finder notice the new app and clear the "downloaded from the internet" flag.
touch "$APP_DIR"
xattr -dr com.apple.quarantine "$APP_DIR" >/dev/null 2>&1 || true

# ---------- 6. Start it ----------
note "Starting Direct Downloader..."
open "$APP_DIR" >/dev/null 2>&1 || true

note ""
note "  Done! Direct Downloader is installed in ~/Applications."
note ""
note "  Open it any time from Finder -> Applications -> Direct Downloader"
note "  (or Launchpad). The page opens in your browser in a few seconds."
note "  It runs quietly in the background; the address is http://127.0.0.1:5057/"
note ""
note "  To remove it later, double-click uninstall-mac.command (also copied"
note "  into the downloader's folder)."
note ""
pause
