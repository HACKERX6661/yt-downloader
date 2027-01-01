# Direct Downloader (yt-downloader)

Paste a video link, get the file - or drag a YouTube link onto the page and it starts by itself. The page is in glass style, speaks 15 languages, and can share videos to a **community library** where anyone can download them and leave a like. It works on Windows, macOS, Linux and Android, and can be installed as an app (PWA) on phones and computers.

| Part | Files | Runs on |
| - | - | - |
| Frontend (static page) | `index.html`, `i18n.js`, `icon.ico`, PWA files (`manifest.webmanifest`, `sw.js`, `icon-*.png`, `apple-touch-icon.png`) | GitHub Pages, and your own PC |
| Backend (Flask + yt-dlp) | `app.py` | your own PC (the app), Render (library + fallback) |
| Windows installer | `install.bat`, `uninstall.bat` | Windows 10/11 |
| macOS installer | `install-mac.command`, `uninstall-mac.command` | macOS 10.15+ |
| Linux installer | `install-linux.sh`, `uninstall-linux.sh` | Linux desktops |
| Android installer | `install-android.sh`, `uninstall-android.sh` | Android via Termux |
| iPhone / iPad | nothing to install - the site is a PWA (Share > Add to Home Screen) | iOS Safari |

GitHub Pages cannot download videos by itself: YouTube rejects direct browser requests (CORS) and only serves media to the server's IP. The downloader therefore runs on your own computer, where YouTube allows it. YouTube only offers separate video-only and audio-only streams, so the backend downloads both, merges them into one MP4 with ffmpeg, and sends that file to the browser (deleting its temp copy afterwards).

## Downloads (Windows 10/11)

Everything is in the [`downloads/`](downloads) folder (also linked on the site):

| File | What it is |
| - | - |
| `DirectDownloaderSetup.exe` | Normal installer for modern 64-bit Windows - double-click it and you're done |
| `DirectDownloaderSetup-x86.exe` | Same installer for old 32-bit Windows |
| `DirectDownloader-Portable-x64.zip` | Portable (64-bit): unzip anywhere, run `Start Direct Downloader.bat`, nothing to install |
| `DirectDownloader-Portable-x86.zip` | Portable (32-bit): same for old 32-bit Windows |

The **portable ZIPs** bring their own Python and download ffmpeg once on first start; deleting the folder removes the app.

## Install the app (Windows 10/11, recommended)

1. On the site, click **Download for Windows** (it downloads `DirectDownloaderSetup.exe`), or grab the ZIP and double-click **`install.bat`** for the script version.
2. Double-click the setup file.

That's it. The installer:

- installs **Python** and **ffmpeg** by itself via the built-in `winget` if you don't have them,
- copies the app to `%LOCALAPPDATA%\Programs\Direct Downloader` and creates its own private `.venv` there (no admin rights needed),
- puts a **Direct Downloader** icon on your Desktop and in the Start Menu,
- starts the app once and opens the page in your browser.

After that, open **Direct Downloader** from the Desktop or Start Menu like any other app. It runs quietly in the background (no black window) and the page opens in your browser. Clicking the icon again just brings the page back. To remove it, use **Uninstall Direct Downloader** in the Start Menu - your downloaded videos stay untouched.

The very first install takes about two minutes, later starts take a few seconds. If the app ever fails to open, check `%LOCALAPPDATA%\DirectDownloader\app.log`.

### No-install option: `start.bat`

Prefer not to install anything? Double-click **`start.bat`** in the extracted folder instead. It installs Python and ffmpeg if missing, sets up a `.venv` folder right there on first run, and opens `http://127.0.0.1:5000/`. Keep the black window open while downloading and close it when you are done.

## Install the app on other devices

- **macOS:** extract the ZIP and double-click `install-mac.command` (right-click > Open if macOS blocks it). It uses the built-in Python 3 (or opens Apple's installer for it), installs ffmpeg (Homebrew or a static build), creates `~/Applications/Direct Downloader.app` with a proper icon, and starts it. The app uses port **5057** on macOS because AirPlay takes 5000.
- **Linux:** extract the ZIP and run `bash install-linux.sh` in a terminal. It installs Python 3 / ffmpeg with your package manager when missing (static ffmpeg as a fallback), puts everything in `~/.local/share/direct-downloader`, and adds a **Direct Downloader** entry to your app menu plus the `direct-downloader` command.
- **Android:** install **Termux** (free) from [F-Droid](https://f-droid.org/packages/com.termux/), extract the ZIP inside Termux (for example in `~/download`) and run `bash install-android.sh`. It installs Python and ffmpeg via `pkg`, adds the `direct-downloader` command and a "Direct Downloader" shortcut in `~/.shortcuts` for the free **Termux:Widget** app, then starts it and opens your browser. Keep the Termux notification alive while downloading (disable battery optimisation for Termux).
- **iPhone / iPad:** Apple does not allow downloader apps, so there is no installer. Open the site in Safari, tap **Share > Add to Home Screen** (or the **Install as app** button, which explains the steps), then download videos from the community library right in the browser.
- **Installable on any device (PWA):** the site ships a web app manifest and a service worker, so Chrome/Edge on Android, Windows, macOS, Linux and ChromeOS offer **Install app** in the address bar; the landing page also shows an **Install as app** button when the browser allows it.

Each installer is a plain readable script. The macOS, Linux and Android ones are tested for syntax but were written on a Windows PC - if one fails, the terminal output tells you which step.

## Features

- **Paste button** - grabs a YouTube link from your clipboard in one click. Press Enter or click Download to start. **Ctrl+V anywhere** in the app also drops the copied link into the box.
- **Drag & drop** - drag a link (or text containing one) from your browser onto the page; the download starts right away.
- **Link preview** - as soon as a YouTube link is in the box, a card shows its thumbnail, title, channel, duration, views (and "LIVE now" or playlist info). Powered by `POST /info`.
- **Clips** - tick "Download only a part" and enter a start and/or end time (`0:30`, `1:15`, `1:02:03` or plain seconds) to download just that piece. Needs ffmpeg; the file name gets " (clip)" added.
- **Quality picker** - Best available, 1080p, 720p, 480p, 360p, or Audio only (M4A).
- **Open Downloads folder** - in the app on your own PC, a button opens the folder where the browser saves your videos.
- **Recent downloads** - your last downloads are kept in this browser as chips; click one to download it again.
- **Community library** - tick "Add to community library" (on by default) when downloading and the video appears in the shared library, where anyone can download it and leave a like. The library has a **search box** and **sorting** (newest / most liked).
- **15 languages** - English, Deutsch, Español, Français, Português, Italiano, Polski, Русский, Українська, Türkçe, العربية (right-to-left), हिन्दी, 中文, 日本語, 한국어. The page picks your browser language automatically; the picker in the header changes it and remembers your choice.

## Community library

When "Add to community library" is ticked, the finished video is uploaded to the cloud (Supabase: files in a private bucket, one row per video in a table). The page lists shared videos below the downloader and on the site; each card has a Download button and a like button. Likes are stored per browser, so one visitor can like a video once. Identical files are only stored once.

**Until the cloud is set up the library section simply stays hidden** - everything else works as usual.

### One-time setup (for the repo owner)

1. Create a free project at [supabase.com](https://supabase.com) (no credit card needed).
2. In the Supabase dashboard open **SQL Editor**, paste the whole contents of `supabase_setup.sql` and click **Run**. This creates the `library_items` table, the private `videos` bucket, the `like_library_item` function and the security rules.
3. On [Render](https://dashboard.render.com), open the `my-yt-downloader` service: **Environment > Add Environment Variable**:
   - `SUPABASE_URL` = your Project URL (Supabase: Project Settings > Data API)
   - `SUPABASE_SERVICE_KEY` = your `service_role` secret key (Supabase: Project Settings > API Keys)
4. Save (Render redeploys automatically). Open `https://my-yt-downloader-a0tv.onrender.com/health` - it should now include `"library": true`.

Both values are secrets: set them only in Render's environment settings, never in this repo.

### How sharing works

- A backend that has `SUPABASE_URL` + `SUPABASE_SERVICE_KEY` (the hosted one) uploads shared videos straight to Supabase.
- Everyone's local app has no cloud keys: it forwards shared videos to the hosted backend (`LIBRARY_API`), and when its own library is "not configured" the page browses the hosted library instead. So all users see the same library.
- Set `LIBRARY_API` to an empty string to switch sharing off in a local app.
- Library downloads are proxied by the backend (`GET /library/<id>/download`), so the bucket itself stays private.

### Library API

| Method & path | What it does |
| - | - |
| `GET /library?limit=60` | `{"configured": true, "items": [...]}` - newest first. `{"configured": false, ...}` when no cloud is set up. |
| `POST /library/upload` | multipart: `file`, `title`, `quality`, optional `source`. Returns `201` (added), `200` (duplicate), `413` (too big), `503` (library off). |
| `POST /library/<id>/like` | Adds one like, returns `{"likes": n}`. |
| `GET /library/<id>/download` | Streams the stored file with a proper filename. |

`POST /download` accepts an optional `share=1` form field; the response header `X-Library` tells the page whether sharing worked (`added`, `duplicate`, `failed`, `off`).

### Download, preview and utility API

| Method & path | What it does |
| - | - |
| `POST /info` | Form field `url`. Returns `{"ok": true, "title", "channel", "duration", "views", "thumbnail", "live", "playlist": {"title", "count"} | null}` for the link preview. Cached in memory for 10 minutes. |
| `POST /download` | Form fields `url`, `quality`, optional `share=1`, optional `start` and `end` (seconds, `mm:ss` or `h:mm:ss`) to cut a clip. Clip errors return `400` with a readable message (bad time, end before start, longer than 6 hours, ffmpeg missing). |
| `POST /open-downloads` | Opens the Downloads folder of the computer running the server. Only allowed from `127.0.0.1` / `::1` (so a hosted server returns `403`). |

### Moderation

The library is public: anyone who opens the page can download and like, no account needed. To remove a video, delete its row in the `library_items` table and its file in the `videos` bucket (Supabase dashboard). `MAX_LIBRARY_UPLOAD_MB` (default 200) caps the size of shared files.

## Configuration (environment variables)

| Variable | Default | Meaning |
| - | - | - |
| `PORT` | `5000` (`5057` on macOS) | Port the backend listens on (local only, `127.0.0.1`). |
| `FFMPEG_BIN` | - | Full path to ffmpeg. Otherwise it is looked for on `PATH`, in WinGet's folders, next to `app.py`. |
| `ALLOWED_ORIGINS` | `*` | Which sites may call the backend. Set to `https://hackerx6661.github.io` to allow only your page. |
| `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` | - | Turn the community library on (see above). |
| `SUPABASE_BUCKET` | `videos` | Storage bucket name. |
| `LIBRARY_API` | hosted `/library/upload` | Where a local app forwards shared videos. Empty string = never share. |
| `MAX_LIBRARY_UPLOAD_MB` | `200` | Largest file the library accepts. |
| `YTDLP_COOKIES_FILE`, `YTDLP_COOKIES_B64`, `YTDLP_PROXY` | - | Only needed if YouTube blocks the server (see below). |

## Run the backend locally (manual)

```bash
py -m venv .venv
.venv\Scripts\activate        # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python app.py                  # http://127.0.0.1:5000
```

`python app.py --open` starts it hidden in the background (used by the shortcut) and opens the page when the server is ready. Without ffmpeg only links that offer a single file with audio can be downloaded. Test without the page:

```bash
curl -X POST http://127.0.0.1:5000/download -d "url=https://www.youtube.com/watch?v=aqz-KE-bpKQ" -o test.mp4
```

## Deploy the backend (Render)

1. Push this repo to GitHub.
2. On Render: **New > Blueprint**, pick the repo. `render.yaml` creates a free web service named `my-yt-downloader`; its build command also downloads a static ffmpeg binary into the repo folder, where `app.py` picks it up automatically.
3. Copy the service URL (e.g. `https://my-yt-downloader.onrender.com`).
4. Put it into `DEFAULT_API` at the top of the script in `index.html` and commit.
5. Enable GitHub Pages for the repo (Settings > Pages > Deploy from branch `main`, root folder) if it is not already on.

Free Render instances sleep after ~15 minutes idle; the first request after that takes ~30-60 seconds. On Render the server is used for the **library** and as a fallback; direct downloads work from the local app because YouTube blocks hosting-provider IPs like Render's.

## If YouTube blocks the server ("Sign in to confirm you're not a bot")

Hosting providers' IPs are often flagged by YouTube. Optional environment variables on the backend host:

- Cookies: export `cookies.txt` from a browser logged in to YouTube (extension "Get cookies.txt LOCALLY"), then in Render: **Environment > Secret Files > Add Secret File**, filename `cookies.txt`; and add env var `YTDLP_COOKIES_FILE` = `/etc/secrets/cookies.txt`. Alternatively set `YTDLP_COOKIES_B64` to the base64 of the file.
- `YTDLP_PROXY` - a proxy URL, e.g. `http://user:pass@host:port`.

Cookies are credentials: keep them in the host's secret settings, never in this repo.

## Translations

All page text lives in `i18n.js` - one list of keys and one list of strings per language, in the same order. To fix a wording, edit the string in that language's list. To add a language, copy an existing `[code, "Name", "ltr", [...]]` entry, change the code/name and translate the strings in the same order (set `"rtl"` for right-to-left languages). Dynamic states (progress, errors, library cards) are re-rendered in the new language immediately when the picker changes.

The translations were written with care but not proof-read by native speakers - corrections are welcome.

## Project files

| File | Purpose |
| - | - |
| `index.html` | The whole page: app view (on your PC) and landing page (GitHub Pages), styles, logic. |
| `i18n.js` | Translations for 15 languages + the little `I18N` helper. |
| `app.py` | Flask backend: `/`, `/i18n.js`, `/icon.ico`, `/info`, `/download`, `/open-downloads`, `/library...`, `/health`, PWA files. |
| `install.bat` / `uninstall.bat` | Per-user installer and uninstaller for Windows. |
| `install-mac.command` / `uninstall-mac.command` | Installer and uninstaller for macOS (`~/Applications/Direct Downloader.app`). |
| `install-linux.sh` / `uninstall-linux.sh` | Installer and uninstaller for Linux desktops. |
| `install-android.sh` / `uninstall-android.sh` | Installer and uninstaller for Android (Termux). |
| `start.bat` | Portable launcher for Windows (no install). |
| `downloads/` | Ready-made downloads: `DirectDownloaderSetup.exe` (x64), `DirectDownloaderSetup-x86.exe`, `DirectDownloader-Portable-x64.zip`, `DirectDownloader-Portable-x86.zip`. |
| `icon.ico` | App icon and favicon. |
| `manifest.webmanifest`, `sw.js`, `icon.png`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png` | PWA files: make the site installable as an app and allow offline loading of the page shell. |
| `supabase_setup.sql` | One-paste database + storage setup for the community library. |
| `requirements.txt` | flask, requests, yt-dlp, gunicorn. |
| `render.yaml` | Render Blueprint. |

## Notes

- Quality: "Best available", or a max height (the video never goes above the chosen height, so a 480p-only video downloads as 480p when you ask for 720p), or Audio only as M4A. Video is "H.264 + AAC" MP4. Playlists are ignored; only the first video is downloaded.
- A transient YouTube 403/429 is retried once automatically.
- The server downloads the whole merged file into a temp folder before sending it, and the browser buffers it in memory before saving. Fine for typical clips; very large or very long videos may hit the host's disk/memory or the 300 s gunicorn timeout.
- Clips are cut with yt-dlp's `download_ranges` + `force_keyframes_at_cuts`, so the cut is frame-accurate but re-encoding takes a little CPU; clips need ffmpeg.
- Downloading videos may violate a site's terms of service. Use it for content you have the right to download.
