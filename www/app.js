/* NEXORA on an Android phone. A window inside an app gives a page less than the phone's browser does: no sharing, no saved files, no printing,
   no voice. This gives them back, under the names the pages already use, and runs before the pages' own programs. */
(() => {
  const app = window.NexoraApp; if (!app || window.nexoraApp) return;
  const ears = new Map(), on = (kind, f) => { const all = ears.get(kind) ?? ears.set(kind, new Set()).get(kind); all.add(f); return () => all.delete(f); };
  const give = (of, name, value) => { try { Object.defineProperty(of, name, { value, configurable: true, writable: true }); } catch { of[name] = value; } };
  const letters = (blob) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result).slice(String(r.result).indexOf(",") + 1)); r.onerror = () => no(r.error); r.readAsDataURL(blob); });
  const keep = async (name, blob) => app.save(name || "nexora", blob.type || "", await letters(blob));
  const get = async (url, name) => { const r = await fetch(url); if (!r.ok) throw new Error(String(r.status)); const head = r.headers.get("content-disposition") ?? "", said = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(head)?.[1], plain = /filename="?([^";]+)/i.exec(head)?.[1]; await keep(name || (said ? decodeURIComponent(said) : plain) || new URL(url, location.href).pathname.split("/").pop(), await r.blob()); };
  window.nexoraApp = { on, state: () => JSON.parse(app.state()), told: (kind, detail) => { for (const f of [...(ears.get(kind) ?? [])]) f(detail); }, fetch: (url) => void get(url, "").catch(() => {}) };

  /* Files. A link that hands one over leads to the phone's own folders. */
  const mine = (a) => a.hasAttribute("download") && (/^(blob|data):/.test(a.href) || (!window.nexoraPage && a.origin === location.origin && a.pathname.startsWith("/api/"))), click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () { if (mine(this)) void get(this.href, this.download).catch(() => {}); else click.call(this); };
  addEventListener("click", (e) => { const a = e.target?.closest?.("a[download]"); if (a && mine(a)) { e.preventDefault(); void get(a.href, a.download).catch(() => {}); } }, true);
  give(navigator, "canShare", (d) => !!d && (!d.files || d.files.length > 0) && !!(d.files || d.text || d.url || d.title));
  give(navigator, "share", async (d) => { const files = []; for (const f of d.files ?? []) files.push([f.name || "nexora", f.type || "", await letters(f)]); app.share([d.title && d.title !== d.text ? d.title : "", d.text, d.url].filter(Boolean).join("\n"), JSON.stringify(files)); });
  give(navigator, "clipboard", { writeText: async (text) => app.copy(String(text)), readText: async () => { throw new DOMException("Not here", "NotAllowedError"); } });
  give(window, "print", () => app.print(document.title));

  /* The screen stays on while something watches. */
  let holds = 0; give(navigator, "wakeLock", { request: async () => { app.awake(++holds > 0); let held = true; const lock = new EventTarget(); lock.released = false; lock.release = async () => { if (!held) return; held = false; lock.released = true; holds--; if (!holds) app.awake(false); lock.dispatchEvent(new Event("release")); }; return lock; } });

  /* Reading aloud. */
  if (!("speechSynthesis" in window)) {
    let voices = null, no = 0; const said = new Map(), out = new EventTarget(), done = (id, kind) => { const u = said.get(id); if (!u) return; said.delete(id); u[`on${kind}`]?.({ type: kind, utterance: u, error: kind === "error" ? "interrupted" : undefined }); };
    window.SpeechSynthesisUtterance = class { constructor(text = "") { Object.assign(this, { text: String(text), lang: "", voice: null, rate: 1, pitch: 1, volume: 1, onend: null, onerror: null, onstart: null }); } };
    Object.assign(out, { getVoices: () => (voices ??= JSON.parse(app.voices()).map((v) => ({ ...v, voiceURI: v.name, localService: true, default: false }))), speak: (u) => { const id = `u${++no}`; said.set(id, u); app.say(id, u.text, u.voice?.lang || u.lang || document.documentElement.lang || "en", u.rate || 1); }, cancel: () => { app.hush(); for (const id of [...said.keys()]) done(id, "error"); }, pause: () => {}, resume: () => {} });
    Object.defineProperty(out, "speaking", { get: () => said.size > 0 }); give(window, "speechSynthesis", out);
    on("said", (id) => done(id, "end")); on("unsaid", (id) => done(id, "error")); on("voices", () => { voices = null; out.dispatchEvent(new Event("voiceschanged")); out.onvoiceschanged?.(); });
  }

  /* Writing down what is said. */
  if (!window.SpeechRecognition && !window.webkitSpeechRecognition && app.hears()) {
    let now = null; on("heard", (d) => { const l = now; if (!l) return; if (d.text !== undefined) { const r = [{ transcript: d.text, confidence: 1 }]; r.isFinal = !!d.whole; l.onresult?.({ results: [r], resultIndex: 0 }); } if (d.end !== undefined) { now = null; if (d.end) l.onerror?.({ error: d.end }); l.onend?.(); } });
    window.webkitSpeechRecognition = class { constructor() { Object.assign(this, { lang: "", interimResults: false, continuous: false, onresult: null, onend: null, onerror: null }); } start() { if (now) throw new DOMException("It listens already", "InvalidStateError"); now = this; app.listen(this.lang || document.documentElement.lang || "en"); } stop() { app.enough(); } abort() { app.enough(); } };
  }

  /* The language chosen once holds everywhere: in the app itself, and on the factory's computer. */
  try { const l = app.tongue(); if (l && !localStorage.getItem("nexora.language")) localStorage.setItem("nexora.language", l); } catch { /* then it speaks as the phone does */ }
  const tongue = () => { const l = document.documentElement.lang.slice(0, 2); if (l) app.language(l); }; new MutationObserver(tongue).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] }); addEventListener("DOMContentLoaded", tongue);
})();
