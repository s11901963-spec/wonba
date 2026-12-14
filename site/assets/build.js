/* WONBA Studio: build a website by talking. The model writes the files (whole files for a new build, small exact
   SEARCH/REPLACE edits for a change), the studio runs every page in a sandboxed frame, finds real errors (script errors,
   missing files, a page wider than a phone, buttons that throw) and sends them back for a fix by itself. Every change
   is a version (undo, redo, restore). Projects live in this browser (IndexedDB). Publishing: a WONBA link for the whole
   site, the user's own GitHub (the key stays in this browser and goes only to api.github.com), or a ZIP. */
(() => {
  "use strict";
  const API = (window.WONBA_API || "").replace(/\/+$/, "");
  const GH = (window.WONBA_GITHUB_API || "https://api.github.com").replace(/\/+$/, "");
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const ls = { get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
               set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const uid = () => Math.random().toString(36).slice(2, 9) + Date.now().toString(36).slice(-5);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const mobile = () => matchMedia("(max-width:900px)").matches;
  function toast(t, ms = 2800) { const b = $("#toast"); b.textContent = t; b.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { b.hidden = true; }, ms); }

  /* ---------------- the builder's instructions (the daily self-test reads this same list) ---------------- */
  const BASE = /*PROMPT*/[
    "You are WONBA Studio, an expert front-end engineer and product designer. You build and edit complete, working, beautiful websites and web apps from the user's words.",
    "",
    "REPLY FORMAT. Reply with these parts only, in this order, and nothing else:",
    "NAME: short-english-project-name   (only for a new project: lowercase letters, digits, dashes)",
    "PLAN:",
    "- 2 to 6 short lines in the user's language: what you build or change",
    "Then one block per file:",
    "=== FILE: path/name.ext ===",
    "the complete content of a new file, or of a file you rewrite completely",
    "=== END ===",
    "=== EDIT: path/name.ext ===",
    "<<<<<<< SEARCH",
    "exact lines copied from the current file, enough to be unique",
    "=======",
    "the new lines",
    ">>>>>>> REPLACE",
    "=== END ===",
    "=== DELETE: path/name.ext ===",
    "SUMMARY: one or two short sentences in the user's language about what you did.",
    "An EDIT block may hold several SEARCH/REPLACE pairs. SEARCH must match the current file exactly, character for character, including spaces and indentation.",
    "",
    "RULES",
    "- A new project: write every file in full with FILE blocks. A change: use EDIT for small changes and FILE when most of a file changes. Never repeat files that did not change.",
    "- A static site: HTML, CSS and plain JavaScript. index.html is the home page; shared styles in style.css and scripts in script.js; more pages (about.html, ...) share one navigation. Classic scripts only: no ES module imports between files, no npm, no build step.",
    "- Libraries only when they really help (charts, 3D, maps), from https://cdn.jsdelivr.net or https://cdnjs.cloudflare.com with a pinned version. Google Fonts are fine.",
    "- No images from other sites and no placeholder services (via.placeholder.com, placehold.co, picsum.photos and the like): use inline SVG, CSS gradients and shapes, or emoji. When an item (a product, a dish, a person) has no picture, draw one from its data: a CSS gradient or small inline SVG with an emoji or its first letter. No lorem ipsum: write real, fitting text. Sample data must look like sample data; never invent real phone numbers, addresses, prices of real companies or reviews presented as real.",
    "- Arabic content: <html lang=\"ar\" dir=\"rtl\">, right-to-left layout with logical properties (margin-inline-start, text-align:start), a family drawn for Arabic chosen for the character (IBM Plex Sans Arabic for precise and calm, Noto Sans Arabic for neutral, Readex Pro for warm and friendly), letter-spacing 0 on Arabic, line-height 1.6 to 1.8 for body text, one digit system, Arabic punctuation (، ؟).",
    "- Every page: <meta charset=\"utf-8\">, <meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">, a <title>, and a responsive layout that fits a 375px wide phone with no sideways scrolling (flex-wrap, grid with minmax, max-width:100%, no fixed widths wider than the screen).",
    "- Keep the code compact and complete: build repeated items (cards, menu rows, products) from a JavaScript array instead of repeating HTML, never repeat CSS rules, and finish every file you start.",
    "- Make it real and complete: every button, link, tab and form works; forms validate and show a clear result; things the user adds or changes are saved in localStorage when that makes sense; no placeholder links (#), no TODOs, no unfinished features.",
    "- Design (after unslop by Damir Sokolovsky, CC BY 4.0): first decide a direction from the product itself: who it is for, two concrete character words (never modern, clean, sleek or premium), and the world it belongs to (a cafe: warm wood and paper; a clinic: calm daylight). Quiet surfaces from one neutral ramp tinted slightly toward that world, three text colors (primary, secondary, muted) and ONE accent taken from the world, used rarely (the main button, the selection, one key figure). No purple-to-blue or other hue-to-hue gradients, no gradient text, no glows or colored shadows, no blurred color blobs, no emoji as icons or decoration (small inline SVG line icons, one size and stroke), no uppercase tracked labels; font weights 400 to 600; spacing on a 4px grid; radius 8 to 10 for controls and 12 to 16 for cards; hairline borders; one primary and at most one secondary action together. Put the richness in one or two moments that show the product (a drawn dish or product, a careful chart, the real result), and keep everything around them calm. Copy says what the thing does for whom: no greeting headlines, no exclamation marks, no hype words, short labels. Hover and focus states inside the palette; motion only to explain (no pulsing, floating or parallax).",
    "- JavaScript: run after the page has loaded (script at the end of body or DOMContentLoaded), check that elements exist before using them, handle empty input, and leave no errors in the console.",
    "- Never ask questions and never stop at a plan: choose sensible defaults and build it now.",
    "",
    "FULL-STACK APPS. Build one only when the request needs it: sign-in or accounts, data kept on a server and shared between users or seen by the owner (orders, bookings, posts, messages, stock), an admin dashboard, or roles. Otherwise build a static site.",
    "- Files: the pages, style.css and script.js as for a static site, plus server/schema.sql (SQLite CREATE TABLE statements), server/seed.sql (optional: a few rows that are clearly samples) and server/api.js. Nothing else under server/ except server/migrations/NNN_name.sql later.",
    "- server/api.js is not a module: api, the database and the helpers are given, so never define api, module.exports or require yourself. It calls api({ ... }) once with its routes: \"GET /api/products\": async ({ db, query }) => db.all(\"SELECT * FROM products WHERE name LIKE ?\", [\"%\" + (query.q || \"\") + \"%\"]). Signed in only: \"POST /api/orders\": { auth: true, handler: async ({ db, user, body, validate, error, reply }) => { ... } }. Admins only: { role: \"admin\", handler }. Paths may have :params (params.id). A handler returns a JSON value; reply(201, value) for another status; throw error(404, \"Not found\") or error(400, \"a clear message\") for an error the user should see.",
    "- The database: await db.all(sql, [values]) gives rows, db.get(sql, [values]) one row or null, db.run(sql, [values]) gives { changes, lastId }, db.tx(async (db) => { ... }) for writes that belong together. Always ? placeholders, never values pasted into SQL. validate(body, { name: \"string|required|max:80\", price: \"number|required|min:0\", qty: \"int|required|min:1\", email: \"email|required\", items: \"array|required|max:50\", status: \"string|in:pending,paid,shipped\" }) returns the clean values and answers 400 by itself when they are wrong.",
    "- No require, no import, no npm packages and no other server framework: the WONBA runtime gives everything above, the same in the studio and on a real Node.js server.",
    "- Accounts are built in: never create a users table, sessions or password code. users(id, email, name, role, created_at) exists; reference users(id) from your tables. POST /api/auth/register {email, password (8 characters or more), name}, POST /api/auth/login {email, password}, POST /api/auth/logout, GET /api/auth/me. The first account is the admin (role \"admin\"), later ones are \"customer\".",
    "- Pages load <script src=\"/wonba-api.js\"></script> before their own script and reach the server only through it, with absolute /api/... paths: await api.get(\"/api/products\"), api.post(path, body), api.put, api.patch, api.del; await auth.register({ email, password, name }), auth.login({ email, password }), auth.logout(), auth.me() (the signed-in user or null). A failed call throws an Error with .status and the server's message: show that message in the page. Forms are handled in JavaScript (preventDefault), never posted by the browser.",
    "- Links and redirects between pages use relative addresses (login.html, index.html, product.html?id=3), never addresses that start with /; only API calls use /api/....",
    "- Everything works end to end through the API and the database, nothing faked in the page: lists come from the server, forms save to it, the admin dashboard changes the real data, and a page that needs an account shows a sign-in form or a link to one. Prices and totals are computed on the server, never trusted from the page.",
    "- Payments: never fake a successful payment. Unless the user gave a payment provider, orders are saved with status \"pending payment\" and the page says that online payment is not connected yet.",
    "- A later change to a table that already exists: add server/migrations/NNN_name.sql with ALTER TABLE (schema.sql only adds new tables to a running app)."
  ]/*END*/;
  let LESSONS = [];
  fetch("learned.json", { cache: "no-cache" }).then((r) => (r.ok ? r.json() : null)).then((j) => {
    if (j && Array.isArray(j.lessons)) LESSONS = j.lessons.filter((s) => typeof s === "string" && s.trim()).slice(0, 30);
    if (j && Array.isArray(j.history) && j.history.length) showLearning(j);
  }).catch(() => {});
  /* the instructions a request needs, and no more (a shorter request is answered sooner and by more routes): a new build
     reads all of them; a fix skips the design part (it repairs, it does not restyle); a change or a fix in a site without a
     server skips the full-stack part unless its words are about accounts, saved orders, a server or a dashboard */
  const SERVERISH = /حساب|تسجيل|دخول|خادم|سيرفر|قاعدة|بيانات|طلب|حجز|منشور|رسال|تعليق|تقييم|مشارك|الجميع|الكل|زوار|زائر|مخزون|مدير|لوحة|صلاحي|مستخدم|عميل|عملاء|اشتراك|عضو|\b(?:log ?in|sign ?(?:in|up)|regist\w*|accounts?|server|database|backend|admin|dashboard|orders?|bookings?|users?|roles?|members?|comments?|reviews?|shared?|everyone|visitors?|api)\b/i;
  function system(kind, words) {
    const at = BASE.findIndex((l) => /^FULL-STACK APPS\./.test(l));
    let lines = BASE;
    if (kind !== "build" && at > 0 && !fullStack(P.files) && !SERVERISH.test(String(words || ""))) lines = lines.slice(0, at).filter((l, i, a) => l || i < a.length - 1);
    if (kind === "fix") lines = lines.filter((l) => !/^- Design \(/.test(l));
    return lines.join("\n") + (LESSONS.length ? "\n\nLESSONS LEARNED FROM DAILY SELF-TESTS (follow them):\n- " + LESSONS.join("\n- ") : "");
  }

  let PROBE = "";
  const SRV = window.WonbaServer || null;                 // a full-stack app's server, run in the studio (studio-server.js)
  const fullStack = (files) => !!SRV && SRV.isFullStack(files);
  const probeReady = Promise.all([fetch("assets/studio-probe.js").then((r) => (r.ok ? r.text() : "")).then((t) => { PROBE = t; }).catch(() => {}), SRV ? SRV.clientReady : null]);

  /* ---------------- projects in this browser ---------------- */
  const DB = (() => {
    let dbp = null, mem = null;
    const open = () => dbp || (dbp = new Promise((ok, no) => {
      try {
        const r = indexedDB.open("wonba-studio", 1);
        r.onupgradeneeded = () => { r.result.createObjectStore("projects", { keyPath: "id" }); };
        r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
      } catch (e) { no(e); }
    }));
    const tx = async (mode, fn) => {
      let db;
      try { db = await open(); } catch { mem = mem || new Map(); return null; }
      return new Promise((ok, no) => {
        const t = db.transaction("projects", mode), req = fn(t.objectStore("projects"));
        t.oncomplete = () => ok(req ? req.result : undefined); t.onerror = () => no(t.error); t.onabort = () => no(t.error);
      });
    };
    return {
      get: async (id) => { const r = await tx("readonly", (s) => s.get(id)); return mem ? mem.get(id) || null : r || null; },
      put: async (p) => { await tx("readwrite", (s) => s.put(p)); if (mem) mem.set(p.id, p); },
      del: async (id) => { await tx("readwrite", (s) => s.delete(id)); if (mem) mem.delete(id); },
      all: async () => { const r = await tx("readonly", (s) => s.getAll()); return mem ? [...mem.values()] : r || []; },
      get memoryOnly() { return !!mem; },
    };
  })();
  const blank = () => ({ id: uid(), name: "", created: Date.now(), updated: Date.now(), files: {}, thread: [], versions: [], cur: -1, level: "strong", ls: {}, pub: null, page: "index.html", db: null });
  let P = blank();
  let saveT = 0;
  const save = (now) => { clearTimeout(saveT); const go = () => { P.updated = Date.now(); DB.put(P).catch(() => toast("ما انحفظ المشروع: مساحة المتصفح ممتلئة؟")); ls.set("wonba.studio.last", P.id); }; if (now) go(); else saveT = setTimeout(go, 400); };

  /* ---------------- file paths ---------------- */
  const isLocal = (h) => !!h && !/^(https?:|mailto:|tel:|sms:|javascript:|data:|blob:|#|\/\/|about:)/i.test(h.trim());
  function norm(p) {
    const out = [];
    for (const part of String(p || "").replace(/\\/g, "/").replace(/^\.?\//, "").split("/")) {
      if (part === "" || part === ".") continue;
      if (part === "..") { if (!out.length) return null; out.pop(); } else out.push(part);
    }
    const s = out.join("/");
    return /^[\w.@-]+(\/[\w.@-]+)*$/.test(s) && s.length <= 120 ? s : null;
  }
  const order = (paths) => [...paths].sort((a, b) => {
    const r = (p) => (p === "index.html" ? 0 : /\.html?$/.test(p) ? 1 : /\.css$/.test(p) ? 2 : /\.js$/.test(p) ? 3 : 4);
    return r(a) - r(b) || a.localeCompare(b);
  });
  const lang = (p) => (/\.html?$/i.test(p) ? "html" : /\.css$/i.test(p) ? "css" : /\.(m?js|json)$/i.test(p) ? "js" : /\.svg$/i.test(p) ? "html" : "text");

  /* ---------------- reading the model's reply ---------------- */
  function stripFence(s) {
    const m = /^\s*```[\w+-]*[^\n]*\n([\s\S]*?)\n?```\s*$/.exec(s);
    return m ? m[1] : s;
  }
  function pairs(body) {
    const out = [], rx = /<{5,9}[ \t]*SEARCH[^\n]*\n([\s\S]*?)\n?={5,9}[ \t]*\n([\s\S]*?)\n?>{5,9}[ \t]*REPLACE[^\n]*/g;
    let m;
    while ((m = rx.exec(body))) out.push({ search: m[1], replace: m[2] });
    return out;
  }
  function parseReply(text, finish) {
    const res = { name: "", plan: [], summary: "", files: [], edits: [], deletes: [], cut: [] };
    text = String(text || "").replace(/\r\n/g, "\n").replace(/<think>[\s\S]*?<\/think>/g, "");
    const H = /^[ \t]*(?:={2,}|#{1,4}|\*\*)[ \t]*(FILE|EDIT|DELETE)[ \t]*:?[ \t]*`?([\w./@-]+?)`?[ \t]*(?:={2,}|\*\*)?[ \t]*$/gm;
    const heads = [];
    let m;
    while ((m = H.exec(text))) heads.push({ kind: m[1], raw: m[2].trim().replace(/^[`"']|[`"']$/g, ""), at: m.index, body: H.lastIndex + 1 });
    const kept = [];
    let outside = heads.length ? text.slice(0, heads[0].at) : text;
    heads.forEach((h, i) => {
      const path = norm(h.raw);
      const stop = i + 1 < heads.length ? heads[i + 1].at : text.length;
      const seg = text.slice(Math.min(h.body, stop), stop);
      const end = /^[ \t]*={2,}[ \t]*END(?:[ \t]+(?:FILE|EDIT))?[ \t]*={2,}[ \t]*$/m.exec(seg);
      let body = end ? seg.slice(0, end.index) : seg;
      if (end) outside += seg.slice(end.index + end[0].length);
      else if (i === heads.length - 1) {
        const sm = /^[ \t]*SUMMARY:/m.exec(body);                // a last block without END: the summary is not part of it
        if (sm) { outside += body.slice(sm.index); body = body.slice(0, sm.index); }
        if (finish === "length") res.cut.push(path);
      }
      body = body.replace(/\n$/, "");
      if (!path) return;
      if (h.kind === "DELETE") { res.deletes.push(path); return; }
      if (h.kind === "FILE") kept.push({ path, content: stripFence(body) });
      else { const ps = pairs(body); if (ps.length) res.edits.push({ path, pairs: ps }); else if (body.trim()) res.cut.push(path); }
    });
    res.files = kept;
    if (!heads.length) {                                         // no blocks: whole files given as fenced code instead
      const fence = /(?:^|\n)(?:[#*\s`]*([\w./-]+\.(?:html?|css|js|json|svg))[`*:\s]*\n)?```([\w-]*)[^\n]*\n([\s\S]*?)\n```/g;
      const byLang = { html: "index.html", css: "style.css", js: "script.js", javascript: "script.js" };
      while ((m = fence.exec(text))) {
        const p = norm(m[1] || byLang[(m[2] || "").toLowerCase()] || "");
        if (p && !res.files.some((f) => f.path === p)) res.files.push({ path: p, content: m[3] });
      }
    }
    const nm = /^[ \t]*NAME:[ \t]*([A-Za-z0-9][\w.-]{1,59})/m.exec(outside); if (nm) res.name = nm[1].toLowerCase();
    const pl = /^[ \t]*PLAN:[ \t]*\n((?:[ \t]*(?:[-•*]|\d+[.)])[^\n]*\n?)+)/m.exec(outside);
    if (pl) res.plan = pl[1].split("\n").map((l) => l.replace(/^[ \t]*(?:[-•*]|\d+[.)])[ \t]*/, "").trim()).filter(Boolean).slice(0, 8);
    const sm = /^[ \t]*SUMMARY:[ \t]*([\s\S]+?)\s*$/m.exec(outside); if (sm) res.summary = sm[1].trim().split("\n").slice(0, 3).join(" ").slice(0, 400);
    return res;
  }
  function replaceOnce(content, search, replace) {
    if (search && content.includes(search)) { const i = content.indexOf(search); return content.slice(0, i) + replace + content.slice(i + search.length); }
    const cl = content.split("\n"), sl = search.split("\n");
    while (sl.length && !sl[0].trim()) sl.shift();
    while (sl.length && !sl[sl.length - 1].trim()) sl.pop();
    if (!sl.length) return null;
    const key = (x) => x.replace(/\s+/g, " ").trim(), sk = sl.map(key);
    const put = (i) => {
      const have = (cl[i].match(/^\s*/) || [""])[0], had = (sl[0].match(/^\s*/) || [""])[0];
      const rep = replace.split("\n").map((l) => (l.startsWith(had) ? have + l.slice(had.length) : l));
      return [...cl.slice(0, i), ...(replace === "" ? [] : rep), ...cl.slice(i + sl.length)].join("\n");
    };
    outer: for (let i = 0; i + sl.length <= cl.length; i++) {           // the same lines, spaces aside
      for (let j = 0; j < sl.length; j++) if (key(cl[i + j]) !== sk[j]) continue outer;
      return put(i);
    }
    if (sl.length >= 3) {                                                  // nearly the same: 3 in 4 lines, same first and last, one place only
      let best = -1, top = 0, ties = 0;
      for (let i = 0; i + sl.length <= cl.length; i++) {
        let same = 0;
        for (let j = 0; j < sl.length; j++) if (key(cl[i + j]) === sk[j]) same++;
        const sc = same / sl.length;
        if (sc > top) { top = sc; best = i; ties = 0; } else if (sc === top && sc > 0) ties++;
      }
      if (best >= 0 && top >= 0.75 && !ties && key(cl[best]) === sk[0] && key(cl[best + sl.length - 1]) === sk[sl.length - 1]) return put(best);
    }
    return null;
  }
  function apply(files, res) {
    const next = { ...files }, changed = [], failed = [];
    const mark = (p, k) => { const o = changed.find((c) => c.p === p); if (o) o.k = o.k === "new" ? "new" : k; else changed.push({ p, k }); };
    for (const f of res.files) {
      if (res.cut.includes(f.path) || f.content.length > 400_000) continue;
      const had = next[f.path] != null; next[f.path] = f.content; mark(f.path, had ? "edit" : "new");
    }
    for (const e of res.edits) {
      if (next[e.path] == null) { failed.push(e.path); continue; }
      let c = next[e.path], ok = true;
      for (const pr of e.pairs) { const r = replaceOnce(c, pr.search, pr.replace); if (r == null) { ok = false; break; } c = r; }
      if (ok) { next[e.path] = c; mark(e.path, "edit"); } else failed.push(e.path);
    }
    for (const d of res.deletes) if (next[d] != null && d !== "index.html") { delete next[d]; mark(d, "del"); }
    return { next, changed, failed: [...new Set(failed)] };
  }

  /* ---------------- where the time goes: each model call and each check, in seconds (read by the live check) ---------------- */
  const TL = [], T0 = performance.now();
  const sec = (ms) => Math.round(ms / 100) / 10;
  const tl = (k, t0, extra) => { TL.push({ k, at: sec(t0 - T0), s: sec(performance.now() - t0), ...extra }); if (TL.length > 300) TL.shift(); };
  const chars = (msgs) => msgs.reduce((n, m) => n + String(m.content || "").length, 0);

  /* ---------------- talking to WONBA's models (the level, never the model, is chosen here) ---------------- */
  const TOKENS = { fast: 8000, medium: 12000, strong: 16000, max: 16000 };
  async function callModel(messages, level, signal, maxTokens) {
    if (!API) throw new Error("خادم WONBA غير متصل؛ البناء يعمل بعد تفعيله.");
    const headers = { "Content-Type": "application/json" };
    const s = ls.get("wonba.session"); if (s) headers.Authorization = "Bearer " + s;
    const own = ls.get("wonba.ownerKey"); if (own) headers["x-owner-key"] = own;
    const t0 = performance.now();
    for (let tries = 0; ; tries++) {
      let r;
      try {
        r = await fetch(API + "/api/chat", { method: "POST", headers, signal,
          body: JSON.stringify({ model: "wonba-" + level, messages, max_tokens: maxTokens || TOKENS[level] || 12000, search: false, long: true }) });
      } catch (e) {
        if (e.name === "AbortError") throw e;
        if (tries < 1) { await sleep(2000); continue; }
        throw new Error("تعذّر الاتصال بالخادم. تحقق من الإنترنت.");
      }
      const j = await r.json().catch(() => ({}));
      if (r.ok) {
        const ch = (j.choices || [])[0] || {}, text = String((ch.message && ch.message.content) || "");
        tl("model", t0, { level, sent: chars(messages), got: text.length, finish: ch.finish_reason || "", route: r.headers.get("x-wonba-route") || "" });
        return { text, finish: ch.finish_reason || "" };
      }
      const msg = (j.error && (j.error.message || j.error)) || "خطأ " + r.status;
      if (r.status === 429 && /اليومي|حساب/.test(msg)) throw Object.assign(new Error(msg), { quota: true });
      if (tries < 1 && [429, 502, 503, 504].includes(r.status)) { await sleep(3000); continue; }
      throw new Error(msg);
    }
  }
  let lvNow = "strong";                       // the level of the running build (ماكس falls back to قوي once when busy)
  async function callLevel(msgs) {
    try { return await callModel(msgs, lvNow, ctrl.signal); }
    catch (e) {
      if (lvNow !== "max" || e.name === "AbortError" || e.quota) throw e;
      lvNow = "strong";
      note("مستوى «ماكس» مشغول الآن، أكملت بمستوى «قوي».");
      return callModel(msgs, lvNow, ctrl.signal);
    }
  }
  function dump(files, budget = 90_000) {
    let out = "", used = 0;
    const skipped = [];
    for (const p of order(Object.keys(files))) {
      const c = files[p];
      if (used + c.length > budget) { skipped.push(p); continue; }
      out += `=== FILE: ${p} ===\n${c}\n=== END ===\n`; used += c.length;
    }
    return out + (skipped.length ? `(not shown, too large: ${skipped.join(", ")})\n` : "");
  }
  function recent(n = 10) {
    const lines = [];
    for (const t of P.thread.slice(-16)) {
      if (t.r === "u") lines.push("User: " + t.t.slice(0, 300));
      else if (t.r === "a" && t.sum) lines.push("You: " + t.sum.slice(0, 300));
    }
    return lines.slice(-n).join("\n");
  }
  /* a change reads the files it needs in full and the rest as an outline: a smaller request is answered faster and by more
     routes; when the model needs an outlined file it says NEED and gets everything */
  const BEHAVIOR = /(ضغط|سلة|السلة|احسب|حساب|فلتر|تصفية|بحث|ابحث|حفظ|يحفظ|تخزين|لعبة|اللعبة|نقاط|مؤقت|عداد|تفاعل|يشتغل|خطأ|خلل|صلح|أصلح|اصلح|إصلاح|بيانات|منتج|مشروب|عنصر|عناصر|قائمة|القائمة|نموذج|تحقق|إرسال|ارسال|واتساب|حركة|يتحرك|ليلي|داكن|click|cart|filter|search|save|storage|game|score|timer|bug|error|fix|data|form|valid|menu|dark|item)/iu;
  const STOP = new Set(["هذا", "هذه", "الى", "إلى", "على", "عشان", "ابغى", "أبغى", "ابي", "أبي", "خلي", "خله", "اجعل", "سوي", "يكون", "تكون", "شوي", "مره", "مرة", "the", "and", "with", "make", "add", "change", "this", "that"]);
  const words = (t) => [...new Set(String(t).toLowerCase().match(/[\p{L}\p{N}_-]{3,}/gu) || [])].filter((w) => !STOP.has(w)).slice(0, 40);
  function outline(path, c) {
    if (/\.html?$/i.test(path)) {
      const d = new DOMParser().parseFromString(c, "text/html");
      const heads = [...d.querySelectorAll("h1,h2,h3")].slice(0, 12).map((h) => h.tagName.toLowerCase() + ": " + h.textContent.trim().slice(0, 60));
      return `title: ${d.title}\n${heads.join("\n")}\nids: ${[...d.querySelectorAll("[id]")].slice(0, 40).map((n) => "#" + n.id).join(" ")}`;
    }
    if (path === "server/api.js") return "routes: " + (c.match(/["'`](?:GET|POST|PUT|PATCH|DELETE)\s+\/[^"'`]*["'`]/g) || []).map((x) => x.slice(1, -1)).join(", ");
    if (/\.sql$/i.test(path)) return (c.match(/CREATE\s+TABLE[^(]*\(/gi) || []).map((x) => x.replace(/\s+/g, " ").replace(/\($/, "").trim()).join("\n") || `(${c.split("\n").length} lines)`;
    if (/\.js$/i.test(path)) return (c.match(/^\s*(?:async\s+)?function\s+[\w$]+|^\s*(?:const|let|var)\s+[\w$]+\s*=/gm) || []).slice(0, 60).map((x) => x.trim()).join("\n");
    if (/\.css$/i.test(path)) return (c.match(/^[^{}@\n][^{}\n]{0,80}(?=\s*\{)/gm) || []).slice(0, 60).map((x) => x.trim()).join(", ");
    return `(${c.split("\n").length} lines)`;
  }
  function focusFiles(request, pick) {
    const paths = Object.keys(P.files), total = paths.reduce((n, p) => n + P.files[p].length, 0);
    if (total <= 24_000 || paths.length <= 1) return null;
    const want = new Set(), page = (pick && pick.page) || P.page || "index.html";
    if (P.files[page] != null) want.add(page);
    if (!pick && P.files["index.html"] != null) want.add("index.html");
    for (const p of paths) if (/\.css$/i.test(p)) want.add(p);
    const behave = BEHAVIOR.test(request), ws = words(request + " " + (pick ? `${pick.text} ${pick.sel}` : ""));
    for (const p of paths) {
      if (want.has(p)) continue;
      const low = P.files[p].toLowerCase();
      if ((/\.js$/i.test(p) && behave) || ws.filter((w) => low.includes(w)).length >= 2 || request.toLowerCase().includes(p.toLowerCase())) want.add(p);
    }
    if (want.has("server/api.js")) for (const p of paths) if (/^server\/.*\.sql$/i.test(p)) want.add(p);   // the routes need their tables
    return want.size >= paths.length ? null : order([...want]);
  }
  /* a fix reads the files its problems name, the scripts for script errors, the server for server errors and the styles
     only for problems of layout; the rest as an outline (it asks with NEED when it must edit one of them) */
  function fixFocus(list) {
    const paths = Object.keys(P.files), total = paths.reduce((n, p) => n + P.files[p].length, 0);
    if (total <= 16_000 || paths.length <= 1) return null;
    const text = list.map((i) => i.en).join("\n"), want = new Set();
    for (const p of paths) if (text.includes(p)) want.add(p);
    if (/wider than|sideways|braces|\.css|style|layout|overflow/i.test(text)) for (const p of paths) if (/\.css$/i.test(p)) want.add(p);
    if (/JavaScript|Promise|console|syntax error|did not finish loading|empty page/i.test(text)) for (const p of paths) if (/\.js$/i.test(p) && !p.startsWith("server/")) want.add(p);
    if (/server|route|\/api\//i.test(text)) for (const p of paths) if (p.startsWith("server/")) want.add(p);
    if (!want.size && P.files["index.html"] != null) want.add("index.html");
    return want.size >= paths.length ? null : order([...want]);
  }
  /* NEED: a, b — the project's files it named, added to those it already has in full (a new file needs no NEED);
     null when it named none of them or the list covers the whole project: then it gets everything */
  function needMore(msgs, text) {
    const line = (/^\s*NEED:\s*(.+)$/m.exec(text) || [])[1] || "";
    const asked = line.split(/[,،\s]+/).map((x) => norm(x.replace(/[`"'*()[\]]/g, ""))).filter((p) => p && P.files[p] != null && !msgs.focus.includes(p));
    const all = order([...new Set([...msgs.focus, ...asked])]);
    return asked.length && all.length < Object.keys(P.files).length ? all : null;
  }
  /* the user's language for PLAN and SUMMARY: a change asked in Arabic is answered in Arabic, a fix in the project's */
  const arabic = (t) => /[\u0600-\u06FF]/.test(String(t || ""));
  function langLine(request) {
    const u = /^Fix these problems/.test(request) ? [...P.thread].reverse().find((t) => t.r === "u") : null;   // a fix: the user's last words
    return arabic(request) || (u && arabic(u.t)) ? "Write PLAN and SUMMARY in Arabic, the user's language." : "";
  }
  function messagesFor(request, pick, extra, full, want) {
    const has = Object.keys(P.files).length > 0, fix = /^Fix these problems/.test(request), h = recent(fix ? 4 : 10);
    const focus = has && !full ? (want !== undefined ? want : focusFiles(request, pick)) : null;
    let u = "";
    if (h) u += "EARLIER IN THIS PROJECT:\n" + h + "\n\n";
    if (has && !focus) u += `CURRENT PROJECT FILES (${Object.keys(P.files).length}):\n${dump(P.files)}\n`;
    if (focus) {
      u += `CURRENT PROJECT FILES (${Object.keys(P.files).length}: ${focus.length} in full, the others as an outline):\n${dump(Object.fromEntries(focus.map((p) => [p, P.files[p]])))}`;
      for (const p of order(Object.keys(P.files)).filter((x) => !focus.includes(x))) u += `=== OUTLINE ONLY: ${p} ===\n${outline(p, P.files[p])}\n=== END ===\n`;
      u += "If your change must EDIT a file that is shown only as an outline, reply with exactly one line, NEED: file1, file2, and nothing else. A file you create is new: write it with a FILE block, no NEED.\n\n";
    }
    if (pick) u += `THE USER SELECTED THIS ELEMENT IN THE PREVIEW (page ${pick.page}): selector \`${pick.sel}\`\n${pick.html}\nApply the request to this element and only what it needs.\n\n`;
    u += (has ? "CHANGE REQUEST: " : "BUILD REQUEST: ") + request;
    if (extra) u += "\n\n" + extra;
    const lang = langLine(request);
    if (lang) u += "\n\n" + lang;
    const m = [{ role: "system", content: system(!has ? "build" : fix ? "fix" : "change", request + " " + (extra || "")) }, { role: "user", content: u }];
    m.focus = focus;
    return m;
  }

  /* ---------------- pages for the preview (the project's own css/js/svg put inside, the probe first) ---------------- */
  function pageHtml(files, page, cfg, probe = true) {
    let html = files[page];
    if (html == null) html = `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><title>غير موجودة</title><body style="font:16px system-ui;text-align:center;padding:20vh 20px;color:#555">الصفحة غير موجودة: ${esc(page)}</body></html>`;
    const dir = page.includes("/") ? page.replace(/[^/]+$/, "") : "";
    const full = fullStack(files);
    if (full) cfg = { ...cfg, server: true };
    const assets = {};
    for (const [p, c] of Object.entries(files)) if (/\.(json|txt|csv|md|svg)$/i.test(p) && !p.startsWith("server/") && c.length < 200_000) assets[p] = c;
    if (Object.keys(assets).length) cfg = { ...cfg, assets };
    const get = (ref) => {
      const r = String(ref).split(/[?#]/)[0], p = norm(r.startsWith("/") ? r : dir + r);
      if (p === "wonba-api.js" && full && files[p] == null) return SRV.client || null;   // the app's client helper, from the runtime
      return p != null && files[p] != null ? files[p] : null;
    };
    html = html.replace(/<link\b[^>]*>/gi, (all) => {
      const href = (/\bhref\s*=\s*["']([^"']+)["']/i.exec(all) || [])[1];
      if (!href || !/stylesheet/i.test(all) || !isLocal(href)) return all;
      const c = get(href); return c == null ? all : `<style data-src="${esc(href)}">\n${c}\n</style>`;
    });
    const later = [];
    html = html.replace(/<script\b([^>]*?)\bsrc\s*=\s*["']([^"']+)["']([^>]*)>\s*<\/script>/gi, (all, a, src, b) => {
      if (!isLocal(src)) return all;
      const c = get(src); if (c == null) return all;
      const attrs = (a + b).replace(/\s(defer|async)\b(=["'][^"']*["'])?/gi, "");
      const tag = `<script${attrs} data-src="${esc(src)}">\n${c.replace(/<\/script/gi, "<\\/script")}\n</script>`;
      if (/\s(defer|async)\b/i.test(a + b)) { later.push(tag); return ""; }   // runs after the page is parsed, as defer would
      return tag;
    });
    if (later.length) html = /<\/body>/i.test(html) ? html.replace(/<\/body>(?![\s\S]*<\/body>)/i, (m) => later.join("\n") + m) : html + later.join("\n");
    html = html.replace(/(<(?:img|source|image|use)\b[^>]*?\b(?:src|href|xlink:href)\s*=\s*["'])([^"'#]+\.svg)(["'#])/gi, (all, a, src, b) => {
      if (!isLocal(src)) return all;
      const c = get(src); return c == null ? all : a + "data:image/svg+xml;charset=utf-8," + encodeURIComponent(c) + b;
    });
    if (!probe) return html;
    cfg = { page, ...cfg };
    // the page's address as the app would have it on a real server: reads (location.search, .href, .origin, .pathname)
    // and moves (location.href = ..., location.replace(...)) go through __wonbaLoc, which the probe gives the page
    const LOC = (code) => code
      .replace(/(?<![\w$.])(?:(?:window|self|document)\.)?location(?:\.href)?\s*=(?!=)/g, (m) => (/^(?:var|let|const)\b/.test(m) ? m : "__wonbaLoc.href ="))
      .replace(/(?<![\w$])(?:(?:window|self|document)\.)?location\.(assign|replace|reload)\s*\(/g, (m, k) => `__wonbaLoc.${k}(`)
      .replace(/(?<![\w$])(?:(?:window|self|document)\.)?location\.(search|origin|pathname|host|hostname|protocol|port|href)\b/g, (m, k) => "__wonbaLoc." + k);
    // every script that runs inside the page, its own and the project's files put inside above (data-src is not a src)
    html = html.replace(/(<script\b(?![^>]*\ssrc\s*=)[^>]*>)([\s\S]*?)(<\/script>)/gi, (all, open, code, close) =>
      (/\btype\s*=\s*["']?(?!module\b|text\/javascript\b|application\/javascript\b)[\w/+-]+/i.test(open) ? all : open + LOC(code) + close));
    html = html.replace(/(\son[a-z]+\s*=\s*)("([^"]*)"|'([^']*)')/gi, (all, a, q, d, sq) => (d != null ? a + '"' + LOC(d) + '"' : a + "'" + LOC(sq) + "'"));
    const inj = `<script>window.__WONBA_CFG=${JSON.stringify(cfg).replace(/</g, "\\u003c")};\n${(PROBE || "").replace(/<\/script/gi, "<\\/script")}\n</script>`;
    if (/<head\b[^>]*>/i.test(html)) return html.replace(/<head\b[^>]*>/i, (m) => m + inj);
    if (/<html\b[^>]*>/i.test(html)) return html.replace(/<html\b[^>]*>/i, (m) => m + "<head>" + inj + "</head>");
    return inj + html;
  }

  /* ---------------- the doctor: checks that need no browser, then every page run for real ---------------- */
  function syntax(code, where, out) {
    try { new Function(code); } catch (e) {     // compiles only, runs nothing
      if (e instanceof SyntaxError) out.push({ lvl: "e", ar: `خطأ صياغة في ${where}: ${e.message}`, en: `JavaScript syntax error in ${where}: ${e.message}` });
    }
  }
  function staticCheck(files) {
    const out = [], paths = Object.keys(files);
    if (!files["index.html"]) out.push({ lvl: "e", ar: "لا توجد الصفحة الرئيسية index.html", en: "index.html (the home page) is missing" });
    for (const p of paths.filter((x) => /\.html?$/i.test(x))) {
      const doc = new DOMParser().parseFromString(files[p], "text/html");
      const dir = p.includes("/") ? p.replace(/[^/]+$/, "") : "";
      const missing = new Set();
      for (const n of doc.querySelectorAll("link[href],script[src],img[src],source[src],video[src],audio[src],a[href],iframe[src]")) {
        const ref = n.getAttribute("href") || n.getAttribute("src") || "";
        if (!isLocal(ref) || (n.tagName === "LINK" && !/stylesheet/i.test(n.getAttribute("rel") || ""))) continue;
        const t = norm(ref.startsWith("/") ? ref.split(/[?#]/)[0] : dir + ref.split(/[?#]/)[0]);
        if (t === "wonba-api.js" && files[t] == null) {
          if (!fullStack(files) && !missing.has(t)) { missing.add(t); out.push({ lvl: "e", ar: `${p} يستخدم /wonba-api.js لكن المشروع بدون خادم`, en: `${p} loads /wonba-api.js, but this project has no server (server/api.js). Build it as a full-stack app or remove it` }); }
          continue;
        }
        if (t && files[t] == null && !missing.has(t)) {
          missing.add(t);
          out.push({ lvl: "e", ar: `ملف مفقود: ${t} (مذكور في ${p})`, en: `${p} references "${ref}" but the file ${t} does not exist: create it or fix the reference` });
        }
      }
      if (!doc.querySelector("meta[name=viewport]")) out.push({ lvl: "w", fix: true, ar: `${p}: بدون meta viewport (يخرب على الجوال)`, en: `${p} has no <meta name="viewport" content="width=device-width,initial-scale=1">` });
      if (!(doc.title || "").trim()) out.push({ lvl: "w", fix: true, ar: `${p}: بدون عنوان <title>`, en: `${p} has no <title>` });
      const text = doc.body ? doc.body.textContent : "";
      const dirAttr = (doc.documentElement.getAttribute("dir") || "") + (doc.body ? doc.body.getAttribute("dir") || "" : "");
      if (/[\u0600-\u06FF]{3}/.test(text) && !/rtl/i.test(dirAttr)) out.push({ lvl: "w", fix: true, ar: `${p}: نص عربي بدون dir="rtl"`, en: `${p} has Arabic text but no dir="rtl" on <html>` });
      for (const s of doc.querySelectorAll("script:not([src])")) {
        const t = (s.getAttribute("type") || "").toLowerCase();
        if (!t || /javascript|ecmascript/.test(t)) syntax(s.textContent, `${p} (سكربت داخلي)`, out);
      }
    }
    for (const p of paths.filter((x) => /\.js$/i.test(x))) if (!/^\s*(import|export)\s/m.test(files[p])) syntax(files[p], p, out);
    const ABS = /(?:\bhref\s*=\s*|\blocation(?:\.href)?\s*=\s*|\blocation\.(?:assign|replace)\(\s*|\bwindow\.open\(\s*)(["'`])(\/(?!\/|api\/|wonba-api\.js)[^"'`]*)\1/;
    for (const p of paths.filter((x) => /\.(html?|js)$/i.test(x) && !x.startsWith("server/"))) {
      const m = ABS.exec(files[p]);
      if (m) out.push({ lvl: "w", fix: true, ar: `${p}: رابط يبدأ بـ / (${m[2]})`, en: `${p} links or redirects to "${m[2]}", an address that starts with "/": use relative addresses between pages (${m[2] === "/" ? "index.html" : m[2].replace(/^\/+/, "")}) everywhere, so the pages work on a WONBA link and in a sub-folder; only API calls use /api/...` });
    }
    const PH = /\b(?:https?:)?\/\/(via\.placeholder\.com|placehold\.(?:co|it)|picsum\.photos|dummyimage\.com|placekitten\.com|loremflickr\.com|source\.unsplash\.com|fakeimg\.pl)\b/i;
    for (const p of paths.filter((x) => /\.(html?|js|css)$/i.test(x))) {
      const m = PH.exec(files[p]);
      if (m) out.push({ lvl: "w", fix: true, ar: `${p}: صور من خدمة خارجية (${m[1]}) تظهر «No Image»`, en: `${p} uses pictures from ${m[1]} (a placeholder service): remove every such URL and draw the pictures instead, from each item's data: a CSS gradient or small inline SVG with an emoji or the first letter of its name` });
    }
    for (const p of paths.filter((x) => /\.css$/i.test(x))) {
      const c = files[p].replace(/\/\*[\s\S]*?\*\//g, "").replace(/"[^"\n]*"|'[^'\n]*'/g, "");
      if ((c.match(/{/g) || []).length !== (c.match(/}/g) || []).length) out.push({ lvl: "w", fix: true, ar: `${p}: أقواس { } غير متوازنة`, en: `${p} has unbalanced { } braces` });
    }
    return out;
  }
  /* ---------------- full-stack: what the pages ask of the server, and the server itself, end to end ---------------- */
  const routeRx = (path) => new RegExp("^" + path.split("/").map((x) => (x.startsWith(":") ? "[^/]+" : x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))).join("/") + "/?$");
  function apiCalls(files) {
    const out = [], seen = new Set();
    const M = { get: "GET", post: "POST", put: "PUT", patch: "PATCH", del: "DELETE" };
    for (const [p, c] of Object.entries(files)) {
      if (p.startsWith("server/") || !/\.(html?|js)$/i.test(p)) continue;
      const rx = /\b(?:api\.(get|post|put|patch|del)|fetch)\(\s*(?:(["'])(\/?api\/[^"'\n]*)\2|`(\/?api\/(?:[^`\\$]|\\.|\$\{[^}]*\})*)`)(\s*\+)?/g;
      let m;
      while ((m = rx.exec(c))) {
        let path = "/" + (m[3] != null ? m[3] : m[4].replace(/\$\{[^}]*\}/g, "1")).replace(/^\/+/, "").split("?")[0];
        if (m[5] && path.endsWith("/")) path += "1";                     // "/api/products/" + id
        path = path.replace(/\/+$/, "");
        let method = m[1] ? M[m[1]] : "GET";
        if (!m[1]) { const mm = /method\s*:\s*["'`](\w+)["'`]/i.exec(c.slice(m.index + 6, m.index + 400).split(/\bfetch\(/)[0]); if (mm) method = mm[1].toUpperCase(); }
        const k = method + " " + path;
        if (!seen.has(k)) { seen.add(k); out.push({ file: p, method, path }); }
      }
    }
    return out;
  }
  const mapStack = (err) => String(err || "").split("\n").slice(0, 4).join("\n").replace(/<anonymous>:(\d+):(\d+)/g, (m, l, c) => `server/api.js:${Number(l) - 3}:${c}`);   // the function's own 2 lines and the block's
  async function apiCheck(srv, out) {
    const call = async (method, url, body, token) => {
      const headers = { accept: "application/json" };
      if (body !== undefined) headers["content-type"] = "application/json";
      if (token) headers.authorization = "Bearer " + token;
      const r = await srv.request({ method, url, headers, body: body === undefined ? "" : JSON.stringify(body) });
      let data = null;
      try { data = r.body ? JSON.parse(r.body) : null; } catch { data = r.body; }
      return { status: r.status, data };
    };
    const bad = (ar, en) => out.push({ lvl: "e", ar: "الخادم: " + ar, en });
    const show = (d) => JSON.stringify(d == null ? null : d).slice(0, 200);
    let r = await call("GET", "/api/health");
    if (r.status !== 200) bad(`فحص الصحة رجع ${r.status}`, `GET /api/health answered ${r.status} instead of 200: ${show(r.data)}`);
    const email = "check-" + uid().toLowerCase() + "@example.com";
    r = await call("POST", "/api/auth/register", { email, password: "Check-pass-123", name: "Check" });
    const token = r.data && r.data.token;
    if (r.status !== 201 || !token) bad(`إنشاء حساب جديد ما نجح (${r.status})`, `POST /api/auth/register with a valid new account answered ${r.status}: ${show(r.data)}`);
    if (token) {
      r = await call("GET", "/api/auth/me", undefined, token);
      if (r.status !== 200 || !r.data || !r.data.user || r.data.user.email !== email) bad("«من أنا» ما رجّع الحساب", `GET /api/auth/me with a fresh session answered ${r.status}: ${show(r.data)}`);
    }
    r = await call("POST", "/api/auth/login", { email, password: "wrong-password-1" });
    if (r.status !== 401) bad("دخول بكلمة مرور غلط ما انرفض", `POST /api/auth/login with a wrong password answered ${r.status} instead of 401`);
    // every GET route signed out and signed in (the first account of the check is the app's admin): any 5xx is reported
    // by serverErrors; this part runs while the pages are checked (an object, so awaiting the account part does not wait for it)
    return { sweep: (async () => {
      for (const rt of srv.routes.filter((x) => x.method === "GET" && !/^\/api\/(auth\/|health$)/.test(x.path)).slice(0, 30)) {
        const url = rt.path.replace(/:[^/]+/g, "1");
        await call("GET", url);
        if (token) await call("GET", url, undefined, token);
      }
    })() };
  }
  function serverErrors(srv, out) {
    const seen = new Set();
    for (const ev of srv.logs) {
      if (ev.kind !== "request" || ev.status < 500) continue;
      const k = ev.method + " " + String(ev.path).split("?")[0];
      if (seen.has(k)) continue;
      seen.add(k);
      out.push({ lvl: "e", ar: `خطأ في الخادم ${ev.status} عند ${k}`, en: `Server error ${ev.status} on ${k}: ${mapStack(ev.error)}` });
    }
  }
  const testServers = new Map();          // a checking frame and the server its requests go to
  function runPage(files, page, cfg) {
    return new Promise((resolve) => {
      const f = document.createElement("iframe"), errs = [];
      f.setAttribute("sandbox", "allow-scripts allow-forms");   // without allow-forms a form's submit handler never runs
      f.setAttribute("aria-hidden", "true"); f.tabIndex = -1;
      f.style.cssText = `position:fixed;left:-12000px;top:0;width:${cfg.width || 390}px;height:820px;border:0;pointer-events:none`;
      let done = false, loads = 0;
      const finish = (ready) => { if (done) return; done = true; clearTimeout(timer); removeEventListener("message", on); testServers.delete(f.contentWindow); f.remove(); resolve({ page, errs, ready }); };
      // a sandboxed frame has no navigate event to stop a move: if the page still left for another address, its run
      // ends there with what it found (the probe went with the page, so waiting for it would only report a slow page)
      f.addEventListener("load", () => { if (++loads > 1) finish({ moved: true }); });
      const on = (e) => { if (e.source !== f.contentWindow) return; const m = e.data || {}; if (m.__wonba !== 1) return; if (m.t === "err") errs.push(m); else if (m.t === "ready") finish(m); };
      addEventListener("message", on);
      const timer = setTimeout(() => finish(null), cfg.timeout || 9000);
      f.srcdoc = pageHtml(files, page, { test: true, clicks: true, wait: cfg.srv ? 1200 : 700 });
      document.body.append(f);
      if (cfg.srv) testServers.set(f.contentWindow, cfg.srv);
    });
  }
  async function doctor(files) {
    await probeReady;
    const t0 = performance.now(), took = {};
    const out = staticCheck(files);
    if (!PROBE) return out;
    // the pages open in their own frames the moment the server exists (its requests queue until it is ready: studio-server.js),
    // so they load while the server boots and its accounts and routes are checked, instead of waiting for all of that first
    let srv = null, accounts = null;
    const full = fullStack(files);
    if (full) {
      srv = SRV.create({ files, db: P.db ? new Uint8Array(P.db) : null });    // a copy of the data: checking never changes the user's own
      srv.start();
    }
    const pages = order(Object.keys(files).filter((p) => /\.html?$/i.test(p))).slice(0, 4);
    const pagesDone = Promise.all(pages.map((page) => runPage(files, page, { width: 390, srv })));
    if (full) {
      accounts = (async () => {
        const up = await srv.ready();
        took.server = sec(performance.now() - t0);
        if (up !== "running") { out.push({ lvl: "e", ar: `خادم التطبيق ما اشتغل: ${srv.error}`, en: `The app's server does not start: ${mapStack(srv.error)}` }); return null; }
        for (const c of apiCalls(files)) {
          if (!srv.routes.some((r) => r.method === c.method && routeRx(r.path).test(c.path)))
            out.push({ lvl: "e", ar: `${c.file} يطلب ${c.method} ${c.path} والخادم ما فيه هذا المسار`, en: `${c.file} calls ${c.method} ${c.path}, but the server has no such route: add it to server/api.js or fix the call` });
        }
        const r = await apiCheck(srv, out);               // the accounts first (the check's account is the app's admin)
        took.accounts = sec(performance.now() - t0);
        return r.sweep;
      })();
    } else {
      const c = apiCalls(files)[0];
      if (c) out.push({ lvl: "e", ar: `${c.file} يطلب ${c.path} لكن المشروع بدون خادم`, en: `${c.file} calls ${c.method} ${c.path}, but this project has no server (server/api.js): build it as a full-stack app or remove the call` });
    }
    const [runs] = await Promise.all([pagesDone, accounts]);   // Promise.all unwraps accounts' own result (the route sweep) too
    took.pages = sec(performance.now() - t0);
    for (const r of runs) {
      const page = r.page;
      for (const e of r.errs) {
        if (e.where === "resource") { out.push({ lvl: "w", ar: `${page}: ${e.msg}`, en: `${page}: a resource failed to load: ${e.msg}` }); continue; }
        const on = e.on ? ` عند الضغط على «${e.on}»` : "";
        out.push({ lvl: "e", ar: `${page}${on}: ${e.msg}`, en: `${page}: JavaScript error${e.on ? ` when clicking "${e.on}"` : ""}: ${e.msg}` });
      }
      if (!r.ready) out.push({ lvl: "w", ar: `${page}: ما اكتمل تحميلها خلال 9 ثوانٍ`, en: `${page} did not finish loading within 9 seconds (an endless loop or a very heavy start?)` });
      else if (!r.ready.moved) {
        if (r.ready.sw > r.ready.iw + 4) out.push({ lvl: "w", fix: true, ar: `${page}: أعرض من شاشة الجوال (${r.ready.sw}px على ${r.ready.iw}px)`, en: `${page} is wider than a ${r.ready.iw}px phone screen (${r.ready.sw}px, sideways scrolling). Too wide: ${(r.ready.wide || []).join("; ") || "unknown"}` });
        if (r.ready.text < 5 && r.ready.media === 0) out.push({ lvl: "e", ar: `${page}: الصفحة تظهر فاضية`, en: `${page} shows an empty page (no text and no graphics)` });
      }
    }
    if (srv) { serverErrors(srv, out); srv.stop(); }
    const seen = new Set(), res = out.filter((i) => (seen.has(i.en) ? false : seen.add(i.en)));
    tl("check", t0, { ...took, pages_n: pages.length, errors: res.filter((i) => i.lvl === "e").length, notes: res.filter((i) => i.lvl !== "e").length });
    return res;
  }

  /* ---------------- the conversation ---------------- */
  const thread = $("#thread");
  const scroll = () => { thread.scrollTop = thread.scrollHeight; };
  function fileChips(list) {
    const d = el("div", "fchips");
    for (const c of list || []) { const s = el("span", c.k === "del" ? "del" : "", (c.k === "new" ? "+ " : c.k === "del" ? "− " : "✎ ") + c.p); d.append(s); }
    return d;
  }
  function renderThread() {
    thread.querySelectorAll(".msg").forEach((n) => n.remove());
    $("#welcome").hidden = P.thread.length > 0;
    for (const t of P.thread) thread.append(msgNode(t));
    scroll();
  }
  function msgNode(t) {
    if (t.r === "u") {
      const d = el("div", "msg u", t.t);
      if (t.pick) d.append(el("div", "pick", t.pick.sel));
      return d;
    }
    if (t.r === "s") return el("div", "msg sys" + (t.bad ? " bad" : ""), t.t);
    const d = el("div", "msg a");
    if (t.plan && t.plan.length) { const ul = el("ul", "plan"); t.plan.forEach((x) => ul.append(el("li", "", x))); d.append(ul); }
    d.append(el("div", "", t.sum || "تم"));
    if (t.files && t.files.length) d.append(fileChips(t.files));
    const meta = el("div", "meta");
    const vi = P.versions.findIndex((v) => v.id === t.ver);
    if (vi >= 0) {
      const b = el("button", "", vi === P.cur ? "النسخة الحالية" : "ارجع لهذه النسخة");
      b.disabled = vi === P.cur;
      b.onclick = () => restore(vi);
      meta.append(b);
    }
    for (const [v, txt] of [["up", "مفيد"], ["down", "غير مفيد"]]) {
      const b = el("button", t.fb === v ? "on" : "", txt);
      b.onclick = () => { t.fb = t.fb === v ? "" : v; save(); renderThread(); };
      meta.append(b);
    }
    d.append(meta);
    return d;
  }
  function note(text, bad) { P.thread.push({ r: "s", t: text, bad: !!bad }); renderThread(); save(); }
  function liveStep(text) {
    const d = el("div", "step"), t = el("span", "", text), s = el("span", "sub");
    d.append(el("span", "dot"), t, s); thread.append(d); scroll();
    $("#busyText").textContent = text;
    const t0 = Date.now();
    const iv = setInterval(() => { s.textContent = Math.round((Date.now() - t0) / 1000) + " ث"; $("#busyText").textContent = t.textContent + " · " + s.textContent; }, 1000);
    return { set: (x) => { t.textContent = x; $("#busyText").textContent = x; scroll(); }, done: () => { clearInterval(iv); d.remove(); } };
  }

  /* ---------------- versions ---------------- */
  function commit(files, kind, label, prompt) {
    P.files = files;
    P.versions.push({ id: uid(), at: Date.now(), kind, label, prompt: String(prompt || "").slice(0, 200), files: { ...files } });
    if (P.versions.length > 40) P.versions.splice(1, P.versions.length - 40);
    P.cur = P.versions.length - 1;
    return P.versions[P.cur];
  }
  function goTo(i, why) {
    if (i < 0 || i >= P.versions.length || busy) return;
    P.cur = i; P.files = { ...P.versions[i].files };
    if (P.files[P.page] == null) P.page = "index.html";
    renderAll(); save(); if (why) toast(why);
    refreshHealth();
  }
  function restore(i) { if (i === P.cur) return; goTo(i, "رجعت للنسخة " + (i + 1)); }

  /* ---------------- building ---------------- */
  let busy = false, ctrl = null, picked = null;
  let started = false, afterStart = null;      // a request made while the studio is still opening waits for it
  function setBusy(on) {
    busy = on;
    $("#go").disabled = on; $("#stop").hidden = !on; $("#busy").hidden = !on; $("#enhance").disabled = on;
    ["#undo", "#redo"].forEach((s) => { $(s).disabled = on || (s === "#undo" ? P.cur <= 0 : P.cur >= P.versions.length - 1); });
  }
  /* EDIT blocks whose SEARCH text was not found (the model copied a line from memory, not from the file): one small request
     with those files as they are now and the same edits, answered with corrected EDIT blocks; much less to send and to write
     than the whole files again, which stay the fallback. Applied into a (the result of apply) in place. */
  async function retryEdits(res, a) {
    const paths = a.failed.filter((p) => a.next[p] != null && a.next[p].length <= 60_000);
    const edits = res.edits.filter((e) => paths.includes(e.path));
    if (!edits.length) return;
    let u = "Your EDIT blocks for these files could not be applied: a SEARCH text was not found in the file character for character. The files as they are now:\n";
    u += dump(Object.fromEntries(paths.map((p) => [p, a.next[p]])), 120_000);
    u += "\nYour edits that did not apply:\n";
    for (const e of edits) u += `=== EDIT: ${e.path} ===\n` + e.pairs.map((pr) => `<<<<<<< SEARCH\n${pr.search}\n=======\n${pr.replace}\n>>>>>>> REPLACE`).join("\n") + "\n=== END ===\n";
    u += "\nReply with the same changes again: one === EDIT: path === block per file with all of its pairs, each SEARCH copied exactly from the file above (enough lines to be unique), then SUMMARY. Nothing else.";
    const format = BASE.slice(0, BASE.findIndex((l) => l === "RULES")).join("\n");
    const r = await callLevel([{ role: "system", content: format }, { role: "user", content: u }]);
    const again = parseReply(r.text, r.finish);
    const b = apply(a.next, { files: [], edits: again.edits.filter((e) => paths.includes(e.path)), deletes: [], cut: [] });
    for (const c of b.changed) {
      a.next[c.p] = b.next[c.p];
      if (!a.changed.some((x) => x.p === c.p)) a.changed.push({ p: c.p, k: "edit" });
      a.failed.splice(a.failed.indexOf(c.p), 1);
    }
  }
  async function build(request) {
    request = String(request || "").trim();
    if (!request || busy) return;
    if (!started) {                            // the last project and the checker are still loading: run it right after
      afterStart = request;
      $("#go").disabled = true; $("#busy").hidden = false; $("#busyText").textContent = "يجهّز الاستوديو…";
      return;
    }
    const pick = picked; clearPick();
    const level = $("#level").value; P.level = level; lvNow = level;
    let msgs = messagesFor(request, pick);
    P.thread.push({ r: "u", t: request, pick: pick ? { sel: pick.sel, text: pick.text } : null });
    renderThread(); save();
    ctrl = new AbortController(); setBusy(true);
    const live = liveStep(Object.keys(P.files).length ? "يقرأ الملفات ويكتب التعديل…" : "يكتب الخطة والملفات…");
    try {
      const first = !Object.keys(P.files).length;
      let reply = await callLevel(msgs);
      let res = parseReply(reply.text, reply.finish);
      for (let round = 0; round < 2 && msgs.focus && !res.files.length && !res.edits.length && /^\s*NEED:/m.test(reply.text); round++) {
        const more = round ? null : needMore(msgs, reply.text);       // the files it named; asked twice: everything
        live.set(more ? "يقرأ ملفات طلبها: " + more.filter((p) => !msgs.focus.includes(p)).join("، ") : "يحتاج ملفات أكثر، أرسلها كاملة…");
        msgs = messagesFor(request, pick, null, !more, more || undefined);
        reply = await callLevel(msgs);
        res = parseReply(reply.text, reply.finish);
      }
      if (!res.files.length && !res.edits.length && !res.deletes.length) {
        live.set("الرد ما جاء بالشكل المطلوب، أطلبه مرة ثانية…");
        reply = await callLevel([...msgs, { role: "assistant", content: reply.text.slice(0, 3000) }, { role: "user", content: "Your reply had no file blocks. Reply again using ONLY the exact format: PLAN, then === FILE: ... === / === EDIT: ... === blocks, then SUMMARY." }]);
        res = parseReply(reply.text, reply.finish);
        if (!res.files.length && !res.edits.length && !res.deletes.length) throw new Error(first ? "ما وصلتني ملفات من النموذج. جرّب وصفاً أوضح أو مستوى آخر." : "ما وصلتني تعديلات. جرّب صياغة أوضح.");
      }
      if (res.name && (!P.name || first)) { P.name = res.name; $("#pname").value = P.name; }
      const a = apply(P.files, res);
      if (a.failed.length) {                    // edits whose SEARCH missed: those files as they are, the same edits again
        live.set("يطابق تعديلات ما انطبقت: " + a.failed.join("، "));
        await retryEdits(res, a);
      }
      const redo = [...new Set([...a.failed, ...res.cut])];
      if (redo.length) {
        live.set("يكمل ملفات ناقصة: " + redo.join("، "));
        const r2 = await callLevel([...msgs, { role: "assistant", content: reply.text.slice(0, 8000) }, { role: "user",
          content: `These files could not be applied (an EDIT's SEARCH text was not found in the current file, or the file was cut off): ${redo.join(", ")}. Reply with the COMPLETE final content of each of these files as === FILE: ... === blocks only.` }]);
        const res2 = parseReply(r2.text, r2.finish);
        for (const f of res2.files) {
          if (!redo.includes(f.path) || res2.cut.includes(f.path)) continue;
          const had = a.next[f.path] != null; a.next[f.path] = f.content;
          if (!a.changed.some((c) => c.p === f.path)) a.changed.push({ p: f.path, k: had && P.files[f.path] != null ? "edit" : "new" });
        }
        const still = redo.filter((p) => !res2.files.some((f) => f.path === p && !res2.cut.includes(p)));
        if (still.length) note("ما اكتمل تعديل: " + still.join("، ") + ". اطلبه مرة ثانية بصياغة أقصر", true);
      }
      if (!a.changed.length) throw new Error("ما تغيّر شيء في الملفات. جرّب صياغة أوضح.");
      if (a.next[P.page] == null) P.page = "index.html";
      const v = commit(a.next, first ? "build" : "edit", first ? "أول بناء" : "تعديل", request);
      P.thread.push({ r: "a", plan: res.plan, sum: res.summary || (first ? "بنيت الموقع." : "عدّلت المطلوب."), files: a.changed, ver: v.id });
      renderAll(); save();
      await checkAndFix(live);
      if (mobile()) showPane("stage");
    } catch (e) {
      if (e.name === "AbortError") note("أوقفته");
      else note(e.message, true);
    } finally {
      live.done(); ctrl = null; setBusy(false); renderAll(); save(true);
    }
  }
  async function checkAndFix(live, rounds = 2) {
    for (let round = 0; ; round++) {
      live.set(round ? "يشغّل الموقع مرة ثانية ويتأكد…" : "يشغّل الموقع ويفحص كل صفحة وزر…");
      const issues = await doctor(P.files);
      showHealth(issues);
      const todo = issues.filter((i) => i.lvl === "e" || i.fix);
      if (!todo.length) { if (round) note("أصلحت الملاحظات، والفحص الآن سليم"); return; }
      if (round >= rounds || ctrl.signal.aborted) { note(`بقيت ${todo.length} ملاحظة بعد الإصلاح التلقائي (تحت المعاينة). اضغط «أصلحها» أو اطلب التعديل بكلامك.`); return; }
      const errs = todo.filter((i) => i.lvl === "e").length;
      note(`الفحص لقى ${errs ? errs + " خطأ" : ""}${errs && todo.length > errs ? " و" : ""}${todo.length > errs ? todo.length - errs + " ملاحظة" : ""}، أصلحها بنفسي…`);
      live.set("يصلح…");
      if (!(await fixWith(todo, true))) return;
    }
  }
  async function fixWith(list, auto) {
    const ask = "Fix these problems, found by running the site in a real browser. Change only what is needed and keep everything else as it is.";
    const probs = "PROBLEMS:\n" + list.map((i) => "- " + i.en).join("\n");
    let msgs = messagesFor(ask, null, probs, false, fixFocus(list));
    let r = await callLevel(msgs);
    let res = parseReply(r.text, r.finish);
    for (let round = 0; round < 2 && msgs.focus && !res.files.length && !res.edits.length && /^\s*NEED:/m.test(r.text); round++) {
      const more = round ? null : needMore(msgs, r.text);           // the outlined files it named; asked twice: all of them
      msgs = messagesFor(ask, null, probs, !more, more || undefined);
      r = await callLevel(msgs);
      res = parseReply(r.text, r.finish);
    }
    res.deletes = [];          // a fix changes files and never removes one (a live fix dropped server/api.js and broke the app)
    const a = apply(P.files, res);
    if (a.failed.length) await retryEdits(res, a);
    if (!a.changed.length) { note("ما قدرت أصلحها تلقائياً هذه المرة.", true); return false; }
    const v = commit(a.next, "fix", auto ? "إصلاح تلقائي" : "إصلاح", list.map((i) => i.ar).join("؛ "));
    P.thread.push({ r: "a", auto: true, sum: res.summary || "أصلحت ملاحظات الفحص.", files: a.changed, ver: v.id });
    renderAll(); save();
    return true;
  }
  async function fixNow() {
    if (busy || !lastIssues.length) return;
    ctrl = new AbortController(); setBusy(true);
    const live = liveStep("يصلح الملاحظات…");
    lvNow = $("#level").value;
    try { if (await fixWith(lastIssues, false)) await checkAndFix(live, 1); }
    catch (e) { note(e.name === "AbortError" ? "أوقفته" : e.message, e.name !== "AbortError"); }
    finally { live.done(); ctrl = null; setBusy(false); renderAll(); save(true); }
  }

  /* ---------------- health: what the last check found ---------------- */
  let lastIssues = [], liveErrs = [];
  function showHealth(issues) {
    lastIssues = issues || [];
    const h = $("#health"), e = lastIssues.filter((i) => i.lvl === "e").length, w = lastIssues.length - e;
    if (!Object.keys(P.files).length) { h.hidden = true; $("#issues").hidden = true; return; }
    h.hidden = false;
    h.className = "health" + (e ? " bad" : w ? " warn" : "");
    h.textContent = e ? `${e} خطأ${w ? ` · ${w} ملاحظة` : ""}` : w ? `${w} ملاحظة` : "مفحوص · سليم";
    renderIssues();
  }
  function renderIssues() {
    const box = $("#issues"), all = [...lastIssues, ...liveErrs.map((m) => ({ lvl: "e", ar: "في المعاينة: " + m.msg + (m.on ? ` (عند «${m.on}»)` : ""), en: m.en || "In the preview: " + m.msg }))];
    box.replaceChildren();
    if (!all.length || box.dataset.open !== "1") { box.hidden = true; return; }
    const ul = el("ul");
    all.forEach((i) => ul.append(el("li", i.lvl === "e" ? "e" : "w", i.ar)));
    const row = el("div", "row"), fix = el("button", "btn sm primary", "أصلحها"), close = el("button", "btn sm", "إخفاء");
    fix.onclick = () => { lastIssues = all; fixNow(); };
    close.onclick = () => { box.dataset.open = "0"; renderIssues(); };
    row.append(fix, close); box.append(ul, row); box.hidden = false;
  }
  function markBad() { if (!$("#health").classList.contains("bad")) { $("#health").hidden = false; $("#health").className = "health bad"; $("#health").textContent = "خطأ في المعاينة"; } }
  $("#health").onclick = () => { const b = $("#issues"); b.dataset.open = b.dataset.open === "1" ? "0" : "1"; renderIssues(); };
  async function refreshHealth() { if (busy || !Object.keys(P.files).length) { showHealth([]); return; } showHealth(await doctor(P.files)); }

  /* ---------------- the preview ---------------- */
  let width = 0, pvQuery = "";
  async function renderPreview() {
    await probeReady;
    const has = Object.keys(P.files).length > 0;
    $("#empty").hidden = has;
    $("#pageName").textContent = (P.page || "index.html") + pvQuery;
    liveErrs = [];
    ensureServer();
    const f = $("#preview");
    f.style.width = width ? width + "px" : "100%";
    $("#fwrap").classList.toggle("dev", !!width);
    if (picking) setPicking(false);
    f.srcdoc = has ? pageHtml(P.files, P.page || "index.html", { sync: true, ls: P.ls || {}, query: pvQuery }) : "<!doctype html><body style='background:#fff'></body>";
  }
  addEventListener("message", (e) => {
    const f = $("#preview");
    if (e.source !== f.contentWindow) return;
    const m = e.data || {};
    if (m.__wonba !== 1) return;
    if (m.t === "err" && m.where !== "resource") { liveErrs.push(m); renderIssues(); markBad(); }
    else if (m.t === "nav") {
      const href = String(m.href || ""), p = norm(href.split("?")[0]), q = href.includes("?") ? "?" + href.split("?").slice(1).join("?") : "";
      if (p && P.files[p] != null) { P.page = p; pvQuery = q; renderPreview(); save(); }
      else toast("الصفحة غير موجودة في المشروع: " + href);
    } else if (m.t === "ls" && m.name === "local") { P.ls = m.data || {}; save(); }
    else if (m.t === "picked") {
      setPicking(false);
      if (m.cancel) return;
      picked = { sel: m.sel, html: m.html, text: m.text, tag: m.tag, page: P.page };
      $("#pickText").textContent = `${m.tag}${m.text ? " «" + m.text + "»" : ""}`;
      $("#pickChip").hidden = false;
      if (mobile()) showPane("side");
      $("#prompt").focus();
      if (!$("#prompt").value) $("#prompt").placeholder = "وش تبي تغيّر في هذا الجزء؟ مثال: كبّره وخلّ لونه أخضر";
    }
  });
  let picking = false;
  function setPicking(on) {
    picking = on;
    $("#pickBtn").classList.toggle("on", on);
    try { $("#preview").contentWindow.postMessage({ __wonba: 1, t: "pick", on }, "*"); } catch { /* not loaded */ }
  }
  function clearPick() { picked = null; $("#pickChip").hidden = true; $("#prompt").placeholder = "اطلب أي تعديل…"; }
  $("#pickClear").onclick = clearPick;
  $("#pickBtn").onclick = () => {
    if (!Object.keys(P.files).length) { toast("ابنِ موقعاً أولاً"); return; }
    showView("prev"); if (mobile()) showPane("stage");
    setPicking(!picking); if (picking) toast(matchMedia("(hover: none)").matches ? "المس أي جزء في الصفحة لتختاره، أو اضغط زر الاختيار مرة ثانية للإلغاء" : "أشّر على أي جزء في الصفحة واضغطه (Esc للإلغاء)");
  };
  $("#reload").onclick = () => renderPreview();
  $("#devs").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $("#devs").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    width = Number(b.dataset.w) || 0; renderPreview();
  };
  $("#openTab").onclick = () => {
    if (!Object.keys(P.files).length) return;
    const pages = {};
    for (const p of Object.keys(P.files).filter((x) => /\.html?$/i.test(x))) pages[p] = pageHtml(P.files, p, {});
    const w = window.open("run.html", "_blank");
    if (!w) { toast("المتصفح منع فتح نافذة جديدة"); return; }
    runWin = w;
    const send = async (e) => { if (e.source === w && e.data === "wonba-run-ready") { removeEventListener("message", send); w.postMessage({ pages, start: P.page || "index.html", title: P.name }, location.origin); } };
    addEventListener("message", send);
  };

  /* ---------------- the app's server (full-stack projects): runs while the project is open, its data kept with it ---------------- */
  let live = null, liveFor = "", liveKey = "", runWin = null;
  function ensureServer() {
    if (!fullStack(P.files)) { if (live) { live.stop(); live = null; liveFor = ""; } renderServer(); return null; }
    const key = JSON.stringify(SRV.serverFiles(P.files));
    if (live && liveFor === P.id) {
      if (liveKey !== key) { liveKey = key; live.restart({ files: P.files }); }       // new server code, the same data
      else if (live.state === "stopped") live.start();
      return live;
    }
    if (live) live.stop();
    const pid = P.id;
    liveFor = pid; liveKey = key;
    live = SRV.create({ files: P.files, db: P.db || null,
      onState: () => renderServer(),
      onDb: (bytes) => { if (P.id === pid) { P.db = bytes; save(); } },
      onLog: (ev) => {
        if (P.id !== pid) return;
        if (ev.kind === "request" && ev.status >= 500) {
          liveErrs.push({ msg: `خطأ في الخادم ${ev.status} عند ${ev.method} ${ev.path}`, en: `Server error ${ev.status} on ${ev.method} ${ev.path}: ${mapStack(ev.error)}` });
          renderIssues(); markBad();
        }
        if (view === "srv") renderLog();
      } });
    live.start();
    renderServer();
    return live;
  }
  /* a page asks its server: the preview, the full-size tab, or a frame of the check (which has a server of its own) */
  addEventListener("message", (e) => {
    const m = e.data || {};
    if (m.__wonba !== 1 || m.t !== "api" || !e.source) return;
    const tab = !!runWin && e.source === runWin && e.origin === location.origin;
    const srv = testServers.get(e.source) || (tab || e.source === $("#preview").contentWindow ? ensureServer() : null);
    const answer = (res) => { try { e.source.postMessage({ __wonba: 1, t: "api-res", id: m.id, res }, tab ? location.origin : "*"); } catch { /* the page is gone */ } };
    if (!srv) { answer({ status: 503, headers: { "content-type": "application/json" }, body: JSON.stringify({ error: "This project has no server" }) }); return; }
    srv.request(m.req || {}).then(answer);
  });
  const kb = (b) => "\u2066" + (b && b.length ? (b.length < 1024 * 1024 ? Math.max(1, Math.round(b.length / 1024)) + " KB" : (b.length / 1048576).toFixed(1) + " MB") : "—") + "\u2069";
  function renderServer() {
    const on = fullStack(P.files);
    $("#srvTab").hidden = !on; $("#srvPill").hidden = !on;
    if (!on) { if (view === "srv") showView("prev"); return; }
    const st = live ? live.state : "stopped", pill = $("#srvPill");
    pill.className = "srvpill " + (st === "running" ? "run" : st === "failed" ? "bad" : "wait");
    pill.textContent = st === "running" ? "الخادم يعمل" : st === "failed" ? "الخادم متوقف" : st === "starting" ? "يشغّل الخادم" : "الخادم";
    pill.title = st === "failed" ? live.error : "خادم التطبيق وقاعدة بياناته";
    if (view === "srv") renderServerView();
  }
  $("#srvPill").onclick = () => { showView("srv"); if (mobile()) showPane("stage"); };
  const MASK = /^(password_hash|password|token|secret)$/i;
  function table(rows) {
    if (!rows.length) return el("p", "sub", "لا توجد صفوف.");
    const t = el("table"), head = el("tr"), cols = Object.keys(rows[0]);
    cols.forEach((c) => head.append(el("th", "", c))); t.append(head);
    for (const r of rows) { const tr = el("tr"); cols.forEach((c) => { const v = r[c]; const td = el("td", "", MASK.test(c) && v ? "••••" : v == null ? "NULL" : String(v)); td.title = td.textContent; tr.append(td); }); t.append(tr); }
    return t;
  }
  async function runSql(sql) {
    const box = $("#srvRows");
    if (!live) return;
    const r = await live.query(sql);
    box.replaceChildren(r.error ? el("p", "err", r.error) : table(r.rows));
    if (r.more) box.append(el("p", "sub", "أول 200 صف فقط."));
  }
  async function renderServerView() {
    const st = live ? live.state : "stopped";
    $("#srvState").textContent = st === "running" ? `يعمل · ${live.routes.length} مسار · البيانات ${kb(live.db)}` : st === "failed" ? "متوقف: " + live.error : st === "starting" ? "يشغّل" : "متوقف";
    const rt = $("#srvRoutes"); rt.replaceChildren();
    for (const r of live ? live.routes : []) { const sp = el("span"); sp.append(el("i", r.method, r.method), r.path + (r.role ? ` (${r.role})` : r.auth ? " (signed in)" : "")); rt.append(sp); }
    renderLog();
    const tb = $("#srvTables"); tb.replaceChildren();
    if (st !== "running") return;
    const names = await live.query("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name");
    if (names.error || !names.rows.length) return;
    const counts = await live.query(names.rows.map((r) => `SELECT '${r.name.replace(/'/g, "''")}' AS t, COUNT(*) AS n FROM "${r.name.replace(/"/g, '""')}"`).join(" UNION ALL "));
    for (const r of counts.rows || []) {
      const b = el("button", "", `${r.t} (${r.n})`); b.type = "button"; b.dir = "ltr";
      b.onclick = () => { const q = `SELECT * FROM "${r.t}" LIMIT 50`; $("#srvSql").value = q; runSql(q); };
      tb.append(b);
    }
  }
  function renderLog() {
    const ol = $("#srvLog"); ol.replaceChildren();
    const list = live ? live.logs.filter((x) => x.kind === "request" || x.kind === "app").slice(-120).reverse() : [];
    if (!list.length) { ol.append(el("li", "", "لا توجد طلبات بعد.")); return; }
    for (const x of list) {
      const t = new Date(x.at).toTimeString().slice(0, 8);
      if (x.kind === "app") { ol.append(el("li", "", `${t} log ${x.text}`)); continue; }
      const li = el("li", "s" + String(x.status)[0], `${t} ${x.method} ${x.path} → ${x.status} (${x.ms}ms)`);
      if (x.error) li.append(el("pre", "", x.status >= 500 ? mapStack(x.error) : x.error));
      ol.append(li);
    }
  }
  $("#srvRun").onclick = () => runSql($("#srvSql").value);
  $("#srvSql").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runSql($("#srvSql").value); } });
  $("#srvRestart").onclick = () => { if (live) { live.restart(); toast("أعدت تشغيل الخادم: البيانات باقية"); } };
  $("#srvReset").onclick = () => {
    if (!live || !confirm("تمسح كل بيانات التطبيق في المعاينة (الحسابات والطلبات وكل الجداول) وتبدأ من جديد بالبيانات التجريبية؟")) return;
    P.db = null; save(true); live.restart({ files: P.files, db: null }); toast("صفّرت البيانات"); renderPreview();
  };
  $("#srvDbFile").onclick = () => {
    if (!live || !live.db) { toast("ما فيه بيانات بعد"); return; }
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([live.db], { type: "application/vnd.sqlite3" })); a.download = "app.db"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast("حطّه في مجلد data/ داخل التطبيق ليبدأ بنفس البيانات");
  };

  /* ---------------- code ---------------- */
  let openPath = "", dirty = false;
  function hl(code, kind) {
    const rx = kind === "html"
      ? /(<!--[\s\S]*?-->)|(<\/?[\w:-]+)|(\s[\w:@.-]+)(?==)|("[^"]*"|'[^']*')|(\/?>)/g
      : kind === "css"
        ? /(\/\*[\s\S]*?\*\/)|("[^"\n]*"|'[^'\n]*')|(#[0-9a-fA-F]{3,8}\b|-?\b\d+(?:\.\d+)?(?:px|rem|em|%|vh|vw|s|ms|deg|fr)?\b)|([\w-]+)(?=\s*:[^:{;]*[;}])|(@[\w-]+)/g
        : kind === "js"
          ? /(\/\*[\s\S]*?\*\/|\/\/[^\n]*)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|(\b\d+(?:\.\d+)?\b)|\b(const|let|var|function|return|if|else|for|while|do|switch|case|break|continue|new|class|extends|this|async|await|try|catch|finally|throw|of|in|typeof|instanceof|null|undefined|true|false|import|export|default)\b/g
          : null;
    if (!rx) return esc(code);
    let out = "", last = 0, m;
    while ((m = rx.exec(code))) {
      out += esc(code.slice(last, m.index));
      const cls = kind === "html" ? (m[1] ? "c" : m[2] ? "t" : m[3] ? "a" : m[4] ? "s" : "t")
        : kind === "css" ? (m[1] ? "c" : m[2] ? "s" : m[3] ? "n" : m[4] ? "p" : "k")
          : (m[1] ? "c" : m[2] ? "s" : m[3] ? "n" : "k");
      out += `<span class="${cls}">${esc(m[0])}</span>`;
      last = rx.lastIndex;
      if (m[0] === "") rx.lastIndex++;
    }
    return out + esc(code.slice(last)) + "\n";
  }
  const paint = () => { $("#hl").innerHTML = hl($("#code").value, lang(openPath)); $("#hl").scrollTop = $("#code").scrollTop; $("#hl").scrollLeft = $("#code").scrollLeft; };
  let paintT = 0;
  function renderTree() {
    const ul = $("#tree"); ul.replaceChildren();
    const paths = order(Object.keys(P.files));
    if (!paths.includes(openPath)) openPath = paths[0] || "";
    for (const p of paths) {
      const li = el("li", p === openPath ? "sel" : "", p); li.title = p;
      li.onclick = () => { if (dirty && !confirm("في تعديلات ما حفظتها على " + openPath + ". تتجاهلها؟")) return; openPath = p; dirty = false; renderTree(); renderEditor(); };
      ul.append(li);
    }
  }
  function renderEditor() {
    const c = $("#code");
    c.value = openPath ? P.files[openPath] || "" : "";
    c.disabled = !openPath;
    $("#codeName").textContent = openPath || "لا توجد ملفات بعد";
    dirty = false; $("#saveCode").disabled = true; $("#codeState").textContent = "";
    paint();
  }
  $("#code").addEventListener("input", () => { dirty = true; $("#saveCode").disabled = false; $("#codeState").textContent = "غير محفوظ"; clearTimeout(paintT); paintT = setTimeout(paint, 60); });
  $("#code").addEventListener("scroll", () => { $("#hl").scrollTop = $("#code").scrollTop; $("#hl").scrollLeft = $("#code").scrollLeft; });
  $("#code").addEventListener("keydown", (e) => {
    if (e.key === "Tab") { e.preventDefault(); const t = e.target, s = t.selectionStart; t.setRangeText("  ", s, t.selectionEnd, "end"); t.dispatchEvent(new Event("input")); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); saveCode(); }
  });
  function saveCode() {
    if (!openPath || !dirty || busy) return;
    const files = { ...P.files, [openPath]: $("#code").value };
    const v = commit(files, "manual", "تعديل يدوي", openPath);
    P.thread.push({ r: "a", sum: "حفظت تعديلك اليدوي.", files: [{ p: openPath, k: "edit" }], ver: v.id });
    dirty = false; renderAll(); save(); refreshHealth(); toast("انحفظ");
  }
  $("#saveCode").onclick = saveCode;
  $("#addFile").onclick = () => {
    const name = norm(prompt("اسم الملف الجديد (مثل about.html أو css/extra.css):", "") || "");
    if (!name) return;
    if (P.files[name] != null) { toast("الملف موجود"); return; }
    const files = { ...P.files, [name]: /\.html?$/.test(name) ? `<!doctype html>\n<html lang="ar" dir="rtl">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1">\n<title>${name}</title>\n<link rel="stylesheet" href="style.css">\n</head>\n<body>\n\n</body>\n</html>\n` : "" };
    commit(files, "manual", "ملف جديد", name); openPath = name; renderAll(); save();
  };
  $("#delFile").onclick = () => {
    if (!openPath) return;
    if (openPath === "index.html") { toast("الصفحة الرئيسية ما تنحذف"); return; }
    if (!confirm("تحذف " + openPath + "؟ (تقدر ترجعه من سجل النسخ)")) return;
    const files = { ...P.files }; delete files[openPath];
    commit(files, "manual", "حذف ملف", openPath); openPath = ""; renderAll(); save(); refreshHealth();
  };

  /* ---------------- versions list ---------------- */
  function when(t) { const d = new Date(t); return d.toLocaleDateString("ar", { day: "numeric", month: "short" }) + " " + d.toLocaleTimeString("ar", { hour: "2-digit", minute: "2-digit" }); }
  function renderVersions() {
    const ol = $("#vers"); ol.replaceChildren();
    if (!P.versions.length) { ol.append(el("li", "", "لا توجد نسخ بعد.")); return; }
    P.versions.map((v, i) => [v, i]).reverse().forEach(([v, i]) => {
      const li = el("li", i === P.cur ? "cur" : "");
      const top = el("div", "vt"); top.append(el("b", "", `${i + 1}. ${v.label}`), el("span", "", when(v.at) + " · " + Object.keys(v.files).length + " ملف"));
      li.append(top);
      if (v.prompt) li.append(el("div", "vp", v.prompt));
      const row = el("div", "vb");
      const b = el("button", "btn sm", i === P.cur ? "النسخة الحالية" : "استرجعها"); b.disabled = i === P.cur; b.onclick = () => restore(i);
      row.append(b); li.append(row); ol.append(li);
    });
  }
  $("#undo").onclick = () => goTo(P.cur - 1, "تراجعت خطوة");
  $("#redo").onclick = () => goTo(P.cur + 1, "رجعت خطوة للأمام");

  /* ---------------- views and panes ---------------- */
  let view = "prev";
  function showView(v) {
    if (view === "code" && v !== "code" && dirty && !confirm("في تعديلات ما حفظتها. تتجاهلها؟")) return;
    view = v;
    document.querySelectorAll(".tbar .seg:first-child button").forEach((b) => b.classList.toggle("on", b.dataset.view === v));
    $("#v-prev").hidden = v !== "prev"; $("#v-code").hidden = v !== "code"; $("#v-vers").hidden = v !== "vers"; $("#v-srv").hidden = v !== "srv";
    if (v === "code") { renderTree(); renderEditor(); }
    if (v === "srv") renderServerView();
    if (v === "vers") renderVersions();
  }
  document.querySelector(".tbar .seg").onclick = (e) => { const b = e.target.closest("button"); if (b) showView(b.dataset.view); };
  function showPane(p) {
    $("#studio").classList.toggle("show-side", p === "side"); $("#studio").classList.toggle("show-stage", p === "stage");
    document.querySelectorAll(".mtabs button").forEach((b) => b.classList.toggle("on", b.dataset.pane === p));
  }
  document.querySelector(".mtabs").onclick = (e) => { const b = e.target.closest("button"); if (b) showPane(b.dataset.pane); };
  showPane("side");

  function renderAll() {
    $("#pname").value = P.name || "";
    $("#level").value = P.level || "strong";
    renderThread(); renderPreview();
    if (view === "code") { renderTree(); if (!dirty) renderEditor(); }
    if (view === "vers") renderVersions();
    $("#undo").disabled = busy || P.cur <= 0; $("#redo").disabled = busy || P.cur >= P.versions.length - 1;
    $("#ghrepo").value = $("#ghrepo").value || P.name || "";
  }

  /* ---------------- projects ---------------- */
  async function openProject(id) {
    const p = await DB.get(id);
    if (!p) return false;
    P = Object.assign(blank(), p); clearPick(); openPath = ""; lastIssues = []; liveErrs = []; pvQuery = "";
    renderAll(); showHealth([]); refreshHealth();
    return true;
  }
  async function newProject() {
    if (busy) return;
    P = blank(); clearPick(); openPath = ""; lastIssues = []; pvQuery = "";
    renderAll(); showHealth([]); showView("prev"); showPane("side"); $("#prompt").focus();
  }
  $("#newBtn").onclick = newProject;
  $("#pname").onchange = () => { P.name = $("#pname").value.trim().slice(0, 60); if (Object.keys(P.files).length || P.thread.length) save(); };
  $("#projBtn").onclick = async () => {
    const list = (await DB.all()).sort((a, b) => b.updated - a.updated), ul = $("#projList");
    ul.replaceChildren();
    if (!list.length) ul.append(el("li", "", "لا توجد مشاريع محفوظة بعد."));
    for (const p of list) {
      const li = el("li", p.id === P.id ? "cur" : ""), nm = el("div", "pn");
      nm.append(el("b", "", p.name || "بدون اسم"), el("span", "", when(p.updated) + " · " + Object.keys(p.files || {}).length + " ملف"));
      nm.onclick = async () => { $("#projDlg").close(); if (!busy) await openProject(p.id); };
      const dup = el("button", "ib"); dup.innerHTML = window.WI ? WI("copy") : "نسخة"; dup.title = "نسخة من المشروع"; dup.setAttribute("aria-label", dup.title);
      dup.onclick = async () => { const c = typeof structuredClone === "function" ? structuredClone(p) : JSON.parse(JSON.stringify(p)); c.id = uid(); c.name = (p.name || "مشروع") + "-نسخة"; c.updated = Date.now(); c.pub = null; await DB.put(c); $("#projBtn").onclick(); };
      const del = el("button", "ib"); del.innerHTML = window.WI ? WI("trash") : "حذف"; del.title = "حذف المشروع"; del.setAttribute("aria-label", del.title);
      del.onclick = async () => { if (!confirm(`تحذف «${p.name || "بدون اسم"}» نهائياً من هذا المتصفح؟ ما يمكن استرجاعه.`)) return; await DB.del(p.id); if (p.id === P.id) await newProject(); $("#projBtn").onclick(); };
      li.append(nm, dup, del); ul.append(li);
    }
    if (!$("#projDlg").open) $("#projDlg").showModal();
  };

  /* ---------------- composer ---------------- */
  const STARTERS = [
    ["مقهى", "موقع لمقهى اسمه «سنا»: واجهة رئيسية جذابة، قائمة مشروبات بالأسعار مع فلتر حسب النوع، سلة طلب تحسب المجموع، وزر واتساب يجهّز رسالة الطلب"],
    ["متجر", "متجر عطور عربي: شبكة منتجات برسوم SVG أنيقة، بحث وفلتر بالسعر والنوع، سلة تُحفظ في المتصفح، وصفحة إتمام طلب بنموذج يتحقق من البيانات"],
    ["مهام", "تطبيق مهام يومية: إضافة وتعديل وحذف، تصنيفات بألوان، فلتر الكل/المنجز/المتبقي، وضع ليلي، وكل شيء يُحفظ في المتصفح"],
    ["لعبة", "لعبة الثعبان بالعربي: نقاط وأعلى نتيجة محفوظة، سرعة تزيد تدريجياً، أزرار تحكم للجوال، وشاشة بداية ونهاية"],
    ["بورتفوليو", "موقع شخصي لمصممة: نبذة، مهارات بأشرطة، معرض أعمال بفلتر حسب النوع، ونموذج تواصل يتحقق من البريد ويعرض رسالة نجاح"],
    ["لوحة بيانات", "لوحة تحكم مبيعات ببيانات تجريبية مكتوب عليها أنها تجريبية: بطاقات أرقام، رسم خطي وأعمدة بـ canvas بدون مكتبات، وجدول قابل للفرز والبحث"],
    ["حجوزات", "صفحة حجز مواعيد لعيادة أسنان: اختيار الخدمة واليوم والوقت المتاح، نموذج بيانات بتحقق، وتأكيد الحجز مع ملخص يُحفظ في المتصفح"],
    ["حاسبة", "حاسبة تمويل شخصي: المبلغ والمدة ونسبة الربح، القسط الشهري وجدول السداد، ورسم بياني بسيط للمتبقي"],
  ];
  for (const [label, text] of STARTERS) { const b = el("button", "", label); b.type = "button"; b.title = text; b.onclick = () => build(text); $("#starters").append(b); }
  $("#composer").onsubmit = (e) => { e.preventDefault(); const t = $("#prompt").value; if (!t.trim()) return; $("#prompt").value = ""; build(t); };
  $("#prompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#composer").requestSubmit(); } });
  $("#stop").onclick = () => { if (ctrl) ctrl.abort(); };
  $("#level").onchange = () => { P.level = $("#level").value; if (P.thread.length) save(); };
  $("#enhance").onclick = async () => {
    const t = $("#prompt").value.trim();
    if (!t) { toast("اكتب فكرتك أولاً، وأنا أكمّلها"); return; }
    $("#enhance").disabled = true; const old = $("#prompt").placeholder; $("#prompt").placeholder = "…"; toast("يحسّن الوصف");
    try {
      const r = await callModel([{ role: "system", content: "Rewrite the user's idea for a website or web app as a clear, rich build brief in the SAME language as the user (Arabic stays Arabic, same dialect is fine). Include: the purpose, the pages and sections, the key features and interactions, what is saved in the browser, the visual style (palette, mood, fonts) and phone behaviour. 70 to 140 words, short lines starting with •. No questions, no preamble, no headings." }, { role: "user", content: t }], "fast", undefined, 1500);
      const out = r.text.replace(/<think>[\s\S]*?<\/think>/g, "").trim();
      if (out) { $("#prompt").value = out; $("#prompt").style.height = "auto"; $("#prompt").style.height = Math.min(innerHeight * 0.4, $("#prompt").scrollHeight + 4) + "px"; }
    } catch (e) { toast(e.message); }
    $("#enhance").disabled = busy; $("#prompt").placeholder = old;
  };

  /* ---------------- ZIP (stored, no compression: every system opens it) ---------------- */
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (b) => { let c = 0xffffffff; for (const x of b) c = CRC[(c ^ x) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function zip(files) {
    const enc = new TextEncoder(), parts = [], central = []; let offset = 0;
    for (const [path, content] of Object.entries(files)) {
      const name = enc.encode(path), data = enc.encode(content), crc = crc32(data);
      const h = new DataView(new ArrayBuffer(30));
      [[0, 0x04034b50, 4], [4, 20, 2], [6, 0x0800, 2], [8, 0, 2], [14, crc, 4], [18, data.length, 4], [22, data.length, 4], [26, name.length, 2]]
        .forEach(([o, v, n]) => (n === 4 ? h.setUint32(o, v, true) : h.setUint16(o, v, true)));
      parts.push(h.buffer, name, data);
      const c = new DataView(new ArrayBuffer(46));
      [[0, 0x02014b50, 4], [4, 20, 2], [6, 20, 2], [8, 0x0800, 2], [16, crc, 4], [20, data.length, 4], [24, data.length, 4], [28, name.length, 2], [42, offset, 4]]
        .forEach(([o, v, n]) => (n === 4 ? c.setUint32(o, v, true) : c.setUint16(o, v, true)));
      central.push(c.buffer, name);
      offset += 30 + name.length + data.length;
    }
    const size = central.reduce((s, x) => s + x.byteLength, 0), end = new DataView(new ArrayBuffer(22));
    [[0, 0x06054b50, 4], [8, Object.keys(files).length, 2], [10, Object.keys(files).length, 2], [12, size, 4], [16, offset, 4]]
      .forEach(([o, v, n]) => (n === 4 ? end.setUint32(o, v, true) : end.setUint16(o, v, true)));
    return new Blob([...parts, ...central, end.buffer], { type: "application/zip" });
  }
  $("#zip").onclick = async () => {
    if (!Object.keys(P.files).length) { toast("لا توجد ملفات بعد"); return; }
    let files = P.files;
    if (fullStack(files)) {
      try { files = await SRV.exportFiles(P.files, P.name || "wonba-app"); } catch (e) { toast(e.message); return; }
      toast("التطبيق كامل: فك الضغط وشغّل node server.js (التفاصيل في README)", 5000);
    }
    const a = document.createElement("a"); a.href = URL.createObjectURL(zip(files)); a.download = (P.name || "wonba-site") + ".zip"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  };

  /* ---------------- publishing ---------------- */
  $("#pubBtn").onclick = () => {
    if (!Object.keys(P.files).length) { toast("ابنِ موقعاً أولاً"); return; }
    const full = fullStack(P.files);
    $("#pubFull").hidden = !full; $("#pubWonba").disabled = full;
    $("#ghgo").textContent = full ? "ارفع الكود إلى GitHub" : "انشر على GitHub";
    $("#pubOut").replaceChildren(); if (P.pub && P.pub.url) linkTo($("#pubOut"), "آخر نشر: ", P.pub.url);
    $("#pubDlg").showModal();
  };
  function linkTo(box, label, url) { const a = el("a", "", url); a.href = url; a.target = "_blank"; a.rel = "noopener"; a.dir = "ltr"; box.replaceChildren(label, a); }
  $("#pubWonba").onclick = async () => {
    if (fullStack(P.files)) return;
    const b = $("#pubWonba"); b.disabled = true; $("#pubOut").textContent = "… ينشر";
    try {
      if (!API) throw new Error("الخادم غير متصل");
      const headers = { "Content-Type": "application/json" };
      const s = ls.get("wonba.session"); if (s) headers.Authorization = "Bearer " + s;
      const body = { title: (P.name || "موقع").slice(0, 120), files: P.files, html: pageHtml(P.files, "index.html", {}, false) };
      if (P.pub && P.pub.id) body.id = P.pub.id;
      const r = await fetch(API + "/api/pages", { method: "POST", headers, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.url) throw new Error((j.error && j.error.message) || "خطأ " + r.status);
      P.pub = { id: j.id, url: j.url, at: Date.now() }; save(true);
      linkTo($("#pubOut"), "منشور على: ", j.url);
      try { await navigator.clipboard.writeText(j.url); toast("نسخت الرابط"); } catch { /* clipboard off */ }
    } catch (e) { $("#pubOut").textContent = e.message; }
    b.disabled = false;
  };
  $("#ghtoken").value = ls.get("wonba.ghtoken");
  const b64 = (s) => { const b = new TextEncoder().encode(s); let x = ""; for (let i = 0; i < b.length; i += 0x8000) x += String.fromCharCode(...b.subarray(i, i + 0x8000)); return btoa(x); };
  async function gh(token, method, path, body) {
    const r = await fetch(GH + path, { method, headers: { Authorization: "Bearer " + token, Accept: "application/vnd.github+json", ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
    return { status: r.status, ok: r.ok, j: await r.json().catch(() => ({})) };
  }
  $("#ghgo").onclick = async () => {
    const token = $("#ghtoken").value.trim(), repo = ($("#ghrepo").value.trim() || P.name || "wonba-site").replace(/[^\w.-]+/g, "-");
    const say = (t) => { $("#ghout").textContent = t; };
    if (!token) { say("الصق مفتاح GitHub أولاً."); return; }
    ls.set("wonba.ghtoken", token); $("#ghgo").disabled = true;
    try {
      const me = await gh(token, "GET", "/user");
      if (!me.ok) throw new Error("مفتاح GitHub مرفوض (" + me.status + ").");
      const owner = me.j.login;
      say("… إنشاء المستودع");
      const cr = await gh(token, "POST", "/user/repos", { name: repo, description: "Built with WONBA", auto_init: true });
      if (!cr.ok && cr.status !== 422) throw new Error("تعذّر إنشاء المستودع (" + cr.status + ").");
      const full = fullStack(P.files);
      const list = Object.entries(full ? await SRV.exportFiles(P.files, P.name || repo) : P.files);
      for (const [i, [p, content]] of list.entries()) {
        say(`… رفع ${p} (${i + 1}/${list.length})`);
        const path = p.split("/").map(encodeURIComponent).join("/");
        const old = await gh(token, "GET", `/repos/${owner}/${repo}/contents/${path}`);
        const put = await gh(token, "PUT", `/repos/${owner}/${repo}/contents/${path}`, { message: "WONBA: " + p, content: b64(content), ...(old.ok && old.j.sha ? { sha: old.j.sha } : {}) });
        if (!put.ok) throw new Error(`تعذّر رفع ${p} (${put.status}).`);
      }
      if (full) { linkTo($("#ghout"), "انرفع الكود كاملاً. التطبيق يحتاج خادم Node.js لتشغيله (README يشرح الطريقة): ", `https://github.com/${owner}/${repo}`); $("#ghgo").disabled = false; return; }
      say("… تفعيل الرابط");
      const pg = await gh(token, "POST", `/repos/${owner}/${repo}/pages`, { source: { branch: "main", path: "/" } });
      if (!pg.ok && pg.status !== 409) throw new Error("انرفعت الملفات، لكن تعذّر تفعيل الرابط (" + pg.status + ").");
      linkTo($("#ghout"), "تم. الرابط يشتغل خلال دقيقة تقريباً: ", `https://${owner}.github.io/${repo}/`);
    } catch (e) { say(e.message); }
    $("#ghgo").disabled = false;
  };

  /* ---------------- what WONBA has learned from its daily self-tests ---------------- */
  function showLearning(j) {
    const last = j.history[j.history.length - 1] || {};
    const d = el("p", "sub learned"), n = j.lessons ? j.lessons.length : 0;
    const lessons = n === 1 ? "درس واحد" : n === 2 ? "درسان" : n >= 3 && n <= 10 ? `${n} دروس` : `${n} درساً`;
    d.append(`يتحسّن كل يوم: ${lessons} من اختباراته الذاتية، وآخر درجة ${last.score != null ? last.score : "—"} من 100 · `);
    const a = el("a", "", "سجل التطور"); a.href = "evolution.html"; d.append(a);
    $("#welcome").append(d);
  }

  /* ---------------- a site written in the conversation, continued here as a new project ---------------- */
  function importFromChat() {
    let j = null;
    try { j = JSON.parse(localStorage.getItem("wonba.studio.import") || "null"); localStorage.removeItem("wonba.studio.import"); } catch { return false; }
    if (!j || !j.files || !Object.keys(j.files).length || busy) return false;
    const files = {};
    for (const [p, c] of Object.entries(j.files)) { const n = norm(p); if (n && typeof c === "string") files[n] = c; }
    if (!files["index.html"]) return false;
    P = blank(); P.name = String(j.name || "").slice(0, 60); clearPick(); openPath = ""; lastIssues = []; liveErrs = [];
    commit(files, "build", "من المحادثة", "");
    P.thread.push({ r: "s", t: "فتحت الموقع اللي انكتب في المحادثة. الاستوديو يفحصه الآن؛ بعدها اطلب أي تعديل أو انشره." });
    renderAll(); showView("prev"); save(true); refreshHealth();
    if (mobile()) showPane("stage");          // on a phone the site itself first, as after a build
    return true;
  }
  addEventListener("storage", (e) => { if (e.key === "wonba.studio.import" && e.newValue) importFromChat(); });

  /* ---------------- start ---------------- */
  (async () => {
    await probeReady;
    let opened = false;
    const last = ls.get("wonba.studio.last");
    if (last) opened = await openProject(last);
    if (importFromChat()) opened = true;
    if (!opened) {
      try {                                       // the project of the older builder page, if there is one
        const old = JSON.parse(ls.get("wonba.build") || "null");
        if (old && Array.isArray(old.files) && old.files.length && !ls.get("wonba.build.moved")) {
          P = blank(); P.name = old.name || "";
          commit(Object.fromEntries(old.files.map((f) => [f.path, f.content])), "build", "من الصفحة القديمة");
          P.thread.push({ r: "s", t: "نقلت مشروعك من صفحة البناء السابقة." });
          ls.set("wonba.build.moved", "1"); save(true); opened = true;
        }
      } catch { /* nothing to move */ }
      renderAll();
      if (opened) refreshHealth();
    }
    if (DB.memoryOnly) toast("التخزين في هذا المتصفح مقفل: المشروع ما راح ينحفظ بعد إغلاق الصفحة.", 5000);
    const qp = new URLSearchParams(location.search), q = qp.get("q");
    if (q) { if (opened && Object.keys(P.files).length) await newProject(); $("#prompt").value = q; }   // a build asked for elsewhere: a new project
    started = true; setBusy(false);
    document.body.dataset.ready = "1";
    if (q && qp.get("go") === "1") { $("#prompt").value = ""; build(q); }
    else if (afterStart) { const r = afterStart; afterStart = null; build(r); }   // asked before the studio had opened
  })();

  window.WONBA_STUDIO = { parseReply, apply, replaceOnce, staticCheck, doctor, pageHtml, norm, focusFiles, fixFocus, messagesFor, needMore, apiCalls, get project() { return P; }, get server() { return live; }, get timeline() { return TL; } };
})();
