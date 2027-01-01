import base64
import hashlib
import os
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
LIBRARY_FIELDS = "id,title,quality,size_bytes,likes,source,created_at"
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
    "player client", "unable to extract", "po token",
)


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


def _ydl_options(workdir, ffmpeg, client=None, quality="best"):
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
    if client:
        opts["extractor_args"] = {"youtube": {"player_client": [client]}}
    cookies = _cookies_path()
    if cookies:
        opts["cookiefile"] = cookies
    if PROXY:
        opts["proxy"] = PROXY
    return opts


def _error(message, status=400):
    return jsonify({"error": message}), status


def _friendly_error(raw):
    """Turn yt-dlp's raw error text into something a user can act on."""
    text = re.sub(r"^ERROR:\s*", "", str(raw)).strip()
    lower = text.lower()
    if "sign in to confirm" in lower or "not a bot" in lower or "no player url available" in lower:
        return (
            "YouTube is asking this server to prove it is not a bot. "
            "This usually happens on hosting providers' IPs. "
            "Set YTDLP_COOKIES_B64 (a cookies.txt exported from a logged-in browser) "
            "or YTDLP_PROXY on the server and try again."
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
        resp = requests.get(
            SUPABASE_URL + "/rest/v1/library_items",
            params={"id": "eq." + item_id, "select": LIBRARY_FIELDS, "limit": 1},
            headers=_sb_headers(), timeout=15,
        )
        rows = resp.json() if resp.ok else []
    except (requests.RequestException, ValueError):
        return None
    return rows[0] if rows else None


def _library_store(data, title, quality, source, ext):
    """Save one video: dedupe by hash, upload to storage, insert the row.

    Returns (status, item) where status is "added" or "duplicate".
    Raises RuntimeError with a short message on any upstream failure.
    """
    file_hash = hashlib.sha256(data).hexdigest()

    # Same bytes already in the library? Then just point at the existing item.
    try:
        resp = requests.get(
            SUPABASE_URL + "/rest/v1/library_items",
            params={"file_hash": "eq." + file_hash, "select": LIBRARY_FIELDS, "limit": 1},
            headers=_sb_headers(), timeout=15,
        )
    except requests.RequestException as exc:
        raise RuntimeError("Library database unreachable: %s" % exc)
    if resp.ok and resp.json():
        return "duplicate", resp.json()[0]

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
           "file_hash": file_hash, "storage_path": storage_path, "source": source}
    try:
        ins = requests.post(
            SUPABASE_URL + "/rest/v1/library_items",
            params={"select": LIBRARY_FIELDS},
            headers=_sb_headers({"Content-Type": "application/json", "Prefer": "return=representation"}),
            json=row, timeout=15,
        )
    except requests.RequestException as exc:
        ins = None
    if ins is not None and ins.ok and ins.json():
        return "added", ins.json()[0]

    # Two uploads of the same video raced each other: the other one won.
    if ins is not None and ins.status_code == 409:
        try:
            again = requests.get(
                SUPABASE_URL + "/rest/v1/library_items",
                params={"file_hash": "eq." + file_hash, "select": LIBRARY_FIELDS, "limit": 1},
                headers=_sb_headers(), timeout=15,
            )
            if again.ok and again.json():
                return "duplicate", again.json()[0]
        except (requests.RequestException, ValueError):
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


def _share_to_library(path, title, quality, ext):
    """Best-effort: add a finished download to the community library.

    Returns "added", "duplicate", "failed" or "off". Never raises, so a
    library problem can never break the user's actual download.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return "failed"
    if size <= 0 or size > MAX_LIBRARY_UPLOAD_MB * 1024 * 1024:
        return "failed"
    ext = ext if ext.lower() in LIBRARY_EXTS else ".mp4"
    filename = re.sub(r'[\\/:*?"<>|]', "", title or "")[:80] or "video"

    # Hosted backend (or anyone with Supabase keys): upload directly.
    if _supabase_configured():
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            status, _item = _library_store(data, _clean_text(title, 200, "Untitled"), quality, "app", ext)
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
                data={"title": title, "quality": quality, "source": "app"},
                files={"file": (filename + ext, fh)},
                timeout=(10, 240),
            )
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
    resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition, Content-Length, X-Library, X-Quality"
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


@app.get("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "service": "yt-downloader",
            "ffmpeg": bool(_find_ffmpeg()),
            "client_fallbacks": True,
            "library": _supabase_configured(),
            "endpoints": {"download": "POST /download (form field: url)",
                          "library": "GET /library"},
        }
    )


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

    ffmpeg = _find_ffmpeg()
    info, result, workdir, used_client, first_error = {}, None, None, None, None

    # yt-dlp downloads the stream(s) to a per-request temp dir and, when ffmpeg is
    # present, merges video + audio into a single MP4. First try the default client
    # (retrying once on a transient 403/429); if YouTube asks for a bot check or
    # refuses the download, retry with the alternative clients listed above.
    for client in (None,) + BOT_CHECK_CLIENTS:
        for attempt in range(2 if client is None else 1):
            workdir = tempfile.mkdtemp(prefix="ytdl_")
            try:
                with yt_dlp.YoutubeDL(_ydl_options(workdir, ffmpeg, client, quality)) as ydl:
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
        return _error(_friendly_error(first_error) if first_error else "The server finished without producing a file.", 502)

    if info.get("_type") == "playlist" and info.get("entries"):
        info = next((entry for entry in info["entries"] if entry), info)
    title = (info.get("title") or os.path.splitext(os.path.basename(result))[0]).strip()
    ext = os.path.splitext(result)[1] or ".mp4"
    mime = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
            ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg"}.get(ext.lower(), "application/octet-stream")

    size = os.path.getsize(result)

    # Community library: when the user asked for it ("share"), add the finished
    # video to the shared library before streaming it to them. Best effort -
    # the download itself never depends on this working.
    share = (request.form.get("share") or "").strip().lower() in ("1", "true", "yes", "on")
    library_status = _share_to_library(result, title, quality, ext) if share else "off"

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
    ext = _library_ext(file.filename, (file.mimetype or "").split(";")[0].strip())
    try:
        status, item = _library_store(data, title, quality, source, ext)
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
            params={"id": "eq." + item_id, "select": LIBRARY_FIELDS + ",storage_path", "limit": 1},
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
def _open_browser(port):
    try:
        import webbrowser
        webbrowser.open("http://127.0.0.1:%d/" % port)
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
    port = int(os.environ.get("PORT", 5000))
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
