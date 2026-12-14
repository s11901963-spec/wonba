/* WONBA site: shared header/footer, sign-in with the WONBA server, and the download buttons.
   One WONBA: the studio, the history of its self-improvement, the downloads and the account are parts of the app
   (app.html); opened on their own they move there, and inside it they show without their own header. */
(() => {
  const ROUTES = { "app.html": "chat/chat", "build.html": "build/studio", "evolution.html": "mind/evo", "download.html": "me/dl",
                   "account.html": "me/acct", "login.html": "me/acct", "signup.html": "me/signup" };
  const params = new URLSearchParams(location.search);
  const thisPage = location.pathname.split("/").pop() || "index.html";
  const embedded = (() => { try { return window.top !== window.self; } catch { return true; } })() || params.get("embed") === "1";
  if (embedded) document.documentElement.classList.add("embed");
  else if (ROUTES[thisPage] && thisPage !== "app.html" && params.get("solo") !== "1") {
    const q = thisPage === "build.html" ? params.get("q") : "";
    location.replace("app.html" + (q ? "?studio=" + encodeURIComponent(q) : "") + "#" + ROUTES[thisPage]);
    return;
  }
  /* inside the app: links and moves to another part change the app's part instead of loading a page in the frame */
  const ACCOUNT = ["login.html", "signup.html", "account.html"];
  function routeOf(href) {
    let u;
    try { u = new URL(href, location.href); } catch { return null; }
    if (u.origin !== location.origin) return null;
    const p = u.pathname.split("/").pop() || "index.html";
    if (p === "index.html") return u.hash === "#features" ? null : "me/acct";
    if (!ROUTES[p] || (ACCOUNT.includes(p) && ACCOUNT.includes(thisPage))) return null;   // signing in and out stays in its frame
    return { route: ROUTES[p], q: u.searchParams.get("q") || "" };
  }
  function nav(href) {
    const r = embedded ? routeOf(href) : null;
    if (r) parent.postMessage({ wonbaGo: typeof r === "string" ? r : r.route, q: r.q || "" }, location.origin);
    else location.href = href;
  }
  if (embedded) {
    document.addEventListener("click", (e) => {
      const a = e.target.closest && e.target.closest("a[href]");
      if (!a || a.target === "_blank" || a.hasAttribute("download")) return;
      const r = routeOf(a.getAttribute("href"));
      if (!r) return;
      e.preventDefault();
      parent.postMessage({ wonbaGo: typeof r === "string" ? r : r.route, q: r.q || "" }, location.origin);
    });
    if (thisPage === "index.html") parent.postMessage({ wonbaGo: "me/acct" }, location.origin);
  }
  const API = (window.WONBA_API || "").replace(/\/+$/, "");
  const REPO = "s11901963-spec/wonba";
  const RELEASES = `https://github.com/${REPO}/releases/latest`;
  const $ = (s, r = document) => r.querySelector(s);
  const ls = {
    get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
    set: (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch { /* private mode */ } },
  };
  const session = () => ls.get("wonba.session");

  async function api(path, opts = {}) {
    if (!API) throw new Error("خادم WONBA لم يُشغَّل بعد؛ التسجيل والمحادثة يعملان بعد تفعيله.");
    const headers = { "Content-Type": "application/json" };
    if (session()) headers.Authorization = "Bearer " + session();
    let r;
    try {
      r = await fetch(API + path, { method: opts.method || (opts.body ? "POST" : "GET"), headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
    } catch {
      throw new Error("تعذّر الاتصال بالخادم. تحقق من الإنترنت وحاول مرة أخرى.");
    }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j.error && j.error.message) || "خطأ " + r.status);
    return j;
  }

  // Only a page of this site may come after signing in.
  function safeNext(def) {
    const n = new URLSearchParams(location.search).get("next") || "";
    return /^[a-z0-9-]+\.html$/.test(n) ? n : def;
  }

  function header() {
    if (embedded) { for (const id of ["#site-header", "#site-footer"]) { const n = $(id); if (n) n.remove(); } return; }
    const signed = !!session();
    const page = location.pathname.split("/").pop() || "index.html";
    const link = (href, text, cls = "") => `<a href="${href}" class="${cls}${page === href ? " on" : ""}">${text}</a>`;
    const html = `
      <header class="site"><div class="wrap">
        <a class="brand" href="index.html"><svg class="mark" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="9.5" r="6"/><path d="M9.6 14.6V18h4.8v-3.4"/><path d="M10 21h4"/></svg>WONBA</a>
        <nav class="links" id="navLinks">
          ${link("app.html#chat/chat", "المساعد")}
          ${link("app.html#build/studio", "الاستوديو")}
          ${link("app.html#mind/evo", "سجل التطور")}
          ${link("app.html#me/dl", "التحميل")}
          ${signed ? link("app.html#me/acct", "حسابي") : link("app.html#me/acct", "تسجيل الدخول") + link("app.html#me/signup", "إنشاء حساب")}
        </nav>
        <a class="btn primary start" href="app.html">ابدأ الآن</a>
        <button class="btn menu-btn" id="menuBtn" aria-label="القائمة" aria-expanded="false"><svg class="wi" viewBox="0 0 24 24" aria-hidden="true"><line x1="4" x2="20" y1="12" y2="12"/><line x1="4" x2="20" y1="6" y2="6"/><line x1="4" x2="20" y1="18" y2="18"/></svg></button>
      </div></header>`;
    const host = $("#site-header");
    if (host) host.outerHTML = html;
    const btn = $("#menuBtn");
    if (btn) btn.onclick = () => { const n = $("#navLinks"); n.classList.toggle("open"); btn.setAttribute("aria-expanded", n.classList.contains("open")); };
    const foot = $("#site-footer");
    if (foot) foot.outerHTML = `<footer class="site">© ${new Date().getFullYear()} WONBA ·
      <a href="app.html#chat/chat">المساعد</a><a href="app.html#build/studio">الاستوديو</a><a href="app.html#mind/evo">سجل التطور</a><a href="app.html#me/dl">التحميل</a><a href="${RELEASES}" rel="noreferrer">الإصدارات</a></footer>`;
  }

  /* ---------------- downloads ---------------- */
  const PLATFORMS = [
    { os: "windows", title: "ويندوز", needs: "ويندوز 10 أو 11 بنظام 64 بت. يُثبَّت لحسابك فقط، بلا صلاحيات مدير",
      files: [["WONBA-Windows-x64-Setup.exe", "تحميل لويندوز", "مثبّت"], ["WONBA-Windows-x64.msi", "مثبّت MSI", "إذا فشل المثبّت العادي"],
              ["WONBA-Windows-x64.zip", "نسخة محمولة (zip)", "بدون تثبيت"]],
      tip: "البرنامج غير موقّع رقمياً بعد، فقد يظهر تنبيه Windows SmartScreen: اضغط «مزيد من المعلومات» ثم «تشغيل على أي حال»",
      help: `<details class="note"><summary>إذا منع ويندوز التحميل أو التشغيل</summary>
        <p><b>متصفح Edge قال «لا يتم تنزيله عادةً»:</b> اضغط «…» بجانب الملف ← «الاحتفاظ» ← «إظهار المزيد» ← «الاحتفاظ على أي حال». هذا تنبيه سمعة لأن الملف جديد، وليس اكتشاف فيروس.</p>
        <p><b>ظهرت «Windows protected your PC» (SmartScreen):</b> اضغط «مزيد من المعلومات» ثم «تشغيل على أي حال». يظهر لأن البرنامج غير موقّع رقمياً بعد.</p>
        <p><b>قال Defender «تم العثور على تهديد»:</b> لا تشغّل الملف. افتح «أمان Windows» ← «سجل الحماية» وأرسل لنا اسم التهديد من <a href="https://github.com/s11901963-spec/wonba/issues" rel="noreferrer">هنا</a>. كل إصدار يُفحص بـ Microsoft Defender على ويندوز حقيقي قبل نشره.</p>
        <p><b>تأكد أن الملف هو نفسه المنشور:</b> في PowerShell اكتب <code dir="ltr">Get-FileHash .\WONBA-Windows-x64-Setup.exe</code> وقارن الناتج بالبصمة المكتوبة تحت زر التحميل (أو في ملف SHA256SUMS.txt بصفحة الإصدار).</p></details>` },
    { os: "linux", title: "لينكس", needs: "أجهزة <bdi>x86_64</bdi>: <bdi>Ubuntu 22.04</bdi> وأحدث، و<bdi>Debian 12</bdi>، و<bdi>Fedora</bdi>، وأغلب التوزيعات",
      files: [["WONBA-Linux-x86_64.AppImage", "تحميل للينكس (AppImage)", "أي توزيعة"], ["WONBA-Linux-amd64.deb", "حزمة ‎.deb", "Ubuntu / Debian"], ["WONBA-Linux-x86_64.tar.gz", "أرشيف ‎.tar.gz", "يدوي"]],
      tip: "ملف <bdi>AppImage</bdi>: اجعله قابلاً للتشغيل ثم شغّله<code class=\"cmd\">chmod +x WONBA-Linux-x86_64.AppImage && ./WONBA-Linux-x86_64.AppImage</code>حزمة <bdi dir=\"ltr\">.deb</bdi>: ثبّتها ثم اكتب <bdi>wonba</bdi><code class=\"cmd\">sudo apt install ./WONBA-Linux-amd64.deb</code>" },
  ];
  const myOs = () => { const a = navigator.userAgent; return a.includes("Windows") ? "windows" : a.includes("Linux") && !a.includes("Android") ? "linux" : "other"; };
  const mb = (n) => Math.round(n / 1048576) + " م.ب";

  async function downloads() {
    const box = $("#downloads");
    if (!box) return;
    // the newest release that already has its files: while a new version is still being built and tested (about
    // half an hour), the previous one stays downloadable instead of every button saying "being built"
    let rel = null, building = null;
    try {
      const r = await fetch(`https://api.github.com/repos/${REPO}/releases?per_page=6`, { headers: { Accept: "application/vnd.github+json" } });
      if (r.ok) {
        const list = (await r.json()).filter((x) => !x.draft && !x.prerelease);
        rel = list.find((x) => Array.isArray(x.assets) && x.assets.some((a) => /^WONBA-/.test(a.name))) || null;
        if (list[0] && rel && list[0].id !== rel.id) building = list[0];
      }
    } catch { rel = null; }
    const assets = rel && Array.isArray(rel.assets) ? rel.assets : [];
    // the release notes carry each file's SHA-256 ("<hash>  <file>"), shown under its button so a download can be checked
    const sums = {};
    for (const m of String((rel && rel.body) || "").matchAll(/\b([0-9a-f]{64})\s+\*?(WONBA-[\w.-]+)/g)) sums[m[2]] = m[1];
    const os = myOs();
    const status = rel
      ? `آخر إصدار <bdi>${rel.tag_name}</bdi>${rel.published_at ? ` بتاريخ <bdi>${rel.published_at.slice(0, 10)}</bdi>` : ""}. كل ملف فيه شُغّل واختُبر على ويندوز ولينكس قبل نشره` +
        (building ? `. الإصدار <bdi>${building.tag_name}</bdi> يُبنى ويُختبر الآن (نحو نصف ساعة) وتظهر ملفاته هنا حين يُنشر` : "")
      : "أول إصدار يُبنى ويُختبر الآن على ويندوز ولينكس، وتظهر أزرار التحميل هنا حين يُنشر";
    const cards = [...PLATFORMS].sort((a, b) => (b.os === os) - (a.os === os)).map((p) => {
      const btns = p.files.map(([file, label, note], i) => {
        const a = assets.find((x) => x.name === file);
        return a
          ? `<a class="btn ${i === 0 ? "primary" : ""}" href="${a.browser_download_url}">${label} · ${note} · ${mb(a.size)}</a>` +
            (sums[file] ? `<code class="sum" dir="ltr" title="SHA-256">${sums[file]}</code>` : "")
          : assets.length ? "" : `<span class="btn off" aria-disabled="true">${label} · يُبنى الآن</span>`;   // a file this release does not have is not shown
      }).join("");
      return `<div class="card ${p.os === os ? "mine" : ""}"><div class="card-head"><h3>${p.title}</h3>${p.os === os ? '<span class="badge">جهازك</span>' : ""}</div>
        <p>${p.needs}</p><div class="files">${btns}</div><p class="note">${p.tip}</p>${p.help || ""}</div>`;
    }).join("");
    box.innerHTML = `<p class="sub">${status}</p><div class="grid">${cards}</div>
      <p class="note">البصمات (SHA-256) وكل الملفات في <a href="${RELEASES}" rel="noreferrer">صفحة الإصدارات</a></p>`;
  }

  /* ---------------- accounts ---------------- */
  function say(el, kind, text) { el.className = "msg " + kind; el.textContent = text; el.hidden = !text; }

  function authForms() {
    const f = $("form[data-auth]");
    if (!f) return;
    const out = $("#formMsg", f.parentElement);
    f.onsubmit = async (e) => {
      e.preventDefault();
      const mode = f.dataset.auth, email = f.email.value.trim(), password = f.password.value;
      if (mode === "signup" && password !== f.again.value) return say(out, "err", "كلمتا المرور غير متطابقتين.");
      const btn = f.querySelector("button"); btn.disabled = true; say(out, "", "");
      try {
        const j = await api(`/api/auth/${mode}`, { body: { email, password } });
        ls.set("wonba.session", j.token); ls.set("wonba.email", j.email);
        nav(safeNext(mode === "signup" ? "app.html" : "account.html"));
      } catch (err) { say(out, "err", err.message); btn.disabled = false; }
    };
  }

  // The owner's numbers: who is on the site now, today's visitors, accounts, messages and busy answers.
  const num = (n) => new Intl.NumberFormat("en").format(Number(n) || 0);
  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  async function ownerStats() {
    const el = $("#ownerStats");
    if (!el) return;
    try {
      const s = await api("/api/stats");
      const pages = (s.online_pages || []).map((p) => `${esc(p.page || "?")}: ${num(p.n)}`).join(" · ");
      const fig = (label, n, more) => `<div><dt>${label}</dt><dd>${num(n)}</dd>${more ? `<small>${more}</small>` : ""}</div>`;
      el.innerHTML = fig("داخل الموقع الآن", s.online_now, pages ? `<bdi dir="ltr">${pages}</bdi>` : "") +
        fig("زوار اليوم", s.visitors_today, `آخر 7 أيام: ${num(s.visitors_7d)}`) +
        fig("الحسابات", s.accounts, `جديدة اليوم: ${num(s.new_accounts_today)}`) +
        fig("رسائل اليوم", s.messages_today, `من ${num(s.chatting_today)} شخص`) +
        fig("ردود ناجحة اليوم", s.answers_today, `ازدحام المزوّد: ${num(s.busy_today)} · أخطاء أخرى: ${num(Math.max(0, s.failed_today - s.busy_today))}`) +
        (s.backup_answers_today !== undefined ? fig("ردود الاحتياطي المجاني اليوم", s.backup_answers_today, `Cloudflare · ${num(s.backup_neurons_today || 0)} من 10,000 وحدة`) : "");
    } catch (e) { el.textContent = "تعذّر جلب الأرقام: " + e.message; }
    setTimeout(ownerStats, 30000);
  }

  async function account() {
    const box = $("#account");
    if (!box) return;
    if (!session()) { box.innerHTML = `<p class="note">لست مسجّلاً الدخول</p><div class="files"><a class="btn primary" href="login.html?next=account.html">تسجيل الدخول</a><a class="btn" href="signup.html?next=account.html">إنشاء حساب</a></div>`; return; }
    try {
      const me = await api("/api/auth/me");
      const u = me.usage, pct = u.limit ? Math.min(100, Math.round((u.used / u.limit) * 100)) : 0;
      box.innerHTML = `<p class="acct-mail"><bdi dir="ltr">${esc(me.email)}</bdi></p>
        <p class="note">عضو منذ <bdi>${esc(String(me.created_at).slice(0, 10))}</bdi></p>
        ${me.unlimited ? `<div class="card owner"><div class="card-head"><b>حساب المالك</b><span class="badge">بلا حد يومي</span></div><p class="note">مفتوح بلا حد يومي في المستويات الخمسة</p><dl class="figs" id="ownerStats"><div><dt>أرقام الموقع</dt><dd>…</dd></div></dl><button class="btn" id="mcheck">افحص كل النماذج</button><div id="mcheckOut" class="note"></div></div>` : ""}<div class="card quota"${me.unlimited ? " hidden" : ""}><div class="card-head"><b>رصيد اليوم</b><span class="badge"><bdi>${num(u.used)}</bdi> من <bdi>${num(u.limit)}</bdi></span></div><div class="meter"><i style="width:${pct}%"></i></div><p class="note">يتجدد كل يوم. رسالة بمستوى ماكس تُحسب ${u.weights?.max ?? 4} وحدات، وقوي ${u.weights?.strong ?? 2}، وباقي المستويات وحدة واحدة</p></div>
        <div class="files"><a class="btn primary" href="app.html">افتح المساعد</a><a class="btn" href="download.html">حمّل التطبيق لويندوز ولينكس</a></div>
        <details class="pw"><summary>تغيير كلمة المرور</summary>
          <form class="stack" id="pwForm"><label class="lbl">كلمة المرور الحالية<input class="field" type="password" name="current" required autocomplete="current-password"></label>
          <label class="lbl">كلمة المرور الجديدة<input class="field" type="password" name="next" minlength="8" required autocomplete="new-password"><span class="hint">8 أحرف على الأقل</span></label><button class="btn">حفظ</button><p id="pwMsg" hidden></p></form></details>
        <button class="btn quiet" id="logout">تسجيل الخروج</button>`;
      if (me.unlimited) {
        ownerStats();
        $("#mcheck").onclick = async () => {
          const out = $("#mcheckOut"); out.textContent = "أجرّب كل نموذج برسالة صغيرة حقيقية";
          try {
            const r = await api("/api/models/check", { body: {} });
            const ar = { max: "ماكس", strong: "قوي", medium: "متوسط", light: "خفيف", fast: "سريع" };
            const row = (ok, name, rest) => `<li class="${ok === null ? "" : ok ? "ok" : "bad"}"><i class="dot"></i><span>${name}</span>${rest}</li>`;
            out.innerHTML = `<b>${num(r.working)} من ${num(r.checked)} نماذج تعمل</b><ul class="checks">` +
              r.levels.map((l) => row(l.answers, ar[l.level], `<span>${l.answers ? (l.primary_ok ? "يرد" : "يرد من الاحتياطي") : "لا يرد"}</span>`)).join("") + `</ul><ul class="checks">` +
              r.results.map((x) => row(x.ok, ar[x.level], `<bdi dir="ltr">${esc(x.note || x.model)}</bdi><span class="ms">${num(x.ms)} ms</span>${x.ok ? "" : `<span>${esc(x.error || x.status)}</span>`}`)).join("") +
              (r.backup ? row(r.backup.available ? !!r.backup.ok : null, "الاحتياطي الأخير (مجاني، Cloudflare)", `<bdi dir="ltr">${esc(r.backup.model || "")}</bdi>${r.backup.ms ? `<span class="ms">${num(r.backup.ms)} ms</span>` : ""}${r.backup.ok ? "" : `<span>${esc(r.backup.error || r.backup.note || "")}</span>`}`) : "") + "</ul>";
          } catch (e) { out.textContent = "تعذّر: " + e.message; }
        };
      }
      $("#logout").onclick = async () => { try { await api("/api/auth/logout", { body: {} }); } catch { /* already gone */ } ls.set("wonba.session", ""); ls.set("wonba.email", ""); nav(embedded ? "login.html" : "index.html"); };
      const pw = $("#pwForm");
      pw.onsubmit = async (e) => { e.preventDefault(); try { await api("/api/auth/password", { body: { current: pw.current.value, next: pw.next.value } }); say($("#pwMsg"), "ok", "تم تغيير كلمة المرور."); pw.reset(); } catch (err) { say($("#pwMsg"), "err", err.message); } };
    } catch (err) {
      if (/لست مسجّلاً/.test(err.message)) { ls.set("wonba.session", ""); return account(); }
      box.innerHTML = `<p class="msg err">${err.message}</p>`;
    }
  }

  header();
  downloads();
  authForms();
  account();
})();
