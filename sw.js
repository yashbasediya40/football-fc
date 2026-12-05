// Football FC service worker.
// - Pages (any address, e.g. /premier-league/table/): network first; offline, the saved copy or the saved app.
// - App files and live data (ESPN APIs): network first; last saved copy when offline.
// - Crests, photos, fonts: cache first (they rarely change).
const CACHE = "footballfc-v5";
const SHELL = ["./", "manifest.webmanifest", "icons/icon.svg", "icons/crest.svg", "icons/crest-small.svg", "icons/icon-192.png", "icons/icon-512.png", "icons/maskable-512.png", "icons/apple-touch-icon.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

const put = (req, res) => { if (res && (res.ok || res.type === "opaque")) { const cp = res.clone(); caches.open(CACHE).then(c => c.put(req, cp)); } return res; };
const networkFirst = req => fetch(req).then(r => put(req, r)).catch(() => caches.match(req).then(r => r || Response.error()));
const cacheFirst = req => caches.match(req).then(hit => hit || fetch(req).then(r => put(req, r))).catch(() => Response.error());
// a page: fresh from the network; offline, that page if it was saved, otherwise the saved app shell (it works out the address itself)
const page = req => fetch(req).then(r => put(req, r)).catch(() => caches.match(req).then(r => r || caches.match("./")).then(r => r || Response.error()));

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const u = new URL(req.url);
  if (req.mode === "navigate") return e.respondWith(page(req));
  if (u.origin === self.location.origin) return e.respondWith(networkFirst(req));
  if (/\/apis\//.test(u.pathname)) return e.respondWith(networkFirst(req));
  e.respondWith(cacheFirst(req));
});
