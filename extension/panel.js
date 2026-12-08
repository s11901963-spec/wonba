const API = "https://wonba-api.s11901963.workers.dev";
const $ = (s) => document.querySelector(s);
const log = $("#log"); let busy = false, stopFlag = false; const history = [];
const say = (kind, text) => { const d = document.createElement("div"); d.className = "m " + (kind === "u" ? "u" : kind === "tool" ? "t" : kind === "ask" ? "ask" : ""); d.textContent = text; log.append(d); log.scrollTop = log.scrollHeight; return d; };
const tab = async () => { const [t] = await chrome.tabs.query({ active: true, lastFocusedWindow: true }); if (!t || !/^https?:/.test(t.url || "")) throw new Error("افتح صفحة موقع عادية (http/https) أولاً"); return t; };
const inPage = async (func, args = []) => { const t = await tab(); const [r] = await chrome.scripting.executeScript({ target: { tabId: t.id }, func, args }); return r.result; };
const loaded = (tabId) => new Promise((ok) => { const f = (id, i) => { if (id === tabId && i.status === "complete") { chrome.tabs.onUpdated.removeListener(f); ok(); } }; chrome.tabs.onUpdated.addListener(f); setTimeout(() => { chrome.tabs.onUpdated.removeListener(f); ok(); }, 20000); });

const deps = {
  stopped: () => stopFlag,
  say,
  async callModel(messages, tools) {
    const r = await fetch(API + "/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: "wonba-" + $("#lvl").value, messages, tools, max_tokens: 2000 }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j.error && j.error.message) || "خطأ " + r.status);
    return j.choices[0].message;
  },
  async risk(name, args) { const info = name === "page_click" ? await inPage(WONBA_PAGE.info, [args.ref]) : null; return wonbaRisk(name, args, info); },
  ask(text) { return new Promise((ok) => { const d = say("ask", "⚠ يحتاج موافقتك: " + text); for (const [label, v] of [["موافق", true], ["ارفض", false]]) { const b = document.createElement("button"); b.textContent = label; b.onclick = () => { d.querySelectorAll("button").forEach((x) => x.remove()); d.append(" — " + label); ok(v); }; d.append(" ", b); } }); },
  async run(name, args) {
    if (name === "page_read") return await inPage(WONBA_PAGE.collect);
    if (name === "page_click") { const r = await inPage(WONBA_PAGE.click, [args.ref]); await new Promise((s) => setTimeout(s, 800)); return r.ok ? { ok: true, page: await inPage(WONBA_PAGE.collect).catch(() => null) } : r; }
    if (name === "page_type") { const r = await inPage(WONBA_PAGE.type, [args.ref, String(args.text || ""), !!args.submit]); return r; }
    if (name === "page_scroll") return await inPage(WONBA_PAGE.scroll, [args.dir || "down"]);
    if (name === "page_open") { const t = await tab(); await chrome.tabs.update(t.id, { url: args.url }); await loaded(t.id); return await inPage(WONBA_PAGE.collect); }
    return { ok: false, error: "أداة غير معروفة" };
  },
};

$("#f").onsubmit = async (e) => {
  e.preventDefault(); const q = $("#q").value.trim(); if (!q || busy) return;
  busy = true; stopFlag = false; $("#q").value = ""; say("u", q); history.push({ role: "user", content: q });
  const w = say("", "…");
  try { const a = await wonbaAgent(history, deps); w.textContent = a || "تم."; } catch (err) { w.textContent = "✗ " + err.message; }
  busy = false;
};
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#f").requestSubmit(); } });
$("#stop").onclick = () => { stopFlag = true; };

document.querySelectorAll("#ex button").forEach((b) => { b.onclick = () => { $("#q").value = b.dataset.q; $("#q").focus(); }; });
