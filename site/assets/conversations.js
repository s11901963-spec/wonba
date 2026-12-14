/* WONBA conversations: every conversation has its own id, its own messages and its own context, and is kept in this
   browser (and in WONBA_Workspace/.wonba/conversations.json in the desktop app). For a signed-in person every
   conversation is also kept on their account (server tables per user), so it comes back on another device. Rename,
   delete with confirmation, search, projects, edit a sent message and send it again, regenerate the last answer, stop.
   A long conversation gets a summary (from the model through the usual path when one answers, otherwise an extract
   made without a model, and it says which), its decisions, its active and pending tasks and the files made in it.
   wonba-app.js keeps its old names (chAdd, chNew, chOpen, ...) as thin wrappers over this file; the bridge it gives in
   attach() is the only way in. For the other parts of WONBA: window.WONBA.conversations (see
   docs/systems/conversations.md). */
(() => {
  "use strict";
  const KEY0 = "wonba-conv-v2", OLD = "wonba-chats", MAX = 300, MSGS = 400, MSG_CHARS = 30000, CTX = 24, SUM_FIRST = 24, SUM_STEP = 12, KEEP = 12;
  const $ = (s, r = document) => r.querySelector(s);
  const el = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
  const ls = {
    get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
    set: (k, v) => { try { localStorage.setItem(k, v); return true; } catch { return false; } },
    del: (k) => { try { localStorage.removeItem(k); } catch { /* storage off */ } },
  };
  const now = () => Date.now();
  const newId = () => "c" + now().toString(36) + Math.random().toString(36).slice(2, 8);
  const titleOf = (t) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > 52 ? s.slice(0, 52) + "…" : (s || "محادثة"); };
  const clip = (t, n) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n) + "…" : s; };
  const Profile = () => window.WonbaProfile;

  /* the app's side (wonba-app.js gives these in attach) */
  let A = { say: () => null, show: () => {}, persist: () => {}, hist: () => [], handle: () => {}, busy: () => false, stop: () => {}, ask: null, audit: () => {}, desk: () => null };
  const C = { key: KEY0, account: "", list: [], cur: "", gone: [], draftProject: "", filter: "", tasks: new Map(), subs: new Set() };

  /* ---------------- storage ---------------- */
  const account = () => (ls.get("wonba.session") ? (ls.get("wonba.email") || "account").trim().toLowerCase() : "");
  const storeKey = (acc) => (acc ? KEY0 + ":" + acc : KEY0);
  const profileKey = (acc) => (acc ? "wonba-profile-v1:" + acc : "wonba-profile-v1");
  function fix(c) {
    return {
      id: String(c.id), title: String(c.title || "محادثة"), titled: !!c.titled, project: String(c.project || ""),
      created: Number(c.created || c.at || now()), updated: Number(c.updated || c.at || now()),
      msgs: (Array.isArray(c.msgs) ? c.msgs : []).filter((m) => m && typeof m.t === "string").map((m) => ({ r: m.r === "u" ? "u" : "a", t: m.t, ...(m.at ? { at: Number(m.at) } : {}), ...(m.err ? { err: 1 } : {}) })),
      summary: String(c.summary || ""), summary_kind: c.summary_kind === "model" || c.summary_kind === "extract" ? c.summary_kind : "", summary_upto: Number(c.summary_upto || 0),
      decisions: Array.isArray(c.decisions) ? c.decisions.slice(-20) : [],
      tasks: { active: c.tasks && c.tasks.active ? c.tasks.active : null, pending: c.tasks && Array.isArray(c.tasks.pending) ? c.tasks.pending.slice(-20) : [] },
      files: Array.isArray(c.files) ? c.files.slice(-60) : [], dirty: !!c.dirty,
    };
  }
  function read(k) {
    try { const j = JSON.parse(ls.get(k) || "null"); if (j && j.v === 2 && Array.isArray(j.list)) return j; } catch { /* broken: ignored */ }
    return null;
  }
  /* the history kept before this file (wonba-chats) becomes the first store once; the old copy stays as it was */
  function migrateOld() {
    if (ls.get("wonba-chats-moved")) return null;
    let j = null;
    try { j = JSON.parse(ls.get(OLD) || "null"); } catch { /* broken */ }
    ls.set("wonba-chats-moved", "1");
    if (!j || !Array.isArray(j.list) || !j.list.length) return null;
    return { v: 2, cur: j.cur || "", gone: [], list: j.list.map((c) => ({ ...c, titled: false, created: c.at, updated: c.at })) };
  }
  function load() {
    C.account = account(); C.key = storeKey(C.account);
    let j = read(C.key);
    if (!j) {
      const g = C.account ? (read(KEY0) || migrateOld()) : migrateOld();
      if (g) { j = g; if (C.account) { j.list.forEach((c) => { c.dirty = true; }); ls.del(KEY0); } }
    }
    j = j || { v: 2, cur: "", list: [], gone: [] };
    C.list = j.list.map(fix); C.cur = j.cur || ""; C.gone = Array.isArray(j.gone) ? j.gone : [];
    const h = A.hist() || [];
    if (!C.list.length && h.length) {                 // the one chat kept before any history existed
      const c = fix({ id: newId(), title: titleOf(h.find((m) => m.role === "user")?.content), msgs: h.map((m) => ({ r: m.role === "user" ? "u" : "a", t: String(m.content || "") })) });
      C.list.push(c); C.cur = c.id;
    }
    if (Profile()) {
      const pk = profileKey(C.account);
      if (C.account && !ls.get(pk) && ls.get(profileKey(""))) { ls.set(pk, ls.get(profileKey(""))); ls.del(profileKey("")); }
      Profile().useStore(pk);
    }
    monitor.restore();
    save(); bar();
    if (C.account) setTimeout(() => sync.pull(), 50);
  }
  let deskT = 0;
  function save(dirtyId) {
    if (dirtyId) { const c = find(dirtyId); if (c) { c.dirty = true; sync.soon(); } }
    const data = { v: 2, cur: C.cur, list: C.list.slice(0, MAX), gone: C.gone.slice(-300) };
    let text = JSON.stringify(data), kept = data.list.length;
    for (let i = 0; i < 8 && !ls.set(C.key, text); i++) {       // the browser's storage is full: the newest are kept here
      kept = Math.max(3, Math.floor(kept * 0.7)); text = JSON.stringify({ ...data, list: data.list.slice(0, kept) });
    }
    if (kept < data.list.length) monitor.fail("persist", "مساحة المتصفح امتلأت؛ حُفظت أحدث " + kept + " من " + data.list.length + " محادثة هنا", { kept, total: data.list.length });
    ls.set("wonba-conv-last", JSON.stringify({ key: C.key, cur: C.cur, n: cur()?.msgs.length || 0 }));
    monitor.persisted();
    const d = A.desk();
    if (d) { clearTimeout(deskT); deskT = setTimeout(() => d.fs.writeFile(d.dir + "/conversations.json", JSON.stringify(data), "utf8").catch((e) => monitor.fail("persist", "تعذّر حفظ نسخة المحادثات على الجهاز", { error: String(e && e.message || e) })), 400); }
    for (const f of C.subs) { try { f(); } catch { /* a listener's own error */ } }
  }
  const find = (id) => C.list.find((c) => c.id === id) || null;
  const cur = () => find(C.cur);
  function ensure() {
    if (!C.cur) C.cur = newId();
    let c = find(C.cur);
    if (!c) { c = fix({ id: C.cur, project: C.draftProject, created: now(), updated: now(), msgs: [] }); C.list.unshift(c); }
    return c;
  }
  const context = (c) => c.msgs.filter((m) => !m.err).slice(-CTX).map((m) => ({ role: m.r === "u" ? "user" : "assistant", content: m.t.slice(0, 3000) }));

  /* ---------------- messages ---------------- */
  const DECIDED = /(قررنا|قررت|قرّرنا|قرّرت|اتفقنا|سنستخدم|سنعتمد|اعتمدنا|اخترنا|اخترت|نستخدم\s|بنستخدم|راح نستخدم|\bwe decided\b|\bdecided to\b|\bwe(?:'ll| will) use\b|\blet'?s use\b|\bwe chose\b|\bgoing with\b)/iu;
  const LATER = /(لاحقاً|لاحقا|بعدين|في وقت لاحق|\bTODO\b|\blater\b|\bnext step\b|الخطوة التالية)/iu;
  function notice(c, m, i) {
    for (const s of m.t.split(/(?<=[.!?؟\n])\s+/u).slice(0, 40)) {
      if (DECIDED.test(s) && s.length < 400) { c.decisions.push({ text: clip(s, 200), from: "extract", at: m.at || now(), i }); c.decisions = c.decisions.slice(-20); break; }
    }
    if (m.r === "u" && LATER.test(m.t)) { c.tasks.pending.push({ text: clip(m.t, 160), why: "later", at: m.at || now() }); c.tasks.pending = c.tasks.pending.slice(-20); }
  }
  /* role: "u" or "a"; cid: the conversation the message belongs to (the one it was asked in); extra.err: an error line */
  function add(role, text, cid, extra = {}) {
    text = String(text ?? "");
    if (!text.trim()) return cid || C.cur;
    let c = cid ? find(cid) : null;
    if (!c) {
      if (cid && cid !== C.cur) { monitor.fail("isolation", "وصل رد لمحادثة حُذفت أثناء كتابته؛ لم يُضف لأي محادثة أخرى", { conversation: cid }); return cid; }
      c = ensure();
    }
    const m = { r: role === "u" ? "u" : "a", t: text.slice(0, MSG_CHARS), at: now() };
    if (extra.err) m.err = 1;
    c.msgs.push(m);
    if (c.msgs.length > MSGS) c.msgs = c.msgs.slice(-MSGS);
    if (!c.titled && m.r === "u" && c.msgs.filter((x) => x.r === "u").length === 1) c.title = titleOf(text);
    c.updated = m.at;
    if (m.r === "u") c.tasks.active = { text: clip(text, 200), at: m.at };
    else if (c.tasks.active) {
      if (m.err) { c.tasks.pending.push({ text: c.tasks.active.text, why: extra.stopped ? "stopped" : "failed", at: m.at }); c.tasks.pending = c.tasks.pending.slice(-20); }
      c.tasks.active = null;
    }
    if (!m.err) notice(c, m, c.msgs.length - 1);
    C.list = [c, ...C.list.filter((x) => x !== c)];
    if (m.r === "u" && Profile()) Profile().observe(text, c.id);
    if (m.r === "a" && c.id === C.cur) A.hist(context(c));
    save(c.id);
    monitor.isolation(c, m);
    later(() => { decorate(); bar(); if ($("#chats")?.classList.contains("sel")) render(); });
    if (m.r === "a" && !m.err) summarize(c);
    return c.id;
  }
  function clearView() { const box = $("#msgs"); if (box) [...box.children].forEach((n) => { if (n.id !== "hero") n.remove(); }); }
  function goChat() { if (window.WonbaShell) window.WonbaShell.go("chat/chat"); else A.show("chat"); }
  function open(id, quiet) {
    const c = find(id);
    if (!c) return false;
    C.cur = id; save(); clearView();
    document.body.classList.toggle("started", c.msgs.length > 0);
    for (const m of c.msgs) A.say(m.t, m.r === "u" ? "u" : m.err ? "t bad" : "");
    A.hist(context(c)); A.persist();
    decorate(); bar();
    if ($("#chats")?.classList.contains("sel")) render();
    if (!quiet) goChat();
    return true;
  }
  function newChat(opts = {}) {
    const c = cur();
    if (c && !c.msgs.length) C.list = C.list.filter((x) => x !== c);          // an empty one is not kept
    C.cur = newId();
    C.draftProject = opts.project != null ? String(opts.project) : (C.filter && C.filter !== "-" ? C.filter : "");
    save(); clearView(); A.hist([]); A.persist();
    document.body.classList.remove("started");
    bar(); if ($("#chats")?.classList.contains("sel")) render();
    if (!opts.quiet) { goChat(); setTimeout(() => $("#inp")?.focus(), 0); }
    return C.cur;
  }
  function rename(id, t) {
    const c = find(id), v = String(t || "").replace(/\s+/g, " ").trim().slice(0, 80);
    if (!c || !v) return false;
    c.title = v; c.titled = true; c.updated = now(); save(c.id); bar(); render();
    return true;
  }
  function remove(id) {
    const c = find(id);
    if (!c) return false;
    C.list = C.list.filter((x) => x !== c);
    C.gone.push({ id, at: now() });
    if (C.cur === id) { C.cur = ""; clearView(); A.hist([]); A.persist(); document.body.classList.remove("started"); }
    save(); sync.soon(); bar(); render();
    return true;
  }
  const cleanProject = (p) => String(p || "").replace(/\s+/g, " ").trim().slice(0, 60);
  function setProject(id, p) {
    const v = cleanProject(p), c = find(id);
    if (!c) { if (id === C.cur) { C.draftProject = v; bar(); return true; } return false; }
    c.project = v; c.updated = now(); save(c.id); bar(); render();
    return true;
  }
  const projects = () => [...new Set([...C.list.map((c) => c.project).filter(Boolean), ...(C.draftProject ? [C.draftProject] : [])])].sort((a, b) => a.localeCompare(b, "ar"));
  function truncate(id, i) {
    const c = find(id);
    if (!c) return false;
    c.msgs = c.msgs.slice(0, Math.max(0, i));
    c.decisions = c.decisions.filter((d) => d.i == null || d.i < i);
    if (c.summary_upto > c.msgs.length) { c.summary = ""; c.summary_kind = ""; c.summary_upto = 0; }
    c.tasks.active = null; c.updated = now();
    save(c.id);
    if (id === C.cur) open(id, true);
    return true;
  }
  /* edit a sent message: everything from it on is removed, then the new text is sent in its place */
  function edit(i, text) {
    const c = cur(), t = String(text || "").trim();
    if (!c || !t || A.busy() || !c.msgs[i] || c.msgs[i].r !== "u") return false;
    truncate(c.id, i); A.handle(t);
    return true;
  }
  /* a new answer to the last question: the old answer is removed and the question is asked again */
  function regenerate() {
    const c = cur();
    if (!c || A.busy()) return false;
    let i = c.msgs.length - 1;
    while (i >= 0 && c.msgs[i].r !== "u") i--;
    if (i < 0) return false;
    const t = c.msgs[i].t;
    truncate(c.id, i); A.handle(t);
    return true;
  }
  function meta(id, m = {}) {
    const c = find(id);
    if (!c) return false;
    if (Array.isArray(m.files)) { const have = new Set(c.files.map((f) => f.path)); for (const p of m.files) if (p && !have.has(String(p))) { c.files.push({ path: String(p).slice(0, 300), at: now() }); have.add(String(p)); } c.files = c.files.slice(-60); }
    if (Array.isArray(m.decisions)) for (const d of m.decisions) c.decisions.push({ text: clip(d, 200), from: m.from || "app", at: now() });
    if (Array.isArray(m.pending_tasks)) for (const t of m.pending_tasks) c.tasks.pending.push({ text: clip(t, 160), why: m.from || "app", at: now() });
    if (m.active_task !== undefined) c.tasks.active = m.active_task ? { text: clip(m.active_task, 200), at: now() } : null;
    c.decisions = c.decisions.slice(-20); c.tasks.pending = c.tasks.pending.slice(-20); c.updated = now();
    save(c.id); bar();
    return true;
  }

  /* ---------------- summaries ---------------- */
  function extract(msgs) {
    const u = msgs.filter((m) => m.r === "u" && !m.err), lines = [];
    if (u[0]) lines.push("بداية المحادثة: " + clip(u[0].t, 220));
    const asks = u.slice(1).slice(-6).map((m) => "- " + clip(m.t, 140));
    if (asks.length) lines.push("طلبات بعدها:\n" + asks.join("\n"));
    const lastA = [...msgs].reverse().find((m) => m.r === "a" && !m.err);
    if (lastA) lines.push("آخر رد في هذا الجزء: " + clip(lastA.t, 220));
    return lines.join("\n");
  }
  const busySum = new Set();
  function summarize(c, force) {
    const n = c.msgs.length, upto = n - KEEP;        // the last KEEP messages go to the model as they are
    if (!force && (n < SUM_FIRST || (c.summary_upto > 0 && upto - c.summary_upto < SUM_STEP))) return;
    if (upto <= 0) return;
    c.summary = extract(c.msgs.slice(0, upto)); c.summary_kind = "extract"; c.summary_upto = upto; c.updated = now();
    save(c.id);
    if (!A.ask || busySum.has(c.id)) return;
    busySum.add(c.id);
    const transcript = c.msgs.slice(0, upto).filter((m) => !m.err).map((m) => (m.r === "u" ? "المستخدم: " : "WONBA: ") + clip(m.t, 1200)).join("\n").slice(-12000);
    const ask = [{ role: "system", content: "Summarize the conversation below for WONBA's memory. Reply with JSON only: {\"summary\": \"...\", \"decisions\": [\"...\"], \"pending_tasks\": [\"...\"]}. Write in the conversation's language (Arabic if it is Arabic). summary: at most 120 words. decisions: technical or practical choices that were agreed. pending_tasks: things asked for and not done yet. Use only what the conversation says." },
      { role: "user", content: transcript }];
    Promise.resolve().then(() => A.ask(ask)).then((txt) => {
      const j = parseJson(txt);
      const live = find(c.id);
      if (!live || !j || typeof j.summary !== "string" || !j.summary.trim() || live.summary_upto !== upto) return;
      live.summary = clip(j.summary, 1500); live.summary_kind = "model";
      for (const d of (Array.isArray(j.decisions) ? j.decisions : []).slice(0, 8)) if (typeof d === "string" && d.trim()) live.decisions.push({ text: clip(d, 200), from: "model", at: now() });
      for (const t of (Array.isArray(j.pending_tasks) ? j.pending_tasks : []).slice(0, 8)) if (typeof t === "string" && t.trim()) live.tasks.pending.push({ text: clip(t, 160), why: "model", at: now() });
      live.decisions = live.decisions.slice(-20); live.tasks.pending = live.tasks.pending.slice(-20); live.updated = now();
      save(live.id); bar();
    }).catch((e) => monitor.note("summary", "لم يصل ملخص من النموذج؛ بقي الملخص المستخرج", { error: String(e && e.message || e).slice(0, 200) }))
      .finally(() => busySum.delete(c.id));
  }
  function parseJson(t) {
    const s = String(t || ""), a = s.indexOf("{"), b = s.lastIndexOf("}");
    if (a < 0 || b <= a) return null;
    try { return JSON.parse(s.slice(a, b + 1)); } catch { return null; }
  }
  /* what goes to the model with every message: the working context and this conversation's memory */
  function note() {
    const parts = [], p = Profile() ? Profile().instruction() : "", c = cur();
    if (p) parts.push(p);
    if (c) {
      if (c.project) parts.push(`This conversation belongs to the user's project "${c.project}".`);
      if (c.summary && c.msgs.length > KEEP) parts.push(`Earlier in this conversation (${c.summary_kind === "model" ? "summary written by the model" : "extract made without a model"}):\n${c.summary.slice(0, 1500)}`);
      if (c.decisions.length) parts.push("Decisions already made in this conversation: " + c.decisions.slice(-8).map((d) => d.text).join(" | "));
      if (c.tasks.pending.length) parts.push("Pending tasks in this conversation: " + c.tasks.pending.slice(-6).map((t) => t.text).join(" | "));
    }
    return parts.length ? "\n\n" + parts.join("\n") : "";
  }

  /* ---------------- the account: every conversation on the server too (signed-in people only) ---------------- */
  const sync = (() => {
    let t = 0, running = false, again = false, lastPull = 0, status = "";
    const api = () => (window.WONBA_API || "").replace(/\/+$/, "");
    async function call(method, path, body) {
      const tok = ls.get("wonba.session");
      if (!tok || !api()) throw Object.assign(new Error("signed out"), { status: 401 });
      const r = await fetch(api() + path, { method, headers: { Authorization: "Bearer " + tok, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw Object.assign(new Error((j.error && j.error.message) || "HTTP " + r.status), { status: r.status });
      return j;
    }
    const wire = (c) => ({ id: c.id, title: c.title, titled: c.titled, project: c.project, created: c.created, updated: c.updated,
      summary: c.summary, summary_kind: c.summary_kind, summary_upto: c.summary_upto,
      meta: { decisions: c.decisions, tasks: c.tasks, files: c.files }, messages: c.msgs.map((m) => ({ role: m.r === "u" ? "user" : "assistant", content: m.t, at: m.at || null, err: !!m.err })) });
    const unwire = (s) => fix({ id: s.id, title: s.title, titled: s.titled, project: s.project, created: s.created, updated: s.updated, summary: s.summary, summary_kind: s.summary_kind,
      summary_upto: s.summary_upto, decisions: s.meta && s.meta.decisions, tasks: s.meta && s.meta.tasks, files: s.meta && s.meta.files,
      msgs: (s.messages || []).map((m) => ({ r: m.role === "user" ? "u" : "a", t: m.content, at: m.at, err: m.err })) });
    function soon() { if (!C.account) return; clearTimeout(t); t = setTimeout(push, 1200); }
    async function push() {
      if (!C.account) return;
      if (running) { again = true; return; }
      running = true;
      try {
        if (C.gone.length) {
          const ids = C.gone.map((g) => g.id).slice(0, 100);
          await call("POST", "/api/conversations/delete", { ids });
          C.gone = C.gone.filter((g) => !ids.includes(g.id)); save();
        }
        for (let round = 0; round < 30; round++) {
          const dirty = C.list.filter((c) => c.dirty && c.msgs.length).slice(0, 8);
          if (!dirty.length) break;
          const sent = new Map(dirty.map((c) => [c.id, c.updated]));
          const r = await call("POST", "/api/conversations/sync", { items: dirty.map(wire) });
          for (const s of r.saved || []) { const c = find(s.id); if (c && c.updated === sent.get(s.id)) c.dirty = false; }
          for (const s of r.refused || []) { const c = find(s.id); if (c) c.dirty = false; monitor.fail("sync", "رفض الخادم حفظ محادثة: " + s.reason, s); }
          if ((r.stale || []).length) await fetchFull(r.stale);
          save();
          monitor.synced(r);
        }
        setStatus("ok");
      } catch (e) {
        setStatus(e.status === 401 ? "signed-out" : "error");
        if (e.status !== 401) monitor.fail("sync", "تعذّر حفظ المحادثات على الحساب الآن؛ ستُحفظ عند الاتصال", { error: String(e.message).slice(0, 200) });
      } finally {
        running = false;
        if (again) { again = false; soon(); }
      }
    }
    async function fetchFull(ids) {
      for (let i = 0; i < ids.length; i += 40) {
        let want = ids.slice(i, i + 40);
        for (let k = 0; k < 10 && want.length; k++) {
          const r = await call("POST", "/api/conversations/get", { ids: want });
          for (const s of r.items || []) {
            const local = find(s.id), c = unwire(s);
            if (local && local.dirty && local.updated > c.updated) continue;     // this browser has the newer copy
            if (local) Object.assign(local, c); else C.list.push(c);
          }
          want = r.more || [];
        }
      }
      C.list.sort((a, b) => b.updated - a.updated);
      save();
      if (C.cur && find(C.cur) && !A.busy()) open(C.cur, true);
    }
    async function pull() {
      if (!C.account || running) return;
      lastPull = now();
      try {
        const r = await call("GET", "/api/conversations");
        const gone = new Set((r.deleted || []).map((d) => d.id));
        if (gone.size) {
          const before = C.list.length;
          C.list = C.list.filter((c) => !gone.has(c.id) || (c.dirty && c.updated > (r.deleted.find((d) => d.id === c.id)?.at || 0)));
          if (C.list.length !== before) { if (C.cur && !find(C.cur)) { C.cur = ""; clearView(); A.hist([]); } save(); }
        }
        const mine = new Map(C.list.map((c) => [c.id, c])), goneHere = new Set(C.gone.map((g) => g.id));
        const need = (r.items || []).filter((s) => !goneHere.has(s.id) && (!mine.has(s.id) || s.updated > mine.get(s.id).updated)).map((s) => s.id);
        const onServer = new Set((r.items || []).map((s) => s.id));
        for (const c of C.list) if (!onServer.has(c.id) && c.msgs.length) c.dirty = true;
        if (need.length) await fetchFull(need);
        await profileSync();
        setStatus("ok");
        push();
        render(); bar();
      } catch (e) {
        setStatus(e.status === 401 ? "signed-out" : "error");
        if (e.status !== 401) monitor.fail("sync", "تعذّر جلب المحادثات من الحساب", { error: String(e.message).slice(0, 200) });
      }
    }
    async function profileSync() {
      const P = Profile();
      if (!P) return;
      const r = await call("GET", "/api/profile");
      const mine = P.state();
      if (r.profile && Number(r.profile.updated || 0) > Number(mine.updated || 0)) P.replace(r.profile);
      else if (Number(mine.updated || 0) > Number((r.profile && r.profile.updated) || 0)) await call("POST", "/api/profile", { profile: mine });
    }
    let pt = 0;
    function profileSoon() { if (!C.account) return; clearTimeout(pt); pt = setTimeout(() => call("POST", "/api/profile", { profile: Profile().state() }).catch((e) => monitor.fail("sync", "تعذّر حفظ سياق العمل على الحساب", { error: String(e.message).slice(0, 200) })), 1500); }
    function setStatus(s) { status = s; const n = $("#cvSync"); if (n) n.textContent = statusText(); }
    function statusText() {
      if (!C.account) return "محفوظة في هذا المتصفح فقط. سجّل الدخول لتُحفظ على حسابك وتصل إليها من أي جهاز.";
      if (status === "error") return "محفوظة في هذا المتصفح. تعذّر الوصول إلى حسابك الآن، وستُحفظ عليه عند الاتصال.";
      if (status === "signed-out") return "انتهت جلسة الدخول. سجّل الدخول من جديد لتُحفظ على حسابك.";
      return "محفوظة في هذا المتصفح وعلى حسابك.";
    }
    async function deleteAll() {
      if (C.account) await call("POST", "/api/conversations/delete", { all: true, confirm: "delete-all" });
      C.list = []; C.gone = []; C.cur = ""; clearView(); A.hist([]); A.persist(); document.body.classList.remove("started");
      save(); render(); bar();
    }
    async function exportAll() {
      let items;
      if (C.account) { try { items = (await call("GET", "/api/conversations/export")).items; } catch (e) { monitor.fail("sync", "تعذّر التصدير من الحساب؛ صُدّرت نسخة هذا المتصفح", { error: String(e.message).slice(0, 200) }); } }
      items = items || C.list.map(wire);
      return { app: "WONBA", kind: "conversations", exported: new Date().toISOString(), account: C.account || null, items };
    }
    return { soon, push, pull, call, deleteAll, exportAll, statusText, profileSoon, get lastPull() { return lastPull; } };
  })();

  /* ---------------- conversation checks (System 5): persistence, isolation, restore, the account copy ---------------- */
  const monitor = (() => {
    const KEY = "wonba-conv-monitor";
    let st = { checks: {}, failures: [] };
    try { const j = JSON.parse(ls.get(KEY) || "null"); if (j && j.checks) st = j; } catch { /* fresh */ }
    let wt = 0;
    const keep = () => { clearTimeout(wt); wt = setTimeout(() => ls.set(KEY, JSON.stringify(st)), 300); };
    const ok = (k) => { const c = st.checks[k] || (st.checks[k] = { ok: 0, fail: 0, last: 0 }); c.ok++; c.last = now(); keep(); };
    function fail(k, msg, evidence) {
      const c = st.checks[k] || (st.checks[k] = { ok: 0, fail: 0, last: 0 }); c.fail++; c.last = now();
      st.failures.push({ at: now(), check: k, message: msg, evidence: evidence || null }); st.failures = st.failures.slice(-50); keep();
      try { A.audit("conv_check_failed", k + ": " + msg + (evidence ? " " + JSON.stringify(evidence).slice(0, 400) : "")); } catch { /* audit off */ }
    }
    function note(k, msg, evidence) { st.failures.push({ at: now(), check: k, message: msg, evidence: evidence || null, note: true }); st.failures = st.failures.slice(-50); keep(); }
    /* the store read back right after it was written has the open conversation with all its messages */
    function persisted() {
      const j = read(C.key), c = cur();
      if (!c) return;
      const back = j && j.list.find((x) => x.id === c.id);
      if (back && back.msgs.length === c.msgs.length && (back.msgs.at(-1)?.t || "") === (c.msgs.at(-1)?.t || "")) ok("persist");
      else if (j && j.list.length >= Math.min(MAX, C.list.length)) fail("persist", "المحادثة المفتوحة لم تُقرأ كما كُتبت", { conversation: c.id, wrote: c.msgs.length, read: back ? back.msgs.length : null });
    }
    /* a message lands in the conversation it was asked in, and the model's context holds only that conversation */
    function isolation(c, m) {
      const others = C.list.filter((x) => x !== c && x.msgs.includes(m));
      const ctx = c.id === C.cur ? A.hist() || [] : [];
      const texts = new Set(c.msgs.map((x) => x.t.slice(0, 3000)));
      const stray = ctx.filter((h) => !texts.has(String(h.content)));
      if (others.length || stray.length) fail("isolation", "رسالة خارج محادثتها", { conversation: c.id, in_others: others.map((x) => x.id), stray: stray.map((h) => clip(h.content, 80)) });
      else ok("isolation");
    }
    /* after a reload the conversation that was open is open again with the same number of messages */
    function restore() {
      let last = null;
      try { last = JSON.parse(ls.get("wonba-conv-last") || "null"); } catch { /* none */ }
      if (!last || last.key !== C.key || !last.cur) return;
      const c = find(last.cur);
      if (!c && last.n === 0) return;
      if (c && c.msgs.length === last.n) ok("restore");
      else fail("restore", "المحادثة المفتوحة قبل إعادة التحميل لم تعد كما كانت", { conversation: last.cur, before: last.n, after: c ? c.msgs.length : null });
    }
    let rounds = 0;
    /* the account copy: now and then one saved conversation is read back from the server and compared */
    async function synced(r) {
      rounds++;
      const s = (r.saved || [])[0];
      if (!s || (rounds > 1 && rounds % 10 !== 0)) return;
      const c = find(s.id);
      if (!c) return;
      try {
        const back = await sync.call("POST", "/api/conversations/get", { ids: [s.id] });
        const it = (back.items || [])[0];
        if (it && it.messages.length === c.msgs.length && (it.messages.at(-1)?.content || "") === (c.msgs.at(-1)?.t || "")) ok("server");
        else if (it && it.updated >= c.updated) fail("server", "النسخة على الحساب لا تطابق هذا المتصفح", { conversation: c.id, here: c.msgs.length, server: it ? it.messages.length : null });
      } catch (e) { fail("server", "تعذّر قراءة المحادثة من الحساب", { error: String(e.message).slice(0, 200) }); }
    }
    return { ok, fail, note, persisted, isolation, restore, synced, report: () => JSON.parse(JSON.stringify(st)), clear: () => { st = { checks: {}, failures: [] }; keep(); } };
  })();

  /* ---------------- the view: a bar over the conversation, edit and regenerate, the list ---------------- */
  let lt = 0;
  const later = (f) => { clearTimeout(lt); lt = setTimeout(f, 0); };
  const ic = (n) => (window.WI ? window.WI(n) : "");
  function bar() {
    const chat = $("#chat");
    if (!chat) return;
    let b = $("#cvBar");
    if (!b) {
      b = el("div"); b.id = "cvBar";
      const t = el("button", "cv-title"); t.type = "button"; t.id = "cvTitle"; t.title = "إعادة تسمية المحادثة";
      t.onclick = () => startRename(t);
      const p = el("select"); p.id = "cvProject"; p.title = "المشروع";
      p.onchange = () => {
        if (p.value === "+") {
          const v = cleanProject(prompt("اسم المشروع") || "");
          if (v) setProject(C.cur || newChat({ quiet: true }), v); else bar();
          return;
        }
        setProject(C.cur || newChat({ quiet: true }), p.value);
      };
      const info = el("button", "cv-info"); info.type = "button"; info.id = "cvInfo"; info.innerHTML = ic("list") + "<span>ذاكرة المحادثة</span>";
      info.onclick = () => { const m = $("#cvMem"); m.hidden = !m.hidden; info.setAttribute("aria-expanded", String(!m.hidden)); memView(); };
      const nw = el("button", "cv-new"); nw.type = "button"; nw.id = "cvNew"; nw.innerHTML = ic("plus") + "<span>محادثة جديدة</span>";
      nw.onclick = () => newChat();
      b.append(t, p, el("span", "hsp"), info, nw);
      const mem = el("div"); mem.id = "cvMem"; mem.hidden = true;
      chat.prepend(b); b.after(mem);
    }
    const c = cur();
    const t = $("#cvTitle"); t.textContent = c ? c.title : "محادثة جديدة"; t.disabled = !c; t.dir = "auto";
    const p = $("#cvProject"), val = c ? c.project : C.draftProject;
    p.replaceChildren(new Option("بدون مشروع", ""), ...projects().map((x) => new Option(x, x)), new Option("مشروع جديد…", "+"));
    p.value = val || "";
    $("#cvInfo").hidden = !c || !c.msgs.length;
    if (!$("#cvMem").hidden) memView();
  }
  function startRename(btn) {
    const c = cur();
    if (!c) return;
    const f = el("form", "cv-rename"), i = el("input"); i.value = c.title; i.maxLength = 80; i.dir = "auto"; i.setAttribute("aria-label", "اسم المحادثة");
    const ok = el("button", "yes", "حفظ"), no = el("button", "", "إلغاء"); no.type = "button";
    f.append(i, ok, no); btn.hidden = true; btn.after(f); i.select();
    const done = () => { f.remove(); btn.hidden = false; };
    f.onsubmit = (e) => { e.preventDefault(); rename(c.id, i.value); done(); };
    no.onclick = done; i.onkeydown = (e) => { if (e.key === "Escape") done(); };
  }
  function memView() {
    const box = $("#cvMem"), c = cur();
    if (!box || !c) return;
    box.replaceChildren();
    const sec = (h, items, empty) => { const s = el("div", "cv-sec"); s.append(el("b", "", h)); if (items.length) { const ul = el("ul"); for (const x of items) { const li = el("li", "", x); li.dir = "auto"; ul.append(li); } s.append(ul); } else s.append(el("span", "cv-mute", empty)); box.append(s); };
    const s = el("div", "cv-sec"); s.append(el("b", "", "الملخص"));
    if (c.summary) { s.append(el("span", "cv-kind", c.summary_kind === "model" ? "كتبه النموذج" : "مستخرج من الرسائل دون نموذج")); const p = el("p", "", c.summary); p.dir = "auto"; s.append(p); }
    else s.append(el("span", "cv-mute", `يُكتب الملخص حين تصل المحادثة إلى ${SUM_FIRST} رسالة. الآن ${c.msgs.length}`));
    box.append(s);
    sec("قرارات", c.decisions.slice(-8).reverse().map((d) => d.text + (d.from === "model" ? " (من النموذج)" : "")), "لا توجد قرارات مسجلة بعد");
    sec("مهام", [...(c.tasks.active ? ["يعمل عليها الآن: " + c.tasks.active.text] : []), ...c.tasks.pending.slice(-6).reverse().map((t) => "معلقة: " + t.text + (t.why === "stopped" ? " (أُوقفت)" : t.why === "failed" ? " (تعذّرت)" : ""))], "لا توجد مهام معلقة");
    sec("ملفات المحادثة", c.files.slice(-10).reverse().map((f) => f.path), "لم تُنشأ ملفات في هذه المحادثة");
  }
  function decorate() {
    const box = $("#msgs"), c = cur();
    if (!box) return;
    box.querySelectorAll(":scope > .cv-tail").forEach((n) => n.remove());
    if (!c) return;
    const bubbles = [...box.querySelectorAll(":scope > .m.u")], idx = [];
    c.msgs.forEach((m, i) => { if (m.r === "u") idx.push(i); });
    const off = bubbles.length - idx.length;
    bubbles.forEach((b, k) => {
      const i = idx[k - off];
      if (i === undefined) return;
      b.dataset.i = String(i);
      let act = b.nextElementSibling;
      if (!act || !act.classList.contains("cv-act")) {
        act = el("div", "cv-act");
        const e = el("button", "", "تعديل"); e.type = "button"; e.title = "تعديل الرسالة وإرسالها من جديد";
        e.onclick = () => startEdit(b, act);
        act.append(e); b.after(act);
      }
      act.querySelector("button").disabled = A.busy();
    });
    const last = c.msgs[c.msgs.length - 1];
    if (last && last.r === "a" && !A.busy()) {
      const row = el("div", "cv-tail"), r = el("button", "", "إعادة توليد الرد"); r.type = "button"; r.id = "cvRegen";
      r.innerHTML = ic("reload") + "<span>إعادة توليد الرد</span>";
      r.onclick = () => regenerate();
      row.append(r); box.append(row);
    }
  }
  function startEdit(b, act) {
    const c = cur(), i = Number(b.dataset.i);
    if (!c || A.busy() || !c.msgs[i]) return;
    const f = el("form", "cv-edit"), ta = el("textarea"); ta.value = c.msgs[i].t; ta.dir = "auto"; ta.rows = Math.min(8, Math.max(2, ta.value.split("\n").length));
    ta.setAttribute("aria-label", "نص الرسالة");
    const send = el("button", "yes", "إرسال"), no = el("button", "", "إلغاء"); no.type = "button";
    const row = el("div", "row"); row.append(send, no);
    f.append(ta, el("small", "cv-mute", "يُحذف ما بعد هذه الرسالة في المحادثة، ثم تُرسل بنصها الجديد"), row);
    b.hidden = true; act.hidden = true; act.after(f); ta.focus();
    f.onsubmit = (e) => { e.preventDefault(); const t = ta.value.trim(); if (!t) return; f.remove(); if (!edit(i, t)) { b.hidden = false; act.hidden = false; } };
    no.onclick = () => { f.remove(); b.hidden = false; act.hidden = false; };
  }
  /* the stop button beside send while an answer is being written */
  function stopButton() {
    const send = $("#send");
    if (!send || $("#cvStop")) return;
    const s = el("button", "cv-stop"); s.type = "button"; s.id = "cvStop"; s.hidden = true; s.innerHTML = ic("stop") + "<span>إيقاف الرد</span>";
    s.onclick = () => { A.stop(); s.disabled = true; };
    send.before(s);
    new MutationObserver(() => { const busy = send.disabled; s.hidden = !busy; s.disabled = false; decorate(); }).observe(send, { attributes: true, attributeFilter: ["disabled"] });
  }
  function render() {
    const box = $("#chList");
    if (!box) return;
    tools();
    const q = (($("#chQ") && $("#chQ").value) || "").trim().toLowerCase(), f = C.filter;
    const rows = C.list.filter((c) => c.msgs.length && (!f || (f === "-" ? !c.project : c.project === f))
      && (!q || c.title.toLowerCase().includes(q) || c.project.toLowerCase().includes(q) || c.msgs.some((m) => m.t.toLowerCase().includes(q))));
    box.replaceChildren(...rows.map((c) => {
      const r = el("div", "ch" + (c.id === C.cur ? " cur" : "")), tt = el("div", "tt"), b = el("b", "", c.title);
      r.dataset.id = c.id; b.dir = "auto";
      const sm = el("small", "", `${when(c.updated)} · ${c.msgs.length} رسالة`);
      if (c.project) { const pj = el("span", "cv-tag", c.project); pj.dir = "auto"; sm.prepend(pj); }
      tt.append(b, sm);
      const acts = el("div", "cv-row-acts");
      const rn = el("button", "ren", "إعادة تسمية"); rn.type = "button";
      rn.onclick = (e) => { e.stopPropagation(); const v = prompt("اسم المحادثة", c.title); if (v != null) rename(c.id, v); };
      const pj = el("button", "prj", "المشروع"); pj.type = "button";
      pj.onclick = (e) => { e.stopPropagation(); const v = prompt("اسم المشروع (اتركه فارغاً لإزالته)", c.project); if (v != null) setProject(c.id, v); };
      const del = el("button", "del", "حذف"); del.type = "button"; del.title = "حذف المحادثة";
      del.onclick = (e) => {
        e.stopPropagation();
        if (del.dataset.sure) { remove(c.id); return; }
        del.dataset.sure = "1"; del.textContent = "متأكد؟ اضغط مرة أخرى"; del.classList.add("no");
        setTimeout(() => { if (del.isConnected) { delete del.dataset.sure; del.textContent = "حذف"; del.classList.remove("no"); } }, 3500);
      };
      acts.append(rn, pj, del);
      r.append(tt, acts); r.onclick = () => open(c.id);
      return r;
    }));
    const empty = $("#chEmpty");
    if (empty) { empty.hidden = rows.length > 0; empty.textContent = C.list.some((c) => c.msgs.length) ? "لا توجد محادثات تطابق البحث." : "لا توجد محادثات محفوظة بعد. كل محادثة تبدأها تُحفظ هنا تلقائياً."; }
    const sy = $("#cvSync"); if (sy) sy.textContent = sync.statusText();
  }
  function when(at) {
    const d = new Date(at), n = new Date();
    try { return d.toDateString() === n.toDateString() ? "اليوم " + d.toLocaleTimeString("ar", { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString("ar", { day: "numeric", month: "long", year: d.getFullYear() === n.getFullYear() ? undefined : "numeric" }); }
    catch { return d.toLocaleString(); }
  }
  /* the list's tools: a project filter, where the conversations are kept, export and delete all */
  function tools() {
    const bar0 = $("#chats .bar");
    if (!bar0 || $("#cvFilter")) { fillFilter(); return; }
    const sel = el("select"); sel.id = "cvFilter"; sel.title = "المشروع";
    sel.onchange = () => { C.filter = sel.value; render(); };
    bar0.append(sel);
    const foot = el("div", "cv-foot"), s = el("p", "cv-mute"); s.id = "cvSync";
    const ex = el("button", "", "تصدير المحادثات"); ex.type = "button"; ex.id = "cvExport";
    ex.onclick = async () => {
      const j = await sync.exportAll(), a = el("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(j, null, 1)], { type: "application/json" }));
      a.download = "wonba-conversations-" + new Date().toISOString().slice(0, 10) + ".json"; document.body.append(a); a.click(); a.remove();
    };
    const da = el("button", "no", "حذف كل المحادثات"); da.type = "button"; da.id = "cvDeleteAll";
    da.onclick = async () => {
      if (!da.dataset.sure) { da.dataset.sure = "1"; da.textContent = C.account ? "تأكيد الحذف من هذا المتصفح ومن حسابك" : "تأكيد حذف كل المحادثات"; setTimeout(() => { if (da.isConnected) { delete da.dataset.sure; da.textContent = "حذف كل المحادثات"; } }, 5000); return; }
      delete da.dataset.sure; da.disabled = true;
      try { await sync.deleteAll(); da.textContent = "حُذفت كل المحادثات"; } catch (e) { da.textContent = "تعذّر الحذف من الحساب: " + e.message; }
      setTimeout(() => { da.disabled = false; da.textContent = "حذف كل المحادثات"; }, 3000);
    };
    const row = el("div", "row"); row.append(ex, da);
    foot.append(s, row);
    ($("#chEmpty") || $("#chList")).after(foot);
    fillFilter();
  }
  function fillFilter() {
    const sel = $("#cvFilter");
    if (!sel) return;
    const ps = [...new Set(C.list.filter((c) => c.msgs.length).map((c) => c.project).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ar"));
    sel.replaceChildren(new Option("كل المشاريع", ""), ...ps.map((p) => new Option(p, p)), new Option("بدون مشروع", "-"));
    sel.value = C.filter && (C.filter === "-" || ps.includes(C.filter)) ? C.filter : "";
    C.filter = sel.value;
  }

  /* ---------------- settings: the working context, its evidence, privacy ---------------- */
  function settingsPanel() {
    const page = $("#settings .sh-page");
    if (!page || $("#cvProfile") || !Profile()) return;
    const box = el("div"); box.id = "cvProfile";
    page.append(box);
    const draw = () => {
      const P = Profile(), g = P.get();
      box.replaceChildren();
      box.append(el("h2", "", "سياق عملك"));
      box.append(el("p", "sh-note", "يتعرف WONBA تدريجياً على طريقة عملك من رسائلك، فيكيّف المصطلحات والتركيز والاقتراحات. لا يحدده من رسالة واحدة: يحتاج تصريحاً منك ورسالة أخرى تؤيده، أو ثلاث رسائل على الأقل من المجال نفسه."));
      const list = el("div", "sh-list");
      const onRow = el("div", "sh-row"), onL = el("label", "sh-lbl"), on = el("input"); on.type = "checkbox"; on.id = "cvProfOn"; on.checked = g.enabled;
      onL.htmlFor = "cvProfOn"; onL.append(el("b", "", "تكييف الردود حسب سياق عملي"), el("span", "", "عند إيقافه لا يُضاف أي سياق إلى رسائلك"));
      on.onchange = () => P.setEnabled(on.checked);
      onRow.append(onL, on); list.append(onRow);
      const nowRow = el("div", "sh-row"), nowL = el("div", "sh-lbl");
      const src = g.source === "user" ? "اخترته أنت" : g.source === "explicit" ? "من تصريحك ورسائلك" : g.source === "evidence" ? "من أدلة متكررة في رسائلك" : "";
      nowL.append(el("b", "", g.role ? "السياق الحالي: " + g.label : g.enabled ? "لم يتحدد سياقك بعد" : "التكييف متوقف"),
        el("span", "", g.role ? src : g.enabled ? nextHint(g) : "شغّله لتتكيف الردود مع طريقة عملك"));
      nowL.id = "cvProfNow";
      const pick = el("select"); pick.id = "cvProfPick"; pick.title = "تصحيح السياق";
      pick.append(new Option("تلقائي من رسائلي", ""), ...P.roles().map((r) => new Option(r.label, r.id)));
      pick.value = g.manual || "";
      pick.onchange = () => P.setRole(pick.value);
      nowRow.append(nowL, pick); list.append(nowRow);
      box.append(list);
      box.append(el("h3", "", "الأدلة"));
      const ev = el("div", "sh-list cv-evidence"); ev.id = "cvEvidence";
      if (!g.evidence.length) ev.append(el("div", "sh-row", "لا توجد أدلة بعد"));
      for (const e of g.evidence.slice(0, 30)) {
        const r = el("div", "sh-row"), l = el("div", "sh-lbl"), x = el("span", "", "«" + e.excerpt + "»"); x.dir = "auto";
        l.append(el("b", "", `${e.label} · ${e.kind === "explicit" ? "تصريح" : "من الطلب"}`), x);
        const del = el("button", "sh-btn", "حذف"); del.type = "button"; del.onclick = () => P.forget(e.id);
        r.append(l, del); ev.append(r);
      }
      box.append(ev);
      if (g.evidence.length) { const clr = el("button", "sh-btn", "مسح كل الأدلة"); clr.type = "button"; clr.id = "cvProfClear"; clr.onclick = () => P.clear(); box.append(clr); }
      box.append(el("h3", "", "الخصوصية"));
      const pv = el("div", "sh-list"), tr = el("div", "sh-row"), tl = el("label", "sh-lbl"), t = el("input"); t.type = "checkbox"; t.id = "cvTrain"; t.checked = g.training_opt_in;
      tl.htmlFor = "cvTrain";
      tl.append(el("b", "", "السماح باستخدام محادثاتي في تدريب النماذج"), el("span", "", "متوقف افتراضياً. لا تُستخدم محادثاتك في تدريب أي نموذج ما لم تفعّل هذا الخيار بنفسك، ويمكنك إيقافه متى شئت."));
      t.onchange = () => P.setTrainingOptIn(t.checked);
      tr.append(tl, t); pv.append(tr); box.append(pv);
    };
    draw();
    Profile().onChange(() => { draw(); sync.profileSoon(); });
  }
  function nextHint(g) {
    const top = g.roles.find((r) => r.messages > 0);
    if (!top) return "يتحدد بعد عدة رسائل من مجال واحد، أو اختره بنفسك";
    return `أقرب سياق: ${top.label}، ويحتاج ${top.needed} ${top.needed === 1 ? "رسالة أخرى" : "رسائل أخرى"} تؤيده`;
  }

  /* ---------------- engine tasks (the app on the computer): its answer goes to the conversation it was asked in ---------------- */
  function bindTask(taskId, cid) { if (taskId && cid) { C.tasks.set(String(taskId), cid); if (C.tasks.size > 200) C.tasks.delete(C.tasks.keys().next().value); } }
  const taskConv = (taskId) => C.tasks.get(String(taskId || "")) || undefined;
  const history = (cid) => { const c = find(cid); return c ? context({ msgs: c.msgs.slice(0, -1) }) : []; };

  /* ---------------- start ---------------- */
  function attach(bridge) {
    A = { ...A, ...bridge };
    const nb = $("#chNew"); if (nb) nb.onclick = () => newChat();
    const q = $("#chQ"); if (q) { q.oninput = render; q.placeholder = "بحث في العناوين والرسائل والمشاريع"; }
    stopButton();
    /* the list is drawn whenever its part opens (from the rail, a link or the address) */
    const chats = $("#chats");
    if (chats) new MutationObserver(() => { if (chats.classList.contains("sel")) render(); }).observe(chats, { attributes: true, attributeFilter: ["class"] });
    document.addEventListener("DOMContentLoaded", settingsPanel);
    if (document.readyState !== "loading") setTimeout(settingsPanel, 0);
    addEventListener("storage", (e) => { if (e.key === "wonba.session" && account() !== C.account) { load(); if (C.cur && find(C.cur)) open(C.cur, true); else newChat({ quiet: true }); render(); } });
    addEventListener("focus", () => { if (C.account && now() - sync.lastPull > 60000) sync.pull(); });
  }
  const api = {
    attach, load, add, open, newChat, rename, remove, setProject, projects, truncate, edit, regenerate, meta, note, context, bindTask, taskConv, history,
    cur, id: () => C.cur, isCur: (id) => id === C.cur, clearView, render, ensure: () => ensure().id, summarize: (id) => { const c = find(id || C.cur); if (c) summarize(c, true); },
    stop: () => A.stop(), sync, monitor,
  };
  window.WonbaConv = api;
  const pub = (c) => (c ? { id: c.id, title: c.title, project: c.project || null, created: c.created, updated: c.updated,
    messages: c.msgs.map((m) => ({ role: m.r === "u" ? "user" : "assistant", text: m.t, at: m.at || null, error: !!m.err })),
    summary: c.summary || null, summary_kind: c.summary_kind || null, decisions: c.decisions.map((d) => ({ text: d.text, from: d.from })),
    tasks: { active: c.tasks.active, pending: c.tasks.pending }, files: c.files.map((f) => f.path) } : null);
  window.WONBA = window.WONBA || {};
  window.WONBA.conversations = {
    currentId: () => C.cur || null,
    current: () => pub(cur()),
    get: (id) => pub(find(id)),
    list: () => C.list.filter((c) => c.msgs.length).map((c) => ({ id: c.id, title: c.title, project: c.project || null, updated: c.updated, count: c.msgs.length })),
    projects,
    newChat: (opts) => newChat(opts || {}),
    open: (id) => open(id),
    rename, remove, setProject,
    setMeta: (id, m) => meta(id || C.cur, m || {}),
    contextNote: note,
    onChange: (f) => { C.subs.add(f); return () => C.subs.delete(f); },
  };
  window.WONBA.monitor = window.WONBA.monitor || {};
  window.WONBA.monitor.conversations = () => monitor.report();
})();
