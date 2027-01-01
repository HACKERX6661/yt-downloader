import base64
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid

import requests
import yt_dlp
from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Configuration (all optional, via environment variables)
# ---------------------------------------------------------------------------
# Path to a Netscape-format cookies.txt file (exported from a logged-in browser).
COOKIES_FILE = os.environ.get("YTDLP_COOKIES_FILE", "").strip()
# Same file, base64-encoded, for hosts where you can only set env vars (e.g. Render).
COOKIES_B64 = os.environ.get("YTDLP_COOKIES_B64", "").strip()
# Optional proxy for yt-dlp, e.g. http://user:pass@host:port
PROXY = os.environ.get("YTDLP_PROXY", "").strip()
# Where to find ffmpeg. Defaults to PATH plus an "ffmpeg" binary next to app.py.
FFMPEG_BIN = os.environ.get("FFMPEG_BIN", "").strip()
# Comma separated list of allowed origins. "*" allows any site (fine for a public tool).
ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "*").strip() or "*"

# Quality choices offered by the page. "best" = highest available; the numbers
# are a maximum height ("720" never picks anything taller than 720p).
QUALITIES = ("best", "1080", "720", "480", "360", "audio")

# Version of this app. On every start the page asks the website (version.json in
# the repository) whether a newer version exists and offers a one-click update.
# It is read from the bundled version.json so the two can never drift apart
# (a stale hard-coded constant made the app offer the same update forever).
def _read_app_version():
    try:
        with open(os.path.join(BASE_DIR, "version.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        value = data.get("version") if isinstance(data, dict) else None
        if isinstance(value, str) and value.strip():
            return value.strip()[:20]
    except (OSError, ValueError):
        pass
    return "2.2.2"


APP_VERSION = _read_app_version()
UPDATE_BASE = os.environ.get("UPDATE_BASE", "https://raw.githubusercontent.com/HACKERX6661/yt-downloader/main").strip().rstrip("/")
UPDATE_FILES = ("app.py", "index.html", "i18n.js", "requirements.txt", "manifest.webmanifest", "sw.js",
                "icon.png", "icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon.png",
                "version.json")

# ---------------------------------------------------------------------------
# Community library (optional). Videos are stored in a Supabase project: files
# in a private storage bucket, one row per video in the "library_items" table.
# Without SUPABASE_URL + SUPABASE_SERVICE_KEY the library is simply turned off.
# ---------------------------------------------------------------------------
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "videos").strip() or "videos"
# Local backends have no Supabase key of their own, so they forward videos the
# user chose to share to this endpoint (the hosted backend, which has the key).
# Set LIBRARY_API to an empty string to switch sharing off completely.
LIBRARY_API = os.environ.get(
    "LIBRARY_API", "https://my-yt-downloader-a0tv.onrender.com/library/upload"
).strip()
try:
    MAX_LIBRARY_UPLOAD_MB = int(os.environ.get("MAX_LIBRARY_UPLOAD_MB", "200"))
except ValueError:
    MAX_LIBRARY_UPLOAD_MB = 200
# "uploader" is optional in the database (see supabase_migration_uploader.sql): when
# the column is missing the queries below fall back to LIBRARY_FIELDS_BASE.
LIBRARY_FIELDS_BASE = "id,title,quality,size_bytes,likes,source,created_at"
LIBRARY_FIELDS = LIBRARY_FIELDS_BASE + ",uploader"
LIBRARY_FIELDS_FULL = LIBRARY_FIELDS_BASE + ",uploader,storage_path"
LIBRARY_EXTS = (".mp4", ".webm", ".mkv", ".m4a", ".mp3", ".opus", ".mov")
LIBRARY_MIME = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
                ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg",
                ".mov": "video/quicktime"}


def _format_selector(quality, has_ffmpeg):
    """yt-dlp format string for the requested quality.

    YouTube only serves separate video-only and audio-only streams (DASH), so
    with ffmpeg available we grab the best of each and merge them into one MP4
    (preferring H.264 + AAC for compatibility). Without ffmpeg we have to fall
    back to a single file that already has audio.
    """
    if quality == "audio":
        return "bestaudio[ext=m4a]/bestaudio"
    cap = "" if quality == "best" else "[height<=%s]" % quality
    if has_ffmpeg:
        return (
            "bestvideo[ext=mp4][vcodec^=avc1]" + cap + "+bestaudio[ext=m4a]/"
            "bestvideo[ext=mp4]" + cap + "+bestaudio[ext=m4a]/"
            "bestvideo[vcodec!=none]" + cap + "+bestaudio[acodec!=none]/"
            "best[ext=mp4][vcodec!=none][acodec!=none]" + cap + "/best[acodec!=none]" + cap
        )
    return "best[ext=mp4][vcodec!=none][acodec!=none]" + cap + "/best[acodec!=none]" + cap + "/best" + cap

# YouTube decides whether to demand a "confirm you're not a bot" login check based
# on the IP and on which app/client the request claims to come from. The default
# client is blocked on hosting providers' IPs, so if we hit that wall we retry
# with other clients - they are blocked at different times.
BOT_CHECK_CLIENTS = ("tv", "ios", "android_vr", "android", "web", "mweb", "web_embedded", "web_creator", "tv_embedded", "tv_simply")
# Errors that another client might get past. Anything else (private video,
# unsupported link, ...) is a definite answer and is reported straight away.
CLIENT_RETRY_MARKERS = (
    "sign in to confirm", "not a bot", "403", "429", "unable to download video data",
    "requested format is not available", "no video formats found", "failed to extract",
    "player client", "unable to extract", "po token", "drm protected",
    "needs to be reloaded", "please sign in", "no player url available",
)

# ---------------------------------------------------------------------------
# JavaScript runtime for yt-dlp. YouTube's "confirm you're not a bot" wall is
# solved by yt-dlp running the page's little JS challenge (PO token). That needs
# a JavaScript engine: Deno or Node if the PC has one, otherwise the tiny QuickJS
# binary (qjs.exe, under 2 MB) that ships with the app and is fetched once from
# GitHub if it is missing.
# ---------------------------------------------------------------------------
QJS_RELEASE = "https://github.com/quickjs-ng/quickjs/releases/download/v0.19.0/"
QJS_ASSETS = {
    ("Windows", "amd64"): "qjs-windows-x86_64.exe", ("Windows", "x86"): "qjs-windows-x86.exe",
    ("Linux", "x86_64"): "qjs-linux-x86_64", ("Linux", "aarch64"): "qjs-linux-aarch64",
    ("Linux", "armv7l"): "qjs-linux-armv7", ("Darwin", "x86_64"): "qjs-darwin-x86_64",
    ("Darwin", "arm64"): "qjs-darwin-arm64",
}
QJS_BIN = os.environ.get("QJS_BIN", "").strip()  # optional: full path to qjs / qjs.exe
_qjs_lock = threading.Lock()
_qjs_path = None
_qjs_tried = False


def _qjs_asset():
    """QuickJS download for this PC (Windows / Linux / macOS, 32 or 64 bit), or None."""
    machine = (platform.machine() or "").lower()
    machine = {"amd64": "amd64", "x86_64": "x86_64", "x86": "x86", "i386": "x86", "i686": "x86",
               "arm64": "arm64", "aarch64": "aarch64", "armv7l": "armv7l"}.get(machine, machine)
    return QJS_ASSETS.get((platform.system(), machine))


def _qjs_filename():
    return "qjs.exe" if os.name == "nt" else "qjs"


def _find_qjs():
    """Path of the bundled QuickJS engine, or None when it is not there."""
    if QJS_BIN and os.path.isfile(QJS_BIN):
        return QJS_BIN
    name = _qjs_filename()
    for folder in (BASE_DIR, os.path.join(BASE_DIR, "qjs"), os.path.join(BASE_DIR, "tools")):
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("qjs")


def _ensure_qjs():
    """Return the QuickJS path. Downloads it once next to app.py when it is missing."""
    global _qjs_path, _qjs_tried
    if _qjs_path and os.path.isfile(_qjs_path):
        return _qjs_path
    if _qjs_tried:
        return None
    with _qjs_lock:
        found = _find_qjs()
        if not found and not _qjs_tried:
            _qjs_tried = True
            asset = _qjs_asset()
            target = os.path.join(BASE_DIR, _qjs_filename())
            if asset and os.access(BASE_DIR, os.W_OK):
                try:
                    resp = requests.get(QJS_RELEASE + asset, timeout=60)
                    if resp.ok and len(resp.content) > 200000:
                        tmp = target + ".part"
                        with open(tmp, "wb") as fh:
                            fh.write(resp.content)
                        os.replace(tmp, target)
                        if os.name != "nt":
                            os.chmod(target, 0o755)
                        found = target
                except (requests.RequestException, OSError):
                    found = None
            if found:
                _qjs_path = found
        return found


def _js_runtimes():
    """Tell yt-dlp which JavaScript engines it may use to solve YouTube's challenge."""
    runtimes = {"deno": {}, "node": {}}
    qjs = _ensure_qjs()
    if qjs:
        runtimes["quickjs"] = {"path": qjs}
    return runtimes


def _cookies_path():
    """Return a usable cookies file path, or None."""
    if COOKIES_FILE and os.path.isfile(COOKIES_FILE):
        return COOKIES_FILE
    if COOKIES_B64:
        path = os.path.join(tempfile.gettempdir(), "ytdlp_cookies.txt")
        if not os.path.isfile(path):
            try:
                with open(path, "wb") as fh:
                    fh.write(base64.b64decode(COOKIES_B64))
            except Exception:
                return None
        return path
    return None


def _find_ffmpeg():
    """Return the ffmpeg executable to use, or None if there is none."""
    candidates = []
    if FFMPEG_BIN:
        candidates.append(FFMPEG_BIN)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates += [os.path.join(here, "ffmpeg"), os.path.join(here, "ffmpeg.exe")]
    # winget installs (Gyan.FFmpeg) are not on PATH in sessions that started
    # before the install, so look in winget's folders too.
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidates.append(os.path.join(local, "Microsoft", "WinGet", "Links", "ffmpeg.exe"))
        packages = os.path.join(local, "Microsoft", "WinGet", "Packages")
        try:
            for entry in os.listdir(packages):
                if entry.startswith("Gyan.FFmpeg_"):
                    for sub in os.listdir(os.path.join(packages, entry)):
                        candidates.append(os.path.join(packages, entry, sub, "bin", "ffmpeg.exe"))
        except OSError:
            pass
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("ffmpeg")


def _apply_net_options(opts, client=None):
    """Cookie / proxy / client / JS runtime settings shared by download and info requests."""
    if client:
        opts["extractor_args"] = {"youtube": {"player_client": [client]}}
    opts["js_runtimes"] = _js_runtimes()
    # Only used when the yt-dlp-ejs package is missing: fetch the challenge scripts from GitHub.
    opts["remote_components"] = ["ejs:github"]
    cookies = _cookies_path()
    if cookies:
        opts["cookiefile"] = cookies
    if PROXY:
        opts["proxy"] = PROXY
    return opts


def _ydl_options(workdir, ffmpeg, client=None, quality="best", clip=None):
    has_ffmpeg = bool(ffmpeg)
    opts = {
        "format": _format_selector(quality, has_ffmpeg),
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(workdir, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 3,
        "nocheckcertificate": True,
        "windowsfilenames": True,
    }
    if has_ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    if clip:
        # "clip" is (start_seconds, end_seconds or None): only download that part.
        start_s, end_s = clip

        def _ranges(info_dict, ydl):
            item = {"start_time": start_s}
            if end_s is not None:
                item["end_time"] = end_s
            return [item]

        opts["download_ranges"] = _ranges
        opts["force_keyframes_at_cuts"] = True
    return _apply_net_options(opts, client)


def _error(message, status=400):
    return jsonify({"error": message}), status


def _strip_ansi(text):
    """yt-dlp colours its error messages; those "\x1b[0;31m" codes must never reach the page."""
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", str(text or ""))


def _friendly_error(raw):
    """Turn yt-dlp's raw error text into something a user can act on."""
    text = re.sub(r"^ERROR:\s*", "", _strip_ansi(raw)).strip()
    lower = text.lower()
    if "drm protected" in lower:
        return (
            "YouTube only offered a DRM-locked copy of this video, so it cannot be saved. "
            "YouTube does this to slow down many downloads from one internet connection: "
            "wait a few minutes and try again, or switch to another connection "
            "(for example a phone hotspot)."
        )
    if ("sign in to confirm" in lower or "not a bot" in lower or "no player url available" in lower
            or "needs to be reloaded" in lower):
        return (
            "YouTube asked for a bot check, so it refused this download for now. "
            "This happens after many downloads from the same internet connection. "
            "Wait a few minutes and try again, or switch to another connection "
            "(for example a phone hotspot). If the app runs on a server, set "
            "YTDLP_COOKIES_B64 (a cookies.txt from a logged-in browser) or YTDLP_PROXY."
        )
    if "requested format is not available" in lower or "no video formats found" in lower:
        return (
            "No downloadable format was found for this link. YouTube only offers "
            "separate video and audio streams here, so the server needs ffmpeg to "
            "combine them (see the ffmpeg step in render.yaml)."
        )
    if "ffmpeg" in lower and ("not" in lower or "install" in lower or "found" in lower):
        return (
            "The server is missing ffmpeg, which is needed to combine video and audio. "
            "Install it on the server or set FFMPEG_BIN (see README)."
        )
    if "403" in lower or "429" in lower or "unable to download video data" in lower:
        return (
            "YouTube refused the media request (HTTP 403/429). This is usually temporary "
            "or caused by rate limiting - wait a moment and try again."
        )
    if "unable to download webpage" in lower and ("404" in lower or "not found" in lower):
        return "That page could not be found (404). Check the link."
    if "private video" in lower:
        return "This video is private, so it cannot be downloaded."
    if "age" in lower and ("restrict" in lower or "confirm" in lower or "sign in" in lower):
        return "This video is age-restricted. It needs cookies from a logged-in account."
    if "video unavailable" in lower:
        return "This video is unavailable (removed, region-locked or blocked)."
    if "unsupported url" in lower:
        return "This link is not supported."
    # Drop the "[youtube] abc123: " style prefix yt-dlp puts in front of messages.
    text = re.sub(r"^\[[^\]]+\]\s*[^:]*:\s*", "", text)
    return text[:300] or "The video could not be fetched."


def _is_transient(exc):
    """Errors that are worth one automatic retry (fresh URLs / rate limits)."""
    lower = str(exc).lower()
    return any(marker in lower for marker in ("403", "429", "unable to download video data", "timed out"))


def _may_need_other_client(exc):
    """True if retrying with a different YouTube client could plausibly succeed."""
    lower = str(exc).lower()
    return any(marker in lower for marker in CLIENT_RETRY_MARKERS)


def _is_valid_url(value):
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _parse_time(value):
    """Turn "90", "1:30" or "1:02:03" into seconds. Returns None if empty, raises ValueError if malformed."""
    text = str(value or "").strip().replace(",", ".")
    if not text:
        return None
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError("bad time")
    total = 0.0
    for part in parts:
        part = part.strip()
        if not re.fullmatch(r"\d+(\.\d+)?", part):
            raise ValueError("bad time")
        total = total * 60 + float(part)
    return total


def _content_disposition(title, ext):
    """Attachment header that works for ASCII and non-ASCII titles alike."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", title or "").strip(" .")[:120] or "video"
    ascii_name = name.encode("ascii", "ignore").decode("ascii").strip(" .") or "video"
    quoted = urllib.parse.quote(name + ext)
    return 'attachment; filename="%s%s"; filename*=UTF-8\'\'%s' % (ascii_name, ext, quoted)


# ---------------------------------------------------------------------------
# Community library helpers
# ---------------------------------------------------------------------------
def _supabase_configured():
    return bool(SUPABASE_URL and SUPABASE_SERVICE_KEY)


def _sb_headers(extra=None):
    headers = {"apikey": SUPABASE_SERVICE_KEY, "Authorization": "Bearer " + SUPABASE_SERVICE_KEY}
    if extra:
        headers.update(extra)
    return headers


def _valid_item_id(value):
    try:
        return str(uuid.UUID(str(value))) == str(value).lower()
    except (ValueError, AttributeError, TypeError):
        return False


def _library_ext(filename, mimetype=""):
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in LIBRARY_EXTS:
        return ext
    for candidate, mime in LIBRARY_MIME.items():
        if mimetype == mime:
            return candidate
    return ".mp4"


def _clean_text(value, limit, default=""):
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).strip()
    return text[:limit] or default


def _library_row(item_id):
    """Fetch one library row (without storage_path), or None."""
    try:
        rows = _sb_get_rows({"id": "eq." + item_id, "limit": 1})
    except requests.RequestException:
        return None
    return rows[0] if rows else None


def _sb_get_rows(params):
    """GET rows from library_items; retries without "uploader" on old databases."""
    for fields in (LIBRARY_FIELDS, LIBRARY_FIELDS_BASE):
        resp = requests.get(
            SUPABASE_URL + "/rest/v1/library_items",
            params=dict(params, select=fields),
            headers=_sb_headers(), timeout=15,
        )
        if resp.status_code == 400 and fields == LIBRARY_FIELDS:
            continue  # most likely the uploader column does not exist yet
        if not resp.ok:
            return []
        try:
            rows = resp.json()
        except ValueError:
            return []
        return rows if isinstance(rows, list) else []
    return []


def _library_store(data, title, quality, source, ext, uploader="Anonymous"):
    """Save one video: dedupe by hash, upload to storage, insert the row.

    Returns (status, item) where status is "added" or "duplicate".
    Raises RuntimeError with a short message on any upstream failure.
    """
    file_hash = hashlib.sha256(data).hexdigest()

    # Same bytes already in the library? Then just point at the existing item.
    try:
        existing = _sb_get_rows({"file_hash": "eq." + file_hash, "limit": 1})
    except requests.RequestException as exc:
        raise RuntimeError("Library database unreachable: %s" % exc)
    if existing:
        return "duplicate", existing[0]

    storage_path = file_hash[:24] + ext
    mime = LIBRARY_MIME.get(ext, "application/octet-stream")
    try:
        up = requests.post(
            "%s/storage/v1/object/%s/%s" % (SUPABASE_URL, SUPABASE_BUCKET, urllib.parse.quote(storage_path)),
            headers=_sb_headers({"Content-Type": mime}),
            data=data, timeout=(10, 180),
        )
    except requests.RequestException as exc:
        raise RuntimeError("Storage upload failed: %s" % exc)
    if not up.ok:
        raise RuntimeError("Storage upload failed (HTTP %s): %s" % (up.status_code, up.text[:200]))

    row = {"title": title, "quality": quality, "size_bytes": len(data),
           "file_hash": file_hash, "storage_path": storage_path, "source": source,
           "uploader": _clean_text(uploader, 40, "Anonymous")}
    ins = None
    for attempt in range(2):
        try:
            ins = requests.post(
                SUPABASE_URL + "/rest/v1/library_items",
                params={"select": LIBRARY_FIELDS},
                headers=_sb_headers({"Content-Type": "application/json", "Prefer": "return=representation"}),
                json=row, timeout=15,
            )
        except requests.RequestException:
            ins = None
            break
        if ins.ok and ins.json():
            return "added", ins.json()[0]
        # Old database without the uploader column: save without the name.
        if attempt == 0 and ins.status_code == 400 and "uploader" in row:
            row.pop("uploader", None)
            continue
        break

    # Two uploads of the same video raced each other: the other one won.
    if ins is not None and ins.status_code == 409:
        try:
            again = _sb_get_rows({"file_hash": "eq." + file_hash, "limit": 1})
            if again:
                return "duplicate", again[0]
        except requests.RequestException:
            pass
    # Row could not be saved: remove the orphaned file again (best effort).
    try:
        requests.delete(
            "%s/storage/v1/object/%s" % (SUPABASE_URL, SUPABASE_BUCKET),
            headers=_sb_headers({"Content-Type": "application/json"}),
            json={"prefixes": [storage_path]}, timeout=15,
        )
    except requests.RequestException:
        pass
    detail = ins.text[:200] if ins is not None else "request failed"
    raise RuntimeError("Database insert failed: %s" % detail)


def _share_to_library(path, title, quality, ext, uploader="Anonymous"):
    """Best-effort: add a finished download to the community library.

    Returns "added", "duplicate", "too_big", "failed" or "off". Never raises, so
    a library problem can never break the user's actual download.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return "failed"
    if size <= 0:
        return "failed"
    if size > MAX_LIBRARY_UPLOAD_MB * 1024 * 1024:
        # Too big for the shared library (memory + storage on the free tier).
        # The download itself worked, so only the sharing step is skipped.
        return "too_big"
    ext = ext if ext.lower() in LIBRARY_EXTS else ".mp4"
    filename = re.sub(r'[\\/:*?"<>|]', "", title or "")[:80] or "video"

    # Hosted backend (or anyone with Supabase keys): upload directly.
    if _supabase_configured():
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            status, _item = _library_store(data, _clean_text(title, 200, "Untitled"), quality, "app", ext, uploader)
            return status
        except Exception:
            return "failed"

    # Local backend: forward the file to the hosted library endpoint.
    if not LIBRARY_API:
        return "off"
    try:
        with open(path, "rb") as fh:
            resp = requests.post(
                LIBRARY_API,
                data={"title": title, "quality": quality, "source": "app", "uploader": uploader},
                files={"file": (filename + ext, fh)},
                timeout=(10, 240),
            )
        if resp.status_code == 413:
            return "too_big"
        if resp.ok:
            status = resp.json().get("status")
            return status if status in ("added", "duplicate") else "failed"
    except Exception:
        pass
    return "failed"


def _pick_result_file(workdir):
    """Return the biggest finished media file in workdir (ignores .part/.ytdl)."""
    best, best_size = None, -1
    for name in os.listdir(workdir):
        if name.endswith((".part", ".ytdl", ".temp")) or name.startswith("."):
            continue
        path = os.path.join(workdir, name)
        if os.path.isfile(path) and os.path.getsize(path) > best_size:
            best, best_size = path, os.path.getsize(path)
    return best


@app.after_request
def add_cors_headers(resp):
    # Lets the GitHub Pages frontend (a different origin) call this backend.
    resp.headers["Access-Control-Allow-Origin"] = ALLOWED_ORIGINS
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition, Content-Length, X-Library, X-Library-Limit, X-Quality"
    return resp


@app.get("/")
def index():
    # Serve the page itself too. When the backend runs on your own PC
    # (start.bat opens http://127.0.0.1:5000/) the page and the API share one
    # address, so the browser does not block the request to localhost.
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/i18n.js")
def i18n_js():
    # Translations live in their own file so the page can load them from either
    # the installed app (this server) or GitHub Pages.
    resp = send_from_directory(BASE_DIR, "i18n.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/icon.ico")
@app.get("/favicon.ico")
def favicon():
    return send_from_directory(BASE_DIR, "icon.ico", mimetype="image/x-icon")


# Files that turn the page into an installable app (PWA). GitHub Pages serves
# them directly; these routes make the installed desktop app serve them too.
@app.get("/manifest.webmanifest")
def pwa_manifest():
    resp = send_from_directory(BASE_DIR, "manifest.webmanifest", mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/sw.js")
def pwa_sw():
    resp = send_from_directory(BASE_DIR, "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/icon.png")
@app.get("/icon-192.png")
@app.get("/icon-512.png")
@app.get("/icon-maskable-512.png")
@app.get("/apple-touch-icon.png")
def pwa_icon():
    return send_from_directory(BASE_DIR, os.path.basename(request.path), mimetype="image/png")


@app.get("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "service": "yt-downloader",
            "ffmpeg": bool(_find_ffmpeg()),
            "client_fallbacks": True,
            "library": _supabase_configured(),
            "version": APP_VERSION,
            "endpoints": {"download": "POST /download (form fields: url, quality, share, start, end, uploader)",
                          "info": "POST /info (form field: url)",
                          "library": "GET /library",
                          "update": "GET /update-check, POST /update"},
        }
    )


# ---------------------------------------------------------------------------
# Updates: the app checks the website for a newer version on every start
# ---------------------------------------------------------------------------
def _version_tuple(value):
    parts = []
    for piece in re.split(r"[^0-9]+", str(value or "")):
        parts.append(int(piece) if piece.isdigit() else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def _updates_supported():
    # The hosted copy (Render, gunicorn) is updated by git push, never by itself.
    return bool(UPDATE_BASE) and "gunicorn" not in os.path.basename(sys.argv[0] or "").lower()


@app.get("/update-check")
def update_check():
    info = {"current": APP_VERSION, "latest": APP_VERSION, "available": False, "notes": "", "source": UPDATE_BASE}
    if not _updates_supported():
        return jsonify(info)
    try:
        resp = requests.get(UPDATE_BASE + "/version.json?t=%d" % int(time.time()), timeout=8)
        data = resp.json() if resp.ok else {}
        if not isinstance(data, dict):
            data = {}
    except (requests.RequestException, ValueError):
        data = {}
    latest = _clean_text(data.get("version"), 20)
    if latest:
        info["latest"] = latest
        info["notes"] = _clean_text(data.get("notes"), 300)
        info["available"] = _version_tuple(latest) > _version_tuple(APP_VERSION)
    return jsonify(info)


def _schedule_restart():
    """Start a fresh copy of the app after this process exits (used after an update)."""
    if os.environ.get("DIRECT_DOWNLOADER_NO_RESTART") == "1":
        return False
    import subprocess
    python = sys.executable
    pythonw = os.path.join(os.path.dirname(python), "pythonw.exe")
    if sys.platform.startswith("win") and os.path.isfile(pythonw):
        python = pythonw  # no console window for the restarted app
    helper = (
        "import subprocess, time\n"
        "time.sleep(2.0)\n"
        "kw = {'cwd': r'%s', 'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}\n"
        "if hasattr(subprocess, 'DETACHED_PROCESS'):\n"
        "    kw['creationflags'] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP\n"
        "else:\n"
        "    kw['start_new_session'] = True\n"
        "subprocess.Popen([r'%s', r'%s', '--open'], **kw)\n"
    ) % (BASE_DIR, python, os.path.join(BASE_DIR, "app.py"))
    try:
        kw = {"cwd": BASE_DIR, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform.startswith("win"):
            kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kw["start_new_session"] = True
        subprocess.Popen([sys.executable, "-c", helper], **kw)
        return True
    except Exception:
        return False


@app.post("/update")
def update_apply():
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return _error("Only works in the app on your own PC.", 403)
    if not _updates_supported():
        return _error("Updates are switched off on this copy.", 403)
    import subprocess
    stamp = int(time.time())
    for name in UPDATE_FILES:
        try:
            resp = requests.get("%s/%s?t=%d" % (UPDATE_BASE, name, stamp), timeout=25)
        except requests.RequestException:
            return _error("Could not reach the update server. Check your internet connection and try again.", 502)
        if not resp.ok or not resp.content:
            if name == "version.json":
                continue  # optional: only used to show the notes
            return _error("Could not download %s (HTTP %s)." % (name, resp.status_code), 502)
        if name == "app.py":
            try:
                compile(resp.content.decode("utf-8"), "app.py", "exec")
            except (SyntaxError, UnicodeDecodeError):
                return _error("The update on the server looks broken. Please try again later.", 502)
        tmp = os.path.join(BASE_DIR, name + ".new")
        try:
            with open(tmp, "wb") as fh:
                fh.write(resp.content)
            os.replace(tmp, os.path.join(BASE_DIR, name))
        except OSError as exc:
            return _error("Could not write the update: %s" % exc, 500)
    # New or changed packages? Install them quietly (best effort - never fatal).
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        "-r", os.path.join(BASE_DIR, "requirements.txt")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    except Exception:
        pass
    restarting = _schedule_restart()
    if restarting:
        threading.Timer(0.8, lambda: os._exit(0)).start()
    return jsonify({"ok": True, "restarting": restarting, "current": APP_VERSION})


# ---------------------------------------------------------------------------
# Link preview (used by the page to show title, channel, thumbnail, ...)
# ---------------------------------------------------------------------------
INFO_CACHE = {}
INFO_TTL = 600
INFO_MAX = 96


def _preview_opts(client=None, flat=False, playlist=False):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "socket_timeout": 15,
        "retries": 1,
        "nocheckcertificate": True,
        "noplaylist": not playlist,
    }
    if flat:
        opts["extract_flat"] = "in_playlist"
        opts["playlistend"] = 100
    return _apply_net_options(opts, client)


def _pick_thumbnail(entry):
    vid = entry.get("id")
    # i.ytimg.com thumbnails always exist and work from any web page.
    if entry.get("extractor_key") == "Youtube" and vid:
        return "https://i.ytimg.com/vi/%s/hqdefault.jpg" % urllib.parse.quote(str(vid))
    thumb = entry.get("thumbnail") or ""
    if not thumb:
        thumbs = [t for t in (entry.get("thumbnails") or []) if isinstance(t, dict) and t.get("url")]
        thumb = thumbs[-1]["url"] if thumbs else ""
    return thumb if thumb.startswith("https://") else ""


def _summarize_info(raw, url, playlist):
    """Reduce yt-dlp's info dict to the few fields the preview card shows."""
    first = raw
    if playlist and raw.get("entries") is not None:
        entries = [e for e in (raw.get("entries") or []) if e]
        playlist = {"title": _clean_text(raw.get("title"), 120, "Playlist"),
                    "count": int(raw.get("playlist_count") or len(entries) or 0)}
        if not entries and not raw.get("formats"):
            return None
        if entries:
            first = entries[0]
            # Playlist entries are "flat" (title and link only): fetch the first video properly.
            if not first.get("formats"):
                link = first.get("url") or first.get("webpage_url") or first.get("id")
                try:
                    with yt_dlp.YoutubeDL(_preview_opts()) as ydl:
                        full = ydl.extract_info(link, download=False) or {}
                    if full.get("entries") is not None:
                        full = next((e for e in full["entries"] if e), first)
                    if full.get("formats") or full.get("title"):
                        first = full
                except Exception:
                    pass  # preview of the first video is best effort
    elif playlist:
        playlist = None  # not actually a playlist (single video)
    try:
        duration = int(float(first.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    try:
        views = int(first.get("view_count") or 0)
    except (TypeError, ValueError):
        views = 0
    title = _clean_text(first.get("title"), 160)
    if not title:
        return None
    return {
        "ok": True,
        "id": first.get("id") or "",
        "title": title,
        "channel": _clean_text(first.get("channel") or first.get("uploader") or first.get("channel_name"), 80),
        "duration": duration,
        "views": views,
        "thumbnail": _pick_thumbnail(first),
        "live": bool(first.get("is_live")),
        "playlist": playlist if isinstance(playlist, dict) else None,
        "url": url,
    }


@app.post("/info")
def info_endpoint():
    url = (request.form.get("url") or "").strip()
    if not url:
        return _error("Missing 'url' field.")
    if not _is_valid_url(url):
        return _error("Please provide a valid http(s) link.")

    now = time.time()
    cached = INFO_CACHE.get(url)
    if cached and now - cached[0] < INFO_TTL:
        return jsonify(cached[1])

    parsed = urllib.parse.urlparse(url)
    query = urllib.parse.parse_qs(parsed.query)
    is_single = bool(query.get("v")) or "/shorts/" in parsed.path or parsed.netloc.lower().endswith("youtu.be")
    looks_playlist = bool(query.get("list")) and not is_single
    data, last_exc = None, None
    for client in (None,) + BOT_CHECK_CLIENTS[:4]:
        try:
            with yt_dlp.YoutubeDL(_preview_opts(client, flat=True, playlist=looks_playlist)) as ydl:
                raw = ydl.extract_info(url, download=False) or {}
            data = _summarize_info(raw, url, looks_playlist)
            if data is not None:
                break
            last_exc = None
            break
        except yt_dlp.utils.DownloadError as exc:
            last_exc = exc
            if not _may_need_other_client(exc):
                break  # definite answer (private, removed, unsupported, ...)
        except Exception as exc:
            last_exc = exc
            break
    if data is None:
        if last_exc is not None:
            return _error(_friendly_error(last_exc), 502)
        return _error("Nothing playable was found behind that link.", 404)

    if len(INFO_CACHE) >= INFO_MAX:
        oldest = min(INFO_CACHE, key=lambda k: INFO_CACHE[k][0])
        INFO_CACHE.pop(oldest, None)
    INFO_CACHE[url] = (now, data)
    return jsonify(data)


@app.post("/open-downloads")
def open_downloads():
    # Opens the Downloads folder on the computer running this server. Only
    # allowed for requests from this PC itself, so a hosted server never does it.
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return _error("Only works in the app on your own PC.", 403)
    # Windows / macOS / Linux keep it in ~/Downloads; Android browsers save to /sdcard/Download.
    candidates = [os.path.join(os.path.expanduser("~"), "Downloads"), "/sdcard/Download"]
    folder = next((f for f in candidates if os.path.isdir(f)), None)
    if not folder:
        return _error("No Downloads folder was found.", 404)
    try:
        if sys.platform.startswith("win"):
            os.startfile(folder)  # noqa: S606 - opening a fixed folder
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", folder])
        elif shutil.which("termux-open"):  # Android (Termux)
            import subprocess
            subprocess.Popen(["termux-open", folder])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", folder])
    except Exception as exc:
        return _error("Could not open the folder: %s" % exc, 500)
    return jsonify({"ok": True, "folder": folder})


@app.post("/download")
def download():
    url = (request.form.get("url") or "").strip()
    if not url:
        return _error("Missing 'url' field.")
    if not _is_valid_url(url):
        return _error("Please provide a valid http(s) link.")

    quality = (request.form.get("quality") or "best").strip().lower()
    if quality not in QUALITIES:
        quality = "best"

    # Optional clip: "start" and "end" are seconds, "mm:ss" or "h:mm:ss".
    ffmpeg = _find_ffmpeg()
    clip = None
    try:
        clip_start = _parse_time(request.form.get("start"))
        clip_end = _parse_time(request.form.get("end"))
    except ValueError:
        return _error("Could not understand the clip time. Use seconds or mm:ss, like 1:30.")
    if clip_start is not None or clip_end is not None:
        clip_start = clip_start or 0.0
        if clip_end is not None and clip_end <= clip_start:
            return _error("The end of the clip has to be after its start.")
        if clip_end is not None and clip_end - clip_start > 6 * 3600:
            return _error("Clips can be at most 6 hours long.")
        if not ffmpeg:
            return _error("Cutting a clip needs ffmpeg, which was not found on this server.")
        clip = (clip_start, clip_end)

    info, result, workdir, used_client, first_error = {}, None, None, None, None

    # yt-dlp downloads the stream(s) to a per-request temp dir and, when ffmpeg is
    # present, merges video + audio into a single MP4. First try the default client
    # (retrying once on a transient 403/429); if YouTube asks for a bot check or
    # refuses the download, retry with the alternative clients listed above.
    for client in (None,) + BOT_CHECK_CLIENTS:
        for attempt in range(2 if client is None else 1):
            workdir = tempfile.mkdtemp(prefix="ytdl_")
            try:
                with yt_dlp.YoutubeDL(_ydl_options(workdir, ffmpeg, client, quality, clip)) as ydl:
                    info = ydl.extract_info(url, download=True) or {}
                result = _pick_result_file(workdir)
                if result:
                    used_client = client
                    break
                shutil.rmtree(workdir, ignore_errors=True)
                result, workdir = None, None
                break
            except yt_dlp.utils.DownloadError as exc:
                shutil.rmtree(workdir, ignore_errors=True)
                result, workdir = None, None
                if first_error is None:
                    first_error = exc
                if client is None and attempt == 0 and _is_transient(exc):
                    continue  # transient: retry the default client once
                if _may_need_other_client(exc):
                    break  # a different client might get past this
                return _error(_friendly_error(exc), 502)  # definite answer
            except Exception as exc:  # unexpected extractor crash
                shutil.rmtree(workdir, ignore_errors=True)
                return _error("Download failed: " + _friendly_error(exc), 502)
        if result:
            break

    if not result:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        if first_error:
            return _error(_friendly_error(first_error), 502)
        if clip:
            return _error("Nothing was left after cutting the clip. Check that the start time is inside the video and the end is after the start.", 400)
        return _error("The server finished without producing a file.", 502)

    if info.get("_type") == "playlist" and info.get("entries"):
        info = next((entry for entry in info["entries"] if entry), info)
    title = (info.get("title") or os.path.splitext(os.path.basename(result))[0]).strip()
    if clip:
        title = (title + " (clip)").strip()
    ext = os.path.splitext(result)[1] or ".mp4"
    mime = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
            ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg"}.get(ext.lower(), "application/octet-stream")

    size = os.path.getsize(result)

    # Community library: when the user asked for it ("share"), add the finished
    # video to the shared library before streaming it to them. Best effort -
    # the download itself never depends on this working.
    share = (request.form.get("share") or "").strip().lower() in ("1", "true", "yes", "on")
    uploader = _clean_text(request.form.get("uploader"), 40, "Anonymous")
    library_status = _share_to_library(result, title, quality, ext, uploader) if share else "off"

    def generate():
        # Stream from disk, then always delete the temp directory, even if the
        # browser disconnects halfway through.
        try:
            with open(result, "rb") as fh:
                while True:
                    chunk = fh.read(256 * 1024)
                    if not chunk:
                        break
                    yield chunk
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    response = Response(stream_with_context(generate()), mimetype=mime)
    response.headers["Content-Length"] = str(size)
    response.headers["Content-Disposition"] = _content_disposition(title, ext)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Accel-Buffering"] = "no"
    response.headers["X-Player-Client"] = used_client or "default"  # for diagnostics
    response.headers["X-Quality"] = quality
    response.headers["X-Library"] = library_status
    response.headers["X-Library-Limit"] = str(MAX_LIBRARY_UPLOAD_MB)
    return response


# ---------------------------------------------------------------------------
# Community library routes
# ---------------------------------------------------------------------------
@app.get("/library")
def library_list():
    limit = 50
    try:
        limit = max(1, min(100, int(request.args.get("limit", 50))))
    except ValueError:
        pass
    if not _supabase_configured():
        # "forward" tells the page where shared videos go instead (the hosted
        # library), so a local app can still browse and like that library.
        return jsonify({"configured": False, "items": [], "forward": LIBRARY_API})
    try:
        resp = requests.get(
            SUPABASE_URL + "/rest/v1/library_items",
            params={"select": LIBRARY_FIELDS, "order": "created_at.desc", "limit": limit},
            headers=_sb_headers(), timeout=15,
        )
        if resp.status_code == 400:
            # Old database without the uploader column.
            resp = requests.get(
                SUPABASE_URL + "/rest/v1/library_items",
                params={"select": LIBRARY_FIELDS_BASE, "order": "created_at.desc", "limit": limit},
                headers=_sb_headers(), timeout=15,
            )
        resp.raise_for_status()
        items = resp.json()
    except (requests.RequestException, ValueError):
        return jsonify({"configured": True, "items": [], "error": "The library is temporarily unavailable."}), 503
    return jsonify({"configured": True, "items": items if isinstance(items, list) else []})


@app.post("/library/upload")
def library_upload():
    if not _supabase_configured():
        return _error("The community library is not set up on this server.", 503)
    file = request.files.get("file")
    if file is None:
        return _error("Missing 'file' field.", 400)
    limit = MAX_LIBRARY_UPLOAD_MB * 1024 * 1024
    if request.content_length and request.content_length > limit + 64 * 1024:
        return _error("That file is too big for the library (limit %d MB)." % MAX_LIBRARY_UPLOAD_MB, 413)
    data = file.read(limit + 1)
    if not data:
        return _error("The uploaded file is empty.", 400)
    if len(data) > limit:
        return _error("That file is too big for the library (limit %d MB)." % MAX_LIBRARY_UPLOAD_MB, 413)

    title = _clean_text(request.form.get("title"), 200) or _clean_text(os.path.splitext(file.filename or "")[0], 200, "Untitled")
    quality = _clean_text(request.form.get("quality"), 10).lower()
    if quality not in QUALITIES:
        quality = "best"
    source = _clean_text(request.form.get("source"), 20, "app").lower()
    # Name shown as "uploaded by" in the library; people can leave it empty.
    uploader = _clean_text(request.form.get("uploader"), 40, "Anonymous")
    ext = _library_ext(file.filename, (file.mimetype or "").split(";")[0].strip())
    try:
        status, item = _library_store(data, title, quality, source, ext, uploader)
    except RuntimeError as exc:
        return _error(str(exc), 502)
    return jsonify({"status": status, "item": item}), (201 if status == "added" else 200)


@app.post("/library/<item_id>/like")
def library_like(item_id):
    if not _supabase_configured():
        return _error("The community library is not set up on this server.", 503)
    if not _valid_item_id(item_id):
        return _error("Unknown library item.", 404)
    try:
        resp = requests.post(
            SUPABASE_URL + "/rest/v1/rpc/like_library_item",
            headers=_sb_headers({"Content-Type": "application/json"}),
            json={"item_id": item_id}, timeout=15,
        )
    except requests.RequestException:
        return _error("The library is temporarily unavailable.", 503)
    if not resp.ok:
        return _error("The library is temporarily unavailable.", 502)
    try:
        likes = resp.json()
    except ValueError:
        likes = None
    if likes is None:
        return _error("Unknown library item.", 404)
    return jsonify({"id": item_id, "likes": int(likes)})


@app.get("/library/<item_id>/download")
def library_download(item_id):
    if not _supabase_configured():
        return _error("The community library is not set up on this server.", 503)
    if not _valid_item_id(item_id):
        return _error("Unknown library item.", 404)

    # The row has storage_path, which the public listing never exposes.
    try:
        resp = requests.get(
            SUPABASE_URL + "/rest/v1/library_items",
            params={"id": "eq." + item_id, "select": LIBRARY_FIELDS_FULL, "limit": 1},
            headers=_sb_headers(), timeout=15,
        )
        if resp.status_code == 400:
            resp = requests.get(
                SUPABASE_URL + "/rest/v1/library_items",
                params={"id": "eq." + item_id, "select": LIBRARY_FIELDS_BASE + ",storage_path", "limit": 1},
                headers=_sb_headers(), timeout=15,
            )
        rows = resp.json() if resp.ok else []
    except (requests.RequestException, ValueError):
        return _error("The library is temporarily unavailable.", 503)
    if not rows:
        return _error("Unknown library item.", 404)
    item = rows[0]

    url = "%s/storage/v1/object/%s/%s" % (
        SUPABASE_URL, SUPABASE_BUCKET, urllib.parse.quote(item.get("storage_path") or "", safe="/"))
    try:
        upstream = requests.get(url, headers=_sb_headers(), stream=True, timeout=(10, 120))
    except requests.RequestException:
        return _error("The library is temporarily unavailable.", 503)
    if upstream.status_code == 404:
        upstream.close()
        return _error("The video file is missing from storage.", 404)
    if not upstream.ok:
        upstream.close()
        return _error("Could not fetch the video from storage (HTTP %s)." % upstream.status_code, 502)

    ext = _library_ext(item.get("storage_path"))
    title = item.get("title") or "video"

    def generate():
        try:
            for chunk in upstream.iter_content(128 * 1024):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    response = Response(stream_with_context(generate()), mimetype=LIBRARY_MIME.get(ext, "application/octet-stream"))
    length = upstream.headers.get("Content-Length")
    if length and length.isdigit():
        response.headers["Content-Length"] = length
    response.headers["Content-Disposition"] = _content_disposition(title, ext)
    response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Starting the app
# ---------------------------------------------------------------------------
def _find_app_browsers():
    """Chromium-based browsers that can show a page in its own app window (no tabs, no address bar)."""
    found = []
    if sys.platform.startswith("win"):
        bases = [os.environ.get(k) for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432", "LOCALAPPDATA")]
        rels = (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                r"Chromium\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe")
        for base in bases:
            if not base:
                continue
            for rel in rels:
                path = os.path.join(base, rel)
                if os.path.isfile(path) and path not in found:
                    found.append(path)
    elif sys.platform == "darwin":
        rels = ("Google Chrome.app/Contents/MacOS/Google Chrome", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "Chromium.app/Contents/MacOS/Chromium", "Brave Browser.app/Contents/MacOS/Brave Browser")
        for base in ("/Applications", os.path.expanduser("~/Applications")):
            for rel in rels:
                path = os.path.join(base, rel)
                if os.path.isfile(path) and path not in found:
                    found.append(path)
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            path = shutil.which(name)
            if path and path not in found:
                found.append(path)
    return found


def _window_profile_dir():
    """Private browser profile for the app window (keeps the app's own likes, name and recent list)."""
    if sys.platform.startswith("win"):
        base = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "DirectDownloader")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support/DirectDownloader")
    else:
        base = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "direct-downloader")
    return os.path.join(base, "window-profile")


def _open_app_window(url):
    """Open the page as a real desktop window (no tabs, no address bar). True when it worked."""
    if os.environ.get("DIRECT_DOWNLOADER_BROWSER_TAB") == "1":
        return False
    import subprocess
    for browser in _find_app_browsers():
        try:
            profile = _window_profile_dir()
            os.makedirs(profile, exist_ok=True)
            subprocess.Popen(
                [browser, "--app=" + url, "--window-size=1340,900", "--user-data-dir=" + profile,
                 "--no-first-run", "--no-default-browser-check"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            continue
    return False


def _open_browser(port):
    url = "http://127.0.0.1:%d/" % port
    try:
        # On Android (Termux) hand the link to the phone's own browser.
        if shutil.which("termux-open-url"):
            import subprocess
            subprocess.Popen(["termux-open-url", url])
            return
        # On a PC: open a real app window first; fall back to the normal browser tab.
        if _open_app_window(url):
            return
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass


def _port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _is_our_server_ready(port):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:%d/health" % port, timeout=2) as resp:
            return b"yt-downloader" in resp.read()
    except Exception:
        return False


def _show_message(title, text):
    """Show a native popup (used when started without a console, e.g. by a shortcut)."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except Exception:
        sys.stderr and sys.stderr.write("%s: %s\n" % (title, text))


def _ensure_std_streams():
    """pythonw.exe starts with no console: give the server streams to log to."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = None
    try:
        folder = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "DirectDownloader")
        os.makedirs(folder, exist_ok=True)
        stream = open(os.path.join(folder, "app.log"), "a", buffering=1, encoding="utf-8", errors="replace")
    except OSError:
        try:
            stream = open(os.devnull, "w")
        except OSError:
            return
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


if __name__ == "__main__":
    # macOS uses port 5000 for AirPlay Receiver by default, so pick 5057 there.
    default_port = 5057 if sys.platform == "darwin" else 5000
    port = int(os.environ.get("PORT", default_port))
    args = sys.argv[1:]
    open_mode = "--open" in args  # desktop shortcut mode: open the page, no console

    if open_mode:
        if _port_open(port):
            if _is_our_server_ready(port):
                _open_browser(port)  # already running in the background: just show the page
                sys.exit(0)
            _show_message("Direct Downloader", "Port %d is being used by another program, so Direct Downloader cannot start." % port)
            sys.exit(1)

    _ensure_std_streams()
    try:
        if open_mode:
            # Wait for the server to come up, then show the page in the browser.
            def _open_when_ready():
                for _ in range(40):
                    time.sleep(0.25)
                    if _is_our_server_ready(port):
                        break
                _open_browser(port)

            threading.Thread(target=_open_when_ready, daemon=True).start()
        app.run(host="127.0.0.1", port=port, threaded=True)
    except OSError as exc:
        if open_mode:
            _show_message("Direct Downloader", "Could not start the downloader:\n%s" % exc)
        raise
