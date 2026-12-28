/* NEXORA inside this page. The interface asks its usual addresses; here the answers come from the platform
   running beside it, in this browser, instead of from a server. */
(() => {
  const real = window.fetch.bind(window), base = new URL("./", document.currentScript.src), waiting = new Map(), streams = new Map(), sockets = new Set(), listeners = new Set();
  const RELAY = "https://nexora-ai.s11901963.workers.dev"; // this site's own AI model: a public address, the keys stay on that server
  let count = 0, ready, failed; const up = new Promise((ok, no) => { ready = ok; failed = no; });
  up.catch(() => {});
  /* Who works on this page, and for which factory. Every factory has a room of its own here; the first one takes over what was done before anybody had signed in. */
  const HERE = "nexora.here", FRESH = "nexora.fresh";
  const read = () => { try { const x = JSON.parse(localStorage.getItem(HERE) ?? "null"); return { now: x?.now ?? null, here: Array.isArray(x?.here) ? x.here : [] }; } catch { return { now: null, here: [] }; } };
  let kept = read();
  const spare = () => (kept.here.some((f) => f.room === "") ? "roomguest" : "");
  const person = () => {
    if (kept.now === "guest") return { room: spare() }; const f = kept.here.find((x) => x.room === kept.now?.room), p = f?.people.find((x) => x.email === kept.now?.email);
    return p ? { room: f.room, email: p.email, job: p.job, factory: f.factory } : null;
  };
  const write = (x) => { kept = x; try { localStorage.setItem(HERE, JSON.stringify(x)); } catch { /* a private window: for as long as it is open */ } tell(); };
  const plain = (x) => x.normalize("NFKC").replace(/[\u064b-\u065f\u0640]/g, "").replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي").trim().replace(/\s+/g, " ").toLowerCase(); // one factory, however its name is spelt
  const engine = (window.nexoraPage = { stage: "download", share: 0, keep: false, error: "", watch: (f) => { listeners.add(f); return () => listeners.delete(f); }, reset: () => begin(room ?? spare()), save: () => worker?.postMessage({ kind: "save" }) });
  engine.who = person(); engine.here = () => kept.here;
  let room = null, entered = null, saved = null; // the room that is open, and whoever waits for a word from the platform
  const settled = () => new Promise((ok) => { if (!worker || engine.stage !== "ready") return ok(); saved = ok; worker.postMessage({ kind: "save" }); setTimeout(ok, 3000); });
  /* Somebody says who they are. What they need is opened: at once where it is this very room, and by loading the page again where it is another one. */
  engine.enter = async (who, fresh = () => {}) => { // `fresh`: what the page has read as somebody else is forgotten before it shows anything
    const known = who && kept.here.find((f) => plain(f.factory) === plain(who.factory)), next = who ? known?.room ?? (spare() === "" ? "" : `room${Date.now().toString(36)}`) : spare();
    if (who) {
      const mine = { email: who.email, job: who.job }, f = known ?? { factory: who.factory.trim(), room: next, people: [] }, people = [mine, ...f.people.filter((p) => p.email !== who.email)].slice(0, 12);
      write({ now: { room: next, email: who.email }, here: [{ ...f, people }, ...kept.here.filter((x) => x !== known)].slice(0, 30) });
    } else write({ ...kept, now: "guest" });
    if (room !== null && room !== next) { await settled(); location.reload(); return new Promise(() => {}); }
    const now = person(), shown = () => { fresh(); engine.who = now; tell(); };
    if (!worker) { shown(); engine.wake(); return; } const waits = room === null; room = next;
    if (waits) { worker.postMessage({ kind: "enter", who: now }); shown(); return; }
    await up; await new Promise((ok) => { entered = ok; worker.postMessage({ kind: "enter", who: now }); setTimeout(ok, 8000); }); shown();
  };
  /* A page that anybody may look at needs nobody's name. It is opened in the room of no factory, and nothing is remembered of it. */
  engine.visit = () => { if (engine.who || room !== null) return; if (!worker) { engine.wake(); } room = spare(); worker.postMessage({ kind: "enter", who: { room } }); };
  engine.leave = async () => { await settled(); write({ ...kept, now: null }); location.hash = "#/"; location.reload(); };
  /* Everything of this factory on this device goes, and nothing of another one. It is done before the platform opens again. */
  engine.erase = (which = room ?? "") => { try { sessionStorage.setItem(FRESH, `:${which}`); } catch { /* then it is done at once instead */ begin(which); return; } location.reload(); };
  /* And this is everything that was ever kept here, of every factory. */
  engine.clear = () => { write({ now: null, here: [] }); location.hash = "#/"; engine.erase("*"); };
  /* A person is taken off this device. With the last one of a factory goes all that is kept of it. */
  engine.forget = (which, email) => {
    const f = kept.here.find((x) => x.room === which); if (!f) return; const people = f.people.filter((p) => p.email !== email), now = kept.now?.room === which && kept.now?.email === email ? null : kept.now;
    write({ now, here: people.length ? kept.here.map((x) => (x === f ? { ...f, people } : x)) : kept.here.filter((x) => x !== f) }); if (!people.length) engine.erase(which);
  };
  const tell = () => listeners.forEach((f) => f());
  /* A host that shows this page inside its own frame may hand files over itself; elsewhere the browser saves them. */
  const host = Promise.resolve(window.claude?.use?.("downloads")).catch(() => null);
  engine.give = async (filename, blob) => {
    const saver = await host;
    if (saver) { try { await saver.save({ filename, data: blob }); return "saved"; } catch (e) { return e?.code === "declined" ? "declined" : e?.code === "rate_limited" ? "busy" : "unavailable"; } }
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 60000); return "saved";
  };
  /* The same host may lend this page its own model. It is asked only when the visitor asks for something that needs one. */
  engine.lent = false; engine.framed = !!window.claude?.use; // inside another program's frame, other services cannot be reached
  const lender = Promise.resolve(window.claude?.use?.("sample")).catch(() => null);
  const lend = async () => { const sample = await lender; if (!sample) return; engine.lent = true; worker.postMessage({ kind: "offer", name: "Claude" }); tell(); };
  const think = async ({ id, text }) => {
    let how = "ok", said = "";
    try { const sample = await lender; said = (await sample(text, { cache: false })).text; } catch (e) { how = "no"; said = String(e?.code ?? "unknown"); }
    worker.postMessage({ kind: "thought", id, how, text: said });
  };
  let worker, tries = 0;
  /* The start is tried again by itself while files are still arriving: what has been downloaded is kept by the browser, so the
     next try goes on from there. Only when that does not help either is the visitor told. */
  const trouble = (text) => {
    if (engine.stage === "download" && tries < 3) { tries++; setTimeout(() => begin(false), 1200 * tries); return; }
    engine.error = text; failed(new Error(text)); tell();
  };
  function begin(fresh) {
    worker?.terminate(); engine.error = "";
    let blob = null;
    try { worker = new Worker(new URL("worker.mjs", base), { type: "module" }); } catch { blob = URL.createObjectURL(new Blob([`import ${JSON.stringify(new URL("worker.mjs", base).href)};`], { type: "text/javascript" })); worker = new Worker(blob, { type: "module" }); }
    worker.onerror = (e) => trouble(e.message || "The engine could not be loaded.");
    worker.onmessage = ({ data }) => {
      if (data.kind === "answer") {
        const w = waiting.get(data.id), open = streams.get(data.id); waiting.delete(data.id); streams.delete(data.id);
        if (open) { try { if (data.body.length) open.enqueue(data.body); open.close(); } catch { /* nobody reads it any more */ } } else w?.(new Response([204, 304].includes(data.status) ? null : data.body, { status: data.status, headers: data.headers }));
      }
      else if (data.kind === "piece") { // an answer that is still being written: the page gets it as it grows
        if (!streams.has(data.id)) waiting.get(data.id)?.(new Response(new ReadableStream({ start: (c) => { streams.set(data.id, c); }, cancel: () => { streams.delete(data.id); worker.postMessage({ kind: "stop", id: data.id }); } }), { status: data.status, headers: data.headers }));
        try { streams.get(data.id)?.enqueue(data.body); } catch { /* nobody reads it any more */ }
      }
      else if (data.kind === "live") for (const s of sockets) s.onmessage?.({ data: data.text });
      else if (data.kind === "stage") { engine.stage = data.stage; engine.share = Math.max(engine.share, data.share); tell(); }
      else if (data.kind === "entered") { entered?.(); entered = null; }
      else if (data.kind === "saved") { saved?.(); saved = null; }
      else if (data.kind === "think") think(data);
      else if (data.kind === "ready") { engine.stage = "ready"; engine.share = 1; engine.keep = data.keep; ready(); tell(); lend(); }
      else if (data.kind === "failed") trouble(data.text);
    };
    engine.who = person(); room = engine.who ? engine.who.room : null;
    worker.postMessage({ kind: "start", practice: false, fresh, relay: engine.framed ? "" : RELAY, who: engine.who });
  }
  const ask = async (url, init = {}) => {
    await up;
    const headers = [...new Headers(init.headers ?? {}).entries()], body = init.body == null ? null : typeof init.body === "string" ? new TextEncoder().encode(init.body) : new Uint8Array(await new Response(init.body).arrayBuffer());
    return new Promise((ok, no) => {
      const id = ++count; waiting.set(id, ok);
      init.signal?.addEventListener("abort", () => { const open = streams.get(id), why = new DOMException("Stopped.", "AbortError"); worker.postMessage({ kind: "stop", id }); waiting.delete(id); streams.delete(id); try { open?.error(why); } catch { /* it has already ended */ } no(why); });
      worker.postMessage({ id, method: init.method ?? "GET", path: url.pathname + url.search, headers, body });
    });
  };
  const mine = (address) => { const url = new URL(typeof address === "string" ? address : address.url ?? address.href, location.href); return /^\/api\//.test(url.pathname) && (url.origin === location.origin || url.protocol === location.protocol) ? url : null; };
  window.fetch = (address, init) => { const url = mine(address); return url ? ask(url, init) : real(address, init); };

  class PageSocket { // what the interface expects of its live connection
    constructor() { this.readyState = 0; sockets.add(this); up.then(() => { this.readyState = 1; this.onopen?.({}); }, () => {}); }
    send() {} close() { this.readyState = 3; sockets.delete(this); }
  }
  const Real = window.WebSocket;
  window.WebSocket = new Proxy(Real, { construct: (target, args) => (String(args[0]).includes("/api/v1/live") ? new PageSocket() : new target(...args)) });
  addEventListener("pagehide", () => engine.save()); document.addEventListener("visibilitychange", () => { if (document.hidden) engine.save(); });
  /* Links to reports and tables open what the engine made. */
  addEventListener("click", async (e) => {
    const a = e.target.closest?.("a[href]"), url = a && mine(a.href); if (!url) return;
    e.preventDefault(); e.stopPropagation(); const answer = await ask(url), kind = answer.headers.get("content-type") ?? "text/plain", said = /filename="?([^";]+)/.exec(answer.headers.get("content-disposition") ?? "")?.[1];
    await engine.give(a.download || said || url.pathname.split("/").pop() || "nexora.txt", new Blob([await answer.arrayBuffer()], { type: kind }));
  }, true);
  /* The sticker of the example is scanned by phones that want nothing else here: they are spared the engine until they go on. So is whoever was sent one of the films. And so is the app on a phone, until somebody has said where it works. */
  engine.idle = /^#\/(m\/(example-|[^/~]+~)|questions(\/|$))/.test(location.hash) || (!!window.NexoraApp && /^#\/app\b/.test(location.hash)); engine.wake = () => { if (engine.idle) { engine.idle = false; begin(false); } };
  let fresh = false; try { const mark = sessionStorage.getItem(FRESH); if (mark?.startsWith(":")) fresh = mark.slice(1); sessionStorage.removeItem(FRESH); } catch { /* a private window */ }
  if (!engine.idle || fresh !== false) { engine.idle = false; begin(fresh); }

  /* Once it runs, its files are kept in this browser: the next visit opens at once, and even without a connection. */
  if ("serviceWorker" in navigator && !engine.framed && !window.NexoraApp && (location.protocol === "https:" || /^(localhost|127\.0\.0\.1)$/.test(location.hostname)))
    navigator.serviceWorker.register(new URL("../../sw.js", base)).then(() => up).then(() => navigator.serviceWorker.ready).then((r) => setTimeout(() => r.active?.postMessage("keep"), 5000)).catch(() => {});
})();
