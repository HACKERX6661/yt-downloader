import base64
import os
import re
import shutil
import tempfile
import urllib.parse

import yt_dlp
from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

app = Flask(__name__)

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
    resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition, Content-Length"
    return resp


@app.get("/")
def index():
    # Serve the page itself too. When the backend runs on your own PC
    # (start.bat opens http://127.0.0.1:5000/) the page and the API share one
    # address, so the browser does not block the request to localhost.
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "index.html")


@app.get("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "service": "yt-downloader",
            "ffmpeg": bool(_find_ffmpeg()),
            "client_fallbacks": True,
            "endpoints": {"download": "POST /download (form field: url)"},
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
    return response


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), threaded=True)
