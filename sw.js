// Direct Downloader service worker: keeps the page installable and available offline.
const CACHE = "dd-shell-v1";
const SHELL = ["./", "index.html", "i18n.js", "icon.ico", "icon.png", "icon-192.png", "icon-512.png",
               "apple-touch-icon.png", "manifest.webmanifest"];

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE)
            .then((cache) => cache.addAll(SHELL))
            .catch(() => {})
            .then(() => self.skipWaiting())
    );
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
            .then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    const req = event.request;
    if (req.method !== "GET") return;
    const url = new URL(req.url);
    if (url.origin !== self.location.origin) return;      // CDN and the backend API: not ours
    if (url.pathname.indexOf("/library") !== -1) return;  // community library: always live

    if (req.mode === "navigate") {
        // Network first so updates show up right away; the cached page when offline.
        event.respondWith(
            fetch(req)
                .then((resp) => {
                    const copy = resp.clone();
                    caches.open(CACHE).then((cache) => cache.put("index.html", copy)).catch(() => {});
                    return resp;
                })
                .catch(() => caches.match("index.html").then((hit) => hit || caches.match("./")))
        );
        return;
    }

    // Same-origin files (translations, icons, manifest): cache first, then network.
    event.respondWith(
        caches.match(req).then((hit) => hit || fetch(req).then((resp) => {
            if (resp && resp.ok) {
                const copy = resp.clone();
                caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
            }
            return resp;
        }))
    );
});
