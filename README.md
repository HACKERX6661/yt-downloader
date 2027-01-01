# Direct Downloader (yt-downloader)

Paste a video link, get the file. Two parts:

| Part | File | Runs on |
| - | - | - |
| Frontend (static page) | `index.html` | GitHub Pages |
| Backend (Flask + yt-dlp) | `app.py` | Render (or any Python host) |

GitHub Pages cannot download videos by itself: YouTube rejects direct browser requests (CORS) and only serves media to the server's IP. On top of that, YouTube now only offers separate video-only and audio-only streams, so the backend downloads both, merges them into one MP4 with ffmpeg, and streams that file to the browser (deleting its temp copy afterwards).

## Easiest way on your own PC (Windows)

Double-click **`start.bat`**. The first run installs everything (about a minute); after that it starts in a few seconds. It opens the downloader at:

```
http://127.0.0.1:5000/
```

Keep the black window open while downloading and close it when you are done. The local server serves both the page and the downloading, so the browser never blocks the request. This works because YouTube only blocks hosting-provider IPs like Render's - home internet is fine.

## Run the backend locally (manual)

```bash
py -m venv .venv
.venv\Scripts\activate        # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python app.py                  # http://127.0.0.1:5000
```

You need ffmpeg for YouTube downloads (the merge step). `python app.py` finds it on your `PATH`, next to `app.py`, or via the `FFMPEG_BIN` environment variable. Windows: `winget install Gyan.FFmpeg`. Linux: `sudo apt install ffmpeg`. Without it, only links that offer a single file with audio can be downloaded.

Test it without the page:

```bash
curl -X POST http://127.0.0.1:5000/download -d "url=https://www.youtube.com/watch?v=aqz-KE-bpKQ" -o test.mp4
```

## Test the page against your local backend

While `python app.py` is running, open `http://127.0.0.1:5000/` - the backend serves the page itself. (Opening `index.html` from disk or from GitHub Pages and pointing it at `http://127.0.0.1:5000` with `?api=...` no longer works in Chrome: it blocks public pages from calling localhost.)

## Deploy the backend (Render)

1. Push this repo to GitHub.
2. On Render: **New > Blueprint**, pick the repo. `render.yaml` creates a free web service named `my-yt-downloader`; its build command also downloads a static ffmpeg binary into the repo folder, where `app.py` picks it up automatically.
3. Copy the service URL (e.g. `https://my-yt-downloader.onrender.com`).
4. Put it into `DEFAULT_API` at the top of `index.html` and commit. GitHub Pages serves the page; the page calls the backend.
5. Enable GitHub Pages for the repo (Settings > Pages > Deploy from branch `main`, root folder) if it is not already on.

Free Render instances sleep after ~15 minutes idle; the first request after that takes ~30-60 seconds.

## If YouTube blocks the server ("Sign in to confirm you're not a bot")

Hosting providers' IPs are often flagged by YouTube. Two optional environment variables fix this - set them on the backend host:

- Cookies (recommended on Render): export `cookies.txt` from a browser logged in to YouTube (extension "Get cookies.txt LOCALLY"), then in Render: **Environment > Secret Files > Add Secret File**, filename `cookies.txt`; and add env var `YTDLP_COOKIES_FILE` = `/etc/secrets/cookies.txt`. Alternatively set `YTDLP_COOKIES_B64` to the base64 of the file on hosts that only allow env vars.
- `YTDLP_PROXY` - a proxy URL, e.g. `http://user:pass@host:port`.
- `ALLOWED_ORIGINS` - defaults to `*`; set it to `https://hackerx6661.github.io` to allow only your page.

Cookies are credentials: keep them in the host's secret settings, never in this repo.

## Notes

- Best quality is "best H.264 video + AAC audio", usually 720p-1080p MP4. Playlists are ignored; only the first video is downloaded.
- A transient YouTube 403/429 is retried once automatically. If a server IP is rate-limited persistently, the cookies/proxy variables above are the fix.
- The server downloads the whole merged file into a temp folder before sending it, and the browser then buffers it in memory before saving. That is fine for typical clips; very large or very long videos may hit the host's disk/memory or the 300 s gunicorn timeout.
- Downloading videos may violate a site's terms of service. Use it for content you have the right to download.
