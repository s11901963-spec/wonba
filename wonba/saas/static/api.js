/* WONBA platform shared client. Pages include: <script src="/api.js" defer></script> and set <body data-page="...">.
   Public API for other pages (billing.js, admin.js, devices.js, workspace.js):
     WONBA.api(path, {method, body}) -> JSON (throws Error with .code/.status)     WONBA.me() -> {user|null}
     WONBA.t(key) / WONBA.addStrings({ar:{...}, en:{...}}) / WONBA.lang() / WONBA.setLang("ar"|"en") / WONBA.applyI18n(root)
     WONBA.toast(msg, "ok"|"err")   WONBA.requireLogin() -> user   WONBA.fmtSAR(halalas)   WONBA.el(tag, cls, text)
     WONBA.bindForm(form, async (data) => message)   WONBA.onReady(fn)                                                   */
(() => {
  "use strict";
  const S = {
    ar: {
      nav_home: "الرئيسية", nav_workspace: "مساحة العمل", nav_devices: "الأجهزة", nav_billing: "الاشتراك", nav_account: "حسابي",
      nav_admin: "لوحة المالك", nav_login: "دخول", nav_signup: "إنشاء حساب", nav_logout: "خروج", theme: "الوضع", lang_other: "English",
      foot_rights: "جميع الحقوق محفوظة", foot_oss: "يتضمن مكونات مفتوحة المصدر تحت تراخيصها الأصلية.",
      err_network: "تعذّر الاتصال بالخادم", saved: "تم الحفظ", loading: "جارٍ التحميل…",
      e_bad_email: "البريد الإلكتروني غير صحيح", e_exists: "يوجد حساب بهذا البريد", e_weak_password: "كلمة المرور يجب أن تكون 8 أحرف على الأقل وتحتوي حروفاً وأرقاماً",
      e_bad_credentials: "البريد أو كلمة المرور غير صحيحة", e_locked: "محاولات كثيرة فاشلة؛ حاول بعد 15 دقيقة", e_suspended: "الحساب موقوف؛ تواصل مع الدعم",
      e_bad_token: "الرابط غير صالح أو منتهي", e_bad_password: "كلمة المرور غير صحيحة", e_csrf: "انتهت صلاحية الصفحة؛ حدّثها وحاول مجدداً",
      e_login_required: "سجّل الدخول أولاً", e_mismatch: "كلمتا المرور غير متطابقتين", e_owner: "لا يمكن حذف حساب المالك",
      // landing
      hero_t: "وكيل ذكي ينفّذ العمل على كمبيوترك… فعلياً",
      hero_p: "اكتب ما تريد بلغتك، وWONBA يخطط ويشغّل الأوامر في طرفية حقيقية، وينشئ الملفات والمشاريع، ويختبر النتيجة، ويطلب موافقتك قبل أي خطوة حساسة.",
      cta_start: "ابدأ مجاناً", cta_login: "لدي حساب", flow_you: "أنت", flow_agent: "WONBA", flow_pc: "جهازك",
      flow_1: "تكتب الطلب", flow_2: "يخطط ويطلب الموافقة", flow_3: "ينفّذ ويتحقق",
      feat_t: "ما الذي يفعله فعلاً", f1t: "طرفية حقيقية مباشرة", f1p: "كل أمر يُرسل لعملية حقيقية على جهازك وتشاهد مخرجاتها لحظة بلحظة.",
      f2t: "موافقتك أولاً", f2p: "الحذف والتثبيت والإرسال وتعديل النظام لا تتم إلا بموافقة منفصلة، مع زر إيقاف طارئ.",
      f3t: "سجل لا يُزوَّر", f3p: "كل خطوة تُسجَّل في سجل مسلسل بتجزئة SHA-256 يكشف أي تلاعب، مع إمكانية التراجع.",
      f4t: "نموذجك أنت", f4p: "اربط نموذجاً محلياً (Ollama أو llama.cpp) أو مفتاحك السحابي؛ لا يُستخدم مزود لم تختره.",
      f5t: "مشاريع تُبنى وتُختبر", f5p: "ينشئ المشروع ويثبّت المكتبات ويشغّله ويختبره في متصفح حقيقي ويصلح الأخطاء ويعيد الاختبار.",
      f6t: "مهارات تنمو تلقائياً", f6p: "عندما يحتاج قدرة جديدة يضيف مهارة مناسبة، والمهارات البرمجية تحتاج موافقتك.",
      how_t: "كيف يعمل", s1t: "أنشئ حسابك", s1p: "التسجيل بالبريد مع تأكيده.", s2t: "اربط جهازك", s2p: "ثبّت وكيل WONBA على Windows واربطه بحسابك برمز اقتران.",
      s3t: "اطلب وشاهد التنفيذ", s3p: "تابع الطرفية والملفات والتقدم، ووافق أو ارفض، وأوقف متى شئت.",
      price_t: "الباقات", price_none: "ستظهر الباقات هنا عند تفعيل نظام الاشتراكات.", per_month: "شهرياً", free: "مجاناً", choose: "اختر الباقة",
      sec_t: "الخصوصية والأمان", sec_p: "ملفاتك تبقى على جهازك. مفاتيح النماذج لا تُكتب في الكود. لا تُرسل بياناتك إلى الإنترنت دون إذنك، وكلمات المرور تُخزَّن مشفّرة بخوارزمية scrypt.",
      // auth pages
      signup_t: "إنشاء حساب", name: "الاسم", email: "البريد الإلكتروني", password: "كلمة المرور", password2: "تأكيد كلمة المرور",
      pw_hint: "8 أحرف على الأقل، حروف وأرقام", create: "إنشاء الحساب", have_acc: "لديك حساب؟", login_t: "تسجيل الدخول", login_b: "دخول",
      forgot_link: "نسيت كلمة المرور؟", no_acc: "ليس لديك حساب؟", forgot_t: "استعادة كلمة المرور", send_link: "أرسل رابط الاستعادة",
      forgot_done: "إن كان هناك حساب بهذا البريد فقد أرسلنا رابط الاستعادة إليه.", reset_t: "كلمة مرور جديدة", reset_b: "حفظ كلمة المرور",
      reset_done: "تم تغيير كلمة المرور. يمكنك تسجيل الدخول الآن.", no_token: "الرابط ناقص. افتح الرابط كما وصلك في البريد.",
      verify_t: "تأكيد البريد", verifying: "جارٍ التأكيد…", verified: "تم تأكيد بريدك الإلكتروني ✓", resend: "إعادة إرسال رابط التأكيد", resent: "أُرسل رابط جديد إن كان البريد يعمل.",
      // account
      acc_t: "حسابي", profile: "الملف الشخصي", language: "اللغة", save: "حفظ", email_status: "حالة البريد", verified_b: "مؤكَّد", unverified_b: "غير مؤكَّد",
      change_pw: "تغيير كلمة المرور", old_pw: "كلمة المرور الحالية", new_pw: "كلمة المرور الجديدة", pw_changed: "تم التغيير وأُنهيت جلساتك الأخرى",
      sessions: "الجلسات والأجهزة", device: "الجهاز/المتصفح", ip: "العنوان", last_seen: "آخر نشاط", current: "هذه الجلسة", revoke: "إنهاء",
      danger: "منطقة خطرة", delete_acc: "حذف الحساب نهائياً", delete_p: "يحذف بياناتك ويُنهي جلساتك وأجهزتك. لا يمكن التراجع.",
      delete_confirm: "أفهم أن الحذف نهائي", deleted: "تم حذف الحساب", role: "الصلاحية", member_since: "عضو منذ",
      nf_t: "الصفحة غير موجودة", nf_p: "الرابط غير صحيح أو أن الصفحة لم تُنشأ بعد.", back_home: "العودة للرئيسية",
    },
    en: {
      nav_home: "Home", nav_workspace: "Workspace", nav_devices: "Devices", nav_billing: "Subscription", nav_account: "Account",
      nav_admin: "Owner dashboard", nav_login: "Sign in", nav_signup: "Create account", nav_logout: "Sign out", theme: "Theme", lang_other: "العربية",
      foot_rights: "All rights reserved", foot_oss: "Includes open-source components under their original licenses.",
      err_network: "Could not reach the server", saved: "Saved", loading: "Loading…",
      e_bad_email: "Invalid email address", e_exists: "An account with this email already exists", e_weak_password: "Password needs 8+ characters with letters and digits",
      e_bad_credentials: "Wrong email or password", e_locked: "Too many failed attempts; try again in 15 minutes", e_suspended: "Account suspended; contact support",
      e_bad_token: "This link is invalid or expired", e_bad_password: "Wrong password", e_csrf: "Page expired; refresh and try again",
      e_login_required: "Please sign in first", e_mismatch: "Passwords do not match", e_owner: "The owner account cannot be deleted",
      hero_t: "An AI agent that really does the work on your computer",
      hero_p: "Say what you need in your own words. WONBA plans, runs commands in a real terminal, creates files and projects, tests the result, and asks for your approval before anything sensitive.",
      cta_start: "Start free", cta_login: "I have an account", flow_you: "You", flow_agent: "WONBA", flow_pc: "Your PC",
      flow_1: "You ask", flow_2: "It plans and asks approval", flow_3: "It executes and verifies",
      feat_t: "What it actually does", f1t: "A real live terminal", f1p: "Every command goes to a real process on your PC and you watch its output as it happens.",
      f2t: "Your approval first", f2p: "Deleting, installing, sending and system changes each need a separate approval, plus an emergency stop.",
      f3t: "A log that can't be forged", f3p: "Every step is written to a SHA-256 hash-chained log that exposes tampering, with undo where possible.",
      f4t: "Your own model", f4p: "Connect a local model (Ollama, llama.cpp) or your own cloud key; no provider you did not choose is used.",
      f5t: "Projects built and tested", f5p: "It creates the project, installs dependencies, runs it, tests it in a real browser, fixes errors and retests.",
      f6t: "Skills that grow", f6p: "When it needs a new capability it adds a matching skill; skills with code need your approval.",
      how_t: "How it works", s1t: "Create your account", s1p: "Email sign-up with verification.", s2t: "Pair your computer", s2p: "Install the WONBA agent on Windows and pair it with a code.",
      s3t: "Ask and watch", s3p: "Follow the terminal, files and progress; approve, reject or stop any time.",
      price_t: "Plans", price_none: "Plans will appear here once subscriptions are enabled.", per_month: "/ month", free: "Free", choose: "Choose plan",
      sec_t: "Privacy & security", sec_p: "Your files stay on your computer. Model keys are never written into code. Nothing is sent to the internet without your permission, and passwords are stored hashed with scrypt.",
      signup_t: "Create account", name: "Name", email: "Email", password: "Password", password2: "Confirm password",
      pw_hint: "At least 8 characters, letters and digits", create: "Create account", have_acc: "Already have an account?", login_t: "Sign in", login_b: "Sign in",
      forgot_link: "Forgot password?", no_acc: "No account yet?", forgot_t: "Reset password", send_link: "Send reset link",
      forgot_done: "If an account exists for this email, we sent a reset link to it.", reset_t: "New password", reset_b: "Save password",
      reset_done: "Password changed. You can sign in now.", no_token: "The link is incomplete. Open it exactly as received by email.",
      verify_t: "Confirm email", verifying: "Confirming…", verified: "Your email is confirmed ✓", resend: "Resend confirmation link", resent: "A new link was sent if email delivery is configured.",
      acc_t: "My account", profile: "Profile", language: "Language", save: "Save", email_status: "Email status", verified_b: "Verified", unverified_b: "Not verified",
      change_pw: "Change password", old_pw: "Current password", new_pw: "New password", pw_changed: "Changed; your other sessions were signed out",
      sessions: "Sessions & devices", device: "Device / browser", ip: "Address", last_seen: "Last active", current: "This session", revoke: "Sign out",
      danger: "Danger zone", delete_acc: "Delete account permanently", delete_p: "Deletes your data and ends your sessions and devices. This cannot be undone.",
      delete_confirm: "I understand this is permanent", deleted: "Account deleted", role: "Role", member_since: "Member since",
      nf_t: "Page not found", nf_p: "The link is wrong or the page does not exist yet.", back_home: "Back to home",
    },
  };
  const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
  let LANG = store.get("wonba-lang") === "en" ? "en" : "ar";
  const t = k => (S[LANG] && S[LANG][k]) || S.ar[k] || k;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  function applyI18n(root = document) {
    document.documentElement.lang = LANG; document.documentElement.dir = LANG === "ar" ? "rtl" : "ltr";
    root.querySelectorAll("[data-i18n]").forEach(n => { n.textContent = t(n.dataset.i18n); });
    root.querySelectorAll("[data-i18n-ph]").forEach(n => { n.placeholder = t(n.dataset.i18nPh); });
    root.querySelectorAll("[data-i18n-title]").forEach(n => { n.title = t(n.dataset.i18nTitle); });
  }
  function setLang(l) { LANG = l === "en" ? "en" : "ar"; store.set("wonba-lang", LANG); applyI18n(); renderNav(); document.dispatchEvent(new CustomEvent("wonba:lang", { detail: LANG })); }
  function setTheme(th) { document.documentElement.dataset.theme = th; store.set("wonba-theme", th); }
  setTheme(store.get("wonba-theme") === "light" ? "light" : "dark");
  const cookie = n => (document.cookie.split("; ").find(c => c.startsWith(n + "=")) || "").slice(n.length + 1);

  async function api(path, { method = "GET", body } = {}) {
    let res;
    try {
      res = await fetch(path, { method, credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF": decodeURIComponent(cookie("wonba_csrf")) },
        body: body === undefined ? undefined : JSON.stringify(body) });
    } catch { const e = new Error(t("err_network")); e.code = "network"; throw e; }
    let data = {}; try { data = await res.json(); } catch {}
    if (!res.ok || data.ok === false) { const e = new Error(S[LANG]["e_" + data.code] || data.error || ("HTTP " + res.status)); e.code = data.code; e.status = res.status; throw e; }
    return data;
  }
  let meP = null;
  const me = (fresh) => (meP && !fresh ? meP : (meP = api("/api/auth/me").catch(() => ({ user: null }))));
  function toast(msg, kind = "ok") { const box = document.getElementById("toast"); if (!box) return; const n = el("div", "t " + kind, msg); box.append(n); setTimeout(() => n.remove(), 4200); }
  async function requireLogin() { const { user } = await me(); if (!user) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search); throw new Error("redirect"); } return user; }
  const fmtSAR = h => new Intl.NumberFormat(LANG === "ar" ? "ar-SA" : "en-SA", { style: "currency", currency: "SAR", maximumFractionDigits: 2 }).format((h || 0) / 100);
  function bindForm(form, fn) {
    const msg = form.querySelector(".msg");
    form.addEventListener("submit", async ev => {
      ev.preventDefault(); const btn = form.querySelector("button[type=submit],button:not([type])"); if (btn) btn.disabled = true;
      if (msg) { msg.className = "msg"; msg.textContent = ""; }
      try { const out = await fn(Object.fromEntries(new FormData(form).entries())); if (msg && out) { msg.className = "msg ok"; msg.textContent = out; } }
      catch (e) { if (e.message !== "redirect" && msg) { msg.className = "msg err"; msg.textContent = e.message; } }
      finally { if (btn) btn.disabled = false; }
    });
  }
  const LOGO = '<svg viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="16" fill="#5b21b6"/><path d="M13 20l8 26 11-20 11 20 8-26" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/><circle cx="51" cy="13" r="6" fill="#2563eb" stroke="#fff" stroke-width="2"/></svg>';
  async function renderNav() {
    const nav = document.getElementById("nav"); if (!nav) return;
    const { user } = await me();
    const inner = el("div", "in"); const brand = el("a", "brand"); brand.href = "/"; const logo = el("img", "logo-img"); logo.src = "/api/logo.svg"; logo.alt = ""; const bname = el("span", "", "WONBA"); brand.append(logo, bname);
    fetch("/api/theme", { credentials: "same-origin" }).then(r => r.json()).then(j => { if (j && j.data && j.data.brand) bname.textContent = j.data.brand; }).catch(() => {});
    const links = el("nav", "links"); links.setAttribute("aria-label", "main");
    const items = [["/", "nav_home"]];
    if (user) items.push(["/workspace", "nav_workspace"], ["/devices", "nav_devices"], ["/billing", "nav_billing"], ["/account", "nav_account"]);
    if (user && (user.role === "admin" || user.role === "owner")) items.push(["/admin", "nav_admin"]);
    for (const [href, key] of items) { const a = el("a", "", t(key)); a.href = href; if (location.pathname === href || (href !== "/" && location.pathname.startsWith(href))) a.setAttribute("aria-current", "page"); links.append(a); }
    const tools = el("div", "tools");
    const lb = el("button", "btn ghost sm", t("lang_other")); lb.type = "button"; lb.onclick = () => setLang(LANG === "ar" ? "en" : "ar");
    const tb = el("button", "btn ghost sm", document.documentElement.dataset.theme === "dark" ? "☀" : "☾"); tb.type = "button"; tb.title = t("theme"); tb.setAttribute("aria-label", t("theme"));
    tb.onclick = () => { setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); tb.textContent = document.documentElement.dataset.theme === "dark" ? "☀" : "☾"; };
    tools.append(lb, tb);
    if (user) { const out = el("button", "btn sm", t("nav_logout")); out.type = "button"; out.onclick = async () => { try { await api("/api/auth/logout", { method: "POST", body: {} }); } catch {} location.href = "/login"; }; tools.append(out); }
    else { const a1 = el("a", "btn sm ghost", t("nav_login")); a1.href = "/login"; const a2 = el("a", "btn sm primary", t("nav_signup")); a2.href = "/signup"; tools.append(a1, a2); }
    inner.append(brand, links, tools); nav.replaceChildren(inner);
    const foot = document.getElementById("foot");
    if (foot) { const fi = el("div", "in"); fi.append(el("span", "", `© ${new Date().getFullYear()} WONBA — ${t("foot_rights")}`), el("span", "", t("foot_oss"))); foot.replaceChildren(fi); }
  }
  const ready = [];
  const onReady = fn => ready.push(fn);
  const q = new URLSearchParams(location.search);
  const goAfterLogin = async () => {
    const next = q.get("next");
    if (next && next.startsWith("/") && !next.startsWith("//")) { location.href = next; return; }
    try { const r = await fetch("/workspace", { credentials: "same-origin" }); const ok = r.ok && !(await r.text()).includes('data-page="404"'); location.href = ok ? "/workspace" : "/account"; }
    catch { location.href = "/account"; }
  };

  /* ---------------- pages ---------------- */
  const pages = {
    async index() {
      const box = document.getElementById("plans"); if (!box) return;
      try {
        const data = await api("/api/billing/plans"); const plans = (data.plans || []).filter(p => p.active !== 0 && p.active !== false);
        if (!plans.length) throw new Error("none");
        box.replaceChildren(...plans.map((p, i) => {
          const c = el("div", "card price stack" + (i === 1 ? " pop" : ""));
          c.append(el("h3", "", (LANG === "ar" ? p.name_ar : p.name_en) || p.name_ar || p.id),
            el("div", "amount", p.price_halalas ? fmtSAR(p.price_halalas) : t("free")), el("div", "mute", p.price_halalas ? t("per_month") : ""));
          const feats = Array.isArray(p.features) ? p.features : (p.features && (p.features[LANG] || p.features.ar)) || [];
          if (feats.length) { const ul = el("ul"); feats.forEach(f => ul.append(el("li", "", typeof f === "string" ? f : (f[LANG] || f.ar || "")))); c.append(ul); }
          const a = el("a", "btn " + (i === 1 ? "accent" : "primary") + " block", t("choose")); a.href = "/billing?plan=" + encodeURIComponent(p.id); c.append(a); return c;
        }));
      } catch { box.replaceChildren(el("p", "mute", t("price_none"))); }
    },
    async signup() {
      const { user } = await me(); if (user) return goAfterLogin();
      bindForm(document.getElementById("f"), async d => {
        if (d.password !== d.password2) throw new Error(t("e_mismatch"));
        await api("/api/auth/register", { method: "POST", body: { name: d.name, email: d.email, password: d.password, locale: LANG } });
        meP = null; await goAfterLogin(); return "";
      });
    },
    async login() {
      const { user } = await me(); if (user) return goAfterLogin();
      bindForm(document.getElementById("f"), async d => { await api("/api/auth/login", { method: "POST", body: { email: d.email, password: d.password } }); meP = null; await goAfterLogin(); return ""; });
    },
    forgot() { bindForm(document.getElementById("f"), async d => { await api("/api/auth/forgot", { method: "POST", body: { email: d.email } }); return t("forgot_done"); }); },
    reset() {
      const token = q.get("token"); const f = document.getElementById("f");
      if (!token) { f.querySelector(".msg").textContent = t("no_token"); f.querySelector("button").disabled = true; return; }
      bindForm(f, async d => { if (d.password !== d.password2) throw new Error(t("e_mismatch")); await api("/api/auth/reset", { method: "POST", body: { token, password: d.password } }); f.reset(); return t("reset_done"); });
    },
    async verify() {
      const msg = document.getElementById("vmsg"), token = q.get("token"), rb = document.getElementById("resend");
      const { user } = await me(); if (user && !user.email_verified) rb.classList.remove("hide");
      rb.onclick = async () => { try { await api("/api/auth/resend", { method: "POST", body: {} }); toast(t("resent")); } catch (e) { toast(e.message, "err"); } };
      if (!token) { msg.textContent = t("no_token"); return; }
      msg.textContent = t("verifying");
      try { await api("/api/auth/verify", { method: "POST", body: { token } }); msg.className = "msg ok"; msg.textContent = t("verified"); rb.classList.add("hide"); meP = null; }
      catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
    },
    async account() {
      const user = await requireLogin(); const pf = document.getElementById("pf");
      pf.name.value = user.name || ""; pf.locale.value = user.locale || LANG;
      document.getElementById("acc-email").textContent = user.email; document.getElementById("acc-role").textContent = user.role;
      document.getElementById("acc-since").textContent = new Date(user.created * 1000).toLocaleDateString(LANG === "ar" ? "ar-SA" : "en-GB");
      const vb = document.getElementById("vbadge"), rs = document.getElementById("resend");
      vb.textContent = t(user.email_verified ? "verified_b" : "unverified_b"); vb.className = "badge " + (user.email_verified ? "ok" : "err"); rs.classList.toggle("hide", !!user.email_verified);
      rs.onclick = async () => { try { await api("/api/auth/resend", { method: "POST", body: {} }); toast(t("resent")); } catch (e) { toast(e.message, "err"); } };
      bindForm(pf, async d => { const r = await api("/api/account/profile", { method: "POST", body: { name: d.name, locale: d.locale } }); meP = null; if (r.user.locale !== LANG) setLang(r.user.locale); return t("saved"); });
      bindForm(document.getElementById("pw"), async d => { if (d.new !== d.new2) throw new Error(t("e_mismatch")); await api("/api/account/password", { method: "POST", body: { old: d.old, new: d.new } }); document.getElementById("pw").reset(); loadSessions(); return t("pw_changed"); });
      const df = document.getElementById("del");
      bindForm(df, async d => { if (!d.confirm) throw new Error(t("delete_confirm")); await api("/api/account/delete", { method: "POST", body: { password: d.password } }); toast(t("deleted")); setTimeout(() => (location.href = "/"), 800); return t("deleted"); });
      async function loadSessions() {
        const tb = document.getElementById("sess"); tb.replaceChildren(); let data;
        try { data = await api("/api/account/sessions"); } catch (e) { tb.append(el("tr", "", e.message)); return; }
        for (const s of data.sessions) {
          const tr = el("tr"); const ua = (s.ua || "—").replace(/\s+/g, " ").slice(0, 80);
          const c1 = el("td", "", ua); c1.dataset.l = t("device"); const c2 = el("td", "mono", s.ip || "—"); c2.dataset.l = t("ip");
          const c3 = el("td", "", new Date(s.last_seen * 1000).toLocaleString(LANG === "ar" ? "ar-SA" : "en-GB")); c3.dataset.l = t("last_seen");
          const c4 = el("td"); if (s.current) c4.append(el("span", "badge info", t("current")));
          else { const b = el("button", "btn danger sm", t("revoke")); b.type = "button"; b.onclick = async () => { try { await api("/api/account/sessions/revoke", { method: "POST", body: { id: s.id } }); loadSessions(); } catch (e) { toast(e.message, "err"); } }; c4.append(b); }
          tr.append(c1, c2, c3, c4); tb.append(tr);
        }
      }
      loadSessions();
    },
  };

  document.addEventListener("DOMContentLoaded", async () => {
    applyI18n(); await renderNav();
    const page = document.body.dataset.page;
    try { if (pages[page]) await pages[page](); } catch (e) { if (e.message !== "redirect") toast(e.message, "err"); }
    for (const fn of ready) { try { await fn(); } catch (e) { if (e.message !== "redirect") toast(e.message, "err"); } }
  });
  window.WONBA = Object.freeze({ api, me: () => me(), t, el, toast, requireLogin, fmtSAR, bindForm, onReady, applyI18n, lang: () => LANG, setLang,
    addStrings(d) { for (const l of ["ar", "en"]) Object.assign(S[l], (d && d[l]) || {}); }, renderNav });
})();
