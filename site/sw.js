// WONBA service worker: the app opens offline (its pages), but updates always win: pages and scripts are fetched from the
// network first and the saved copy is only the fallback. Server answers (/api/) are never cached.
const CACHE = "wonba-shell-v3";
const SHELL = ["app.html", "config.js", "wonba-app.js", "assets/shell.js", "assets/shell.css", "assets/app-theme.css", "assets/tokens.css", "assets/icons.js", "assets/icon-192.png", "assets/icon-512.png", "assets/icon.svg"];
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {})); self.skipWaiting(); });
self.addEventListener("activate", (e) => { e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin || u.pathname.includes("/api/")) return;
  e.respondWith(fetch(r).then((res) => { if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(r, copy)); } return res; }).catch(() => caches.match(r).then((m) => m || caches.match("app.html"))));
});
