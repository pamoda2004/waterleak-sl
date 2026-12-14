// Service worker: makes the app installable (PWA) and lets the pages open on a weak connection.
// Pages are cached; /api calls always go to the server.
const CACHE = "waterleak-v5";
const FILES = ["/", "/index.html", "/staff.html", "/style.css", "/translations.js", "/citizen.js", "/staff.js", "/manifest.json",
  "/icon-192.png", "/icon.svg", "/icons.svg", "/vendor/leaflet.js", "/vendor/leaflet.css", "/vendor/leaflet-heat.js", "/vendor/exifr-lite.umd.js"];

self.addEventListener("install", e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES))));
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")) return;
  // network first, cache as a fallback when offline
  e.respondWith(fetch(e.request).then(r => {
    const copy = r.clone();
    caches.open(CACHE).then(c => c.put(e.request, copy));
    return r;
  }).catch(() => caches.match(e.request)));
});
