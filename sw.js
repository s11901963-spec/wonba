/* Keeps NEXORA's files in this browser. Everything below assets, engine and code has a name that changes with its content,
   so a stored copy is always right. The page itself is asked for afresh, and shown from the store when there is no connection. */
const SHELF = "nexora-files", here = new URL("./", self.location).pathname, FIXED = /^(assets|engine|code|icons)\//;
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil((async () => { for (const k of await caches.keys()) if (k !== SHELF) await caches.delete(k); await self.clients.claim(); })()));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url); if (e.request.method !== "GET" || url.origin !== self.location.origin || !url.pathname.startsWith(here)) return;
  const name = url.pathname.slice(here.length);
  if (FIXED.test(name)) e.respondWith((async () => (await (await caches.open(SHELF)).match(url.pathname)) ?? fetch(e.request))());
  else if (e.request.mode === "navigate" && (name === "" || name === "index.html")) e.respondWith((async () => {
    const kept = await (await caches.open(SHELF)).match(here), asked = fetch(here, { cache: "no-cache" });
    if (!kept) return asked;
    const late = new Promise((ok) => setTimeout(() => ok(kept), 3500)); return Promise.race([asked.then((r) => (r.ok ? r : kept), () => kept), late]);
  })());
});
/* Stored only after NEXORA has started, all files first and the page last, so the page in the store always finds its files. */
self.addEventListener("message", (e) => { if (e.data === "keep") e.waitUntil(keep().catch(() => {})); });
async function keep() {
  const shelf = await caches.open(SHELF), list = await (await fetch(here + "files.json", { cache: "no-cache" })).json(), wanted = new Set(list.map((f) => here + f));
  for (const f of wanted) if (!(await shelf.match(f))) { const got = await fetch(f); if (!got.ok) return; await shelf.put(f, got); }
  const page = await fetch(here, { cache: "no-cache" }); if (page.ok) await shelf.put(here, page);
  for (const r of await shelf.keys()) { const p = new URL(r.url).pathname; if (p !== here && !wanted.has(p)) await shelf.delete(r); }
}
