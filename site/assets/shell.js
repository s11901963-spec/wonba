/* One WONBA: every part of WONBA in one place. Five groups on a rail (a bar at the bottom on a phone), each with its
   parts as tabs: the conversation, building (the studio), control of the computer, the mind (models, skills, the
   history of its self-improvement) and the account (sign-in, downloads, settings). The studio and the other pages of
   the site open inside as parts; the address (#group/part) opens the same part again. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const ls = { get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };
  const GROUPS = [
    { id: "chat", icon: "chat", name: "المحادثة", parts: [["chat", "المحادثة", "chat"], ["chats", "المحادثات السابقة", "history"], ["tpls", "القوالب و PDF", "file"]] },
    { id: "build", icon: "code", name: "البناء", parts: [["studio", "الاستوديو", "layout"], ["files", "الملفات", "folder"], ["prev", "المعاينة", "eye"]] },
    { id: "control", icon: "monitor", name: "التحكم", parts: [["screen", "الشاشة", "monitor"], ["browser", "المتصفح", "globe"], ["term", "الطرفية", "terminal"]] },
    { id: "mind", icon: "cpu", name: "العقل", parts: [["models", "النماذج", "cpu"], ["skills", "المهارات", "book"], ["agents", "الوكلاء المخصصة", "share"], ["evo", "سجل التطور", "trend"], ["nmlab", "تطوير النماذج", "database"], ["mind", "خريطة العقل", "share"], ["log", "السجل", "list"]] },
    { id: "me", icon: "user", name: "حسابي", parts: [["acct", "الحساب", "user"], ["dl", "التحميل", "download"], ["settings", "الإعدادات", "sliders"]] },
  ];
  const icon = (n) => (window.WI ? WI(n) : "");
  const signedIn = () => !!ls.get("wonba.session");
  const studioQ = new URLSearchParams(location.search).get("studio") || "";
  const FRAMES = {
    studio: () => "build.html?embed=1" + (studioQ ? "&q=" + encodeURIComponent(studioQ) : ""),
    evo: () => "evolution.html?embed=1",
    nmlab: () => "models-lab.html?embed=1",
    dl: () => "download.html?embed=1",
    acct: () => (signedIn() ? "account.html?embed=1" : "login.html?embed=1"),
    signup: () => "signup.html?embed=1",
  };
  const main = $("main");
  if (!main) return;

  /* ---------------- the frame of the page: rail, tabs of the group, the part ---------------- */
  document.body.classList.add("shell-on");
  const shell = el("div", "shell"), rail = el("div", "rail"), work = el("div", "work"), tabs = el("div", "parts");
  rail.setAttribute("role", "navigation"); rail.setAttribute("aria-label", "أقسام WONBA"); tabs.setAttribute("role", "tablist");
  main.before(shell); shell.append(rail, work); work.append(tabs, main);
  /* the side bar (a computer): every group with its parts as rows. The bar at the bottom (a phone): the groups only,
     their parts as tabs above the work */
  const tree = el("div", "tree"), bar = el("div", "bar");
  for (const g of GROUPS) {
    const sec = el("div", "sec");
    sec.append(el("div", "sec-name", g.name));
    for (const [id, name, ic] of g.parts) {
      const r = el("button", "row"); r.type = "button"; r.dataset.p = g.id + "/" + id;
      r.innerHTML = icon(ic); r.append(el("span", "", name));
      r.onclick = () => go(g.id + "/" + id);
      sec.append(r);
    }
    tree.append(sec);
    const b = el("button"); b.type = "button"; b.dataset.g = g.id;
    b.innerHTML = icon(g.icon); b.append(el("b", "", g.name));
    b.onclick = () => go(g.id + "/" + (ls.get("wonba.part." + g.id) || g.parts[0][0]));
    bar.append(b);
  }
  rail.append(tree, bar);

  /* parts that are pages of the site: one frame each, loaded the first time it is opened */
  function framePart(id) {
    let s = document.getElementById(id);
    if (!s) { s = el("section", "frame"); s.id = id; main.append(s); }
    return s;
  }
  function loadFrame(id, src) {
    const s = framePart(id);
    let f = s.querySelector("iframe");
    if (!f) { f = el("iframe"); f.title = id; s.append(f); }
    if (f.dataset.src !== src) { f.dataset.src = src; f.src = src; }
  }

  /* the browser part: the WONBA extension, what it does and how to add it */
  {
    const s = el("section"); s.id = "browser";
    s.innerHTML = `<div class="sh-page"><h2>التحكم بالمتصفح</h2>
      <p>إضافة WONBA تفتح لوحة جانبية في Chrome أو Edge: تقرأ الصفحة المفتوحة، وتضغط وتكتب فيها بطلبك. تسألك قبل الإرسال والدفع والحذف، ولا تلمس كلمات المرور.</p>
      <p><a class="sh-btn pri" href="wonba-extension.zip" download>${icon("download")}تحميل الإضافة (zip)</a></p>
      <ol class="sh-steps"><li>فك الضغط في مجلد</li><li>افتح <code>chrome://extensions</code> (أو <code>edge://extensions</code>) وفعّل «وضع المطوّر»</li>
      <li>اضغط «تحميل إضافة غير مضغوطة» واختر المجلد</li><li>افتح أي موقع واضغط أيقونة WONBA</li></ol>
      <p class="sh-note">نسخة تجريبية تعمل على Chrome وEdge من الإصدار 114، وما زالت تُختبر على مواقع أكثر.</p>
      <p class="sh-note">للتحكم بالشاشة وكل البرامج: قسم «الشاشة» مع تطبيق WONBA على جهازك.</p></div>`;
    main.append(s);
  }
  /* settings: language, look, the home page and the owner's tools. The buttons come from the conversation's script (one
     of them is added after it starts), so they are placed here again each time the part opens */
  const SETTINGS = [
    ["langBtn", "اللغة", "لغة الواجهة: العربية أو الإنجليزية"],
    ["themeBtn", "المظهر", "داكن أو فاتح، ويُحفظ في هذا المتصفح"],
    ["lookBtn", "تخصيص المظهر بالكلام", "اكتب في المحادثة كيف تريد أن تبدو الواجهة"],
    ["ownerBtn", "وضع المالك", "لمالك الموقع: تُنشر تعديلات المظهر لكل الزوار بعد موافقته"],
    ["homeBtn", "الصفحة الرئيسية", "صفحة WONBA العامة"],
  ];
  {
    const s = el("section"); s.id = "settings";
    s.innerHTML = `<div class="sh-page"><h2>الإعدادات</h2><div class="sh-list" id="shSet"></div>
      <p class="sh-note">الربط بجهازك من زر «ربط بجهازي» في الأعلى، بعد تشغيل تطبيق WONBA على ويندوز أو لينكس (من «التحميل»)</p></div>`;
    main.append(s);
  }
  function fillSettings() {
    const box = $("#shSet");
    for (const b of [...document.querySelectorAll("#tabs button")].filter((x) => !x.dataset.t && x.id !== "acctBtn")) {
      const known = SETTINGS.find((x) => x[0] === b.id), row = el("div", "sh-row"), lbl = el("div", "sh-lbl");
      lbl.append(el("b", "", known ? known[1] : b.title || b.textContent));
      if (known) lbl.append(el("span", "", known[2]));
      row.dataset.k = b.id; b.classList.add("sh-btn"); row.append(lbl, b); box.append(row);
    }
    const at = (r) => { const i = SETTINGS.findIndex((x) => x[0] === r.dataset.k); return i < 0 ? 99 : i; };
    [...box.children].sort((a, b) => at(a) - at(b)).forEach((r) => box.append(r));
  }
  fillSettings();

  /* ---------------- moving between parts ---------------- */
  let cur = "";
  function parse(r) {
    const m = /^#?([a-z]+)(?:\/([a-z]+))?$/.exec(String(r || ""));
    if (!m) return null;
    const g = GROUPS.find((x) => x.id === m[1]);
    if (!g) return null;
    const part = m[2] === "signup" ? "signup" : g.parts.some((p) => p[0] === m[2]) ? m[2] : (ls.get("wonba.part." + g.id) || g.parts[0][0]);
    return { g, part };
  }
  function go(route, opts) {
    const r = parse(route) || parse("chat/chat");
    const { g } = r;
    let part = r.part;
    if (part === "signup") { loadFrame("acct", FRAMES.signup()); part = "acct"; }
    else if (part === "acct") loadFrame("acct", FRAMES.acct());
    else if (FRAMES[part]) loadFrame(part, FRAMES[part]());
    if (opts && opts.q && part === "studio") loadFrame("studio", "build.html?embed=1&q=" + encodeURIComponent(opts.q) + (opts.go ? "&go=1" : ""));
    rail.querySelectorAll(".bar button").forEach((b) => b.classList.toggle("on", b.dataset.g === g.id));
    rail.querySelectorAll(".row").forEach((b) => { const on = b.dataset.p === g.id + "/" + part; b.classList.toggle("on", on); if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
    tabs.replaceChildren();
    for (const [id, name] of g.parts) {
      const b = el("button", id === part ? "on" : "", name); b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", id === part);
      b.onclick = () => go(g.id + "/" + id);
      tabs.append(b);
    }
    if (part === "settings") fillSettings();
    if (typeof show === "function") show(part);                    // the app's own switch (wonba-app.js)
    else document.querySelectorAll("main>section").forEach((s) => s.classList.toggle("sel", s.id === part));
    ls.set("wonba.part." + g.id, part);
    cur = g.id + "/" + (r.part === "signup" ? "signup" : part);
    ls.set("wonba.route", cur);
    if (location.hash !== "#" + cur) history.replaceState(null, "", location.pathname + location.search + "#" + cur);
    document.title = (part === "chat" ? "WONBA" : g.parts.find((p) => p[0] === part)[1] + " · WONBA");
  }
  window.WonbaShell = { go, get route() { return cur; } };

  /* links to the site's pages and parts open here */
  const PAGES = { "build.html": "build/studio", "evolution.html": "mind/evo", "models-lab.html": "mind/nmlab", "download.html": "me/dl", "account.html": "me/acct", "login.html": "me/acct", "signup.html": "me/signup" };
  document.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target === "_blank" || a.hasAttribute("download")) return;
    let u;
    try { u = new URL(a.getAttribute("href"), location.href); } catch { return; }
    if (u.origin !== location.origin) return;
    const page = u.pathname.split("/").pop();
    const route = page === "app.html" ? (parse(u.hash) ? u.hash.slice(1) : null) : PAGES[page];
    if (!route) return;
    e.preventDefault();
    go(route, { q: u.searchParams.get("q") || "" });
  });
  /* the conversation's "make a website" suggestion goes to the studio, which builds, checks and fixes it */
  const q1 = $('#quick button[data-qk="q1p"]');
  if (q1) q1.addEventListener("click", (e) => { e.stopImmediatePropagation(); e.preventDefault(); go("build/studio", { q: q1.dataset.q || q1.textContent, go: true }); }, true);
  /* the account button of the conversation opens the account part */
  const acct = $("#acctBtn");
  if (acct) acct.addEventListener("click", (e) => { e.stopImmediatePropagation(); e.preventDefault(); go("me/acct"); }, true);
  /* a part inside a frame asks to move (a link, signing in or out) */
  addEventListener("message", (e) => {
    if (e.origin !== location.origin || !e.data || typeof e.data.wonbaGo !== "string") return;
    if (e.data.wonbaGo === "me/acct") loadFrame("acct", FRAMES.acct());
    go(e.data.wonbaGo, { q: e.data.q || "" });
  });
  /* signing in or out anywhere: the conversation and the account part follow */
  addEventListener("storage", (e) => {
    if (e.key !== "wonba.session") return;
    if (typeof accountUI === "function") accountUI();
    const f = document.querySelector("#acct iframe");
    if (f && cur !== "me/acct") f.dataset.src = "";               // reloaded with the right page next time
  });
  addEventListener("hashchange", () => { if (parse(location.hash) && location.hash.slice(1) !== cur) go(location.hash.slice(1)); });

  go(parse(location.hash) ? location.hash.slice(1) : studioQ ? "build/studio" : ls.get("wonba.route") || "chat/chat");
})();
