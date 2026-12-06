/* WONBA i18n + shared navigation. Loaded (defer) on every page, after api.js where that exists.
   - Arabic / English dictionary for the navigation and the user pages (projects, skills, models, settings).
   - Language is stored in localStorage "wonba-lang" (the same key api.js, billing and admin use); it sets <html lang dir>.
   - Adds the full nav links to pages built by api.js (#nav) and a slim bar to the legacy pages that have no #nav.
   Public: window.WBI = { t, lang, setLang, fmtTime, ago, devices(select, onChange) }                                  */
(() => {
  "use strict";
  const D = {
    ar: {
      nav_workspace: "مساحة العمل", nav_projects: "المشاريع", nav_skills: "المهارات", nav_models: "النماذج", nav_devices: "الأجهزة",
      nav_billing: "الاشتراك", nav_settings: "الإعدادات", nav_account: "حسابي", nav_admin: "لوحة المالك", nav_home: "الرئيسية",
      lang_toggle: "English", pg_device: "الجهاز", pg_no_device: "لا توجد أجهزة مرتبطة — اربط جهازاً من صفحة الأجهزة.",
      pg_offline: "غير متصل", pg_online: "متصل", pg_refresh: "تحديث", pg_never: "لم تصل لقطة بعد",
      pg_synced: "آخر مزامنة", pg_no_snapshot: "لم يرسل الجهاز قائمة محتوياته بعد. شغّل الوكيل على الجهاز (wonba device run) وسيرسلها خلال لحظات ثم كل 5 دقائق.",
      pg_ago_s: "قبل {n} ث", pg_ago_m: "قبل {n} د", pg_ago_h: "قبل {n} س", pg_ago_d: "قبل {n} يوم", pg_yes: "نعم", pg_no: "لا", pg_none: "لا يوجد",
      // projects
      pr_title: "المشاريع", pr_sub: "مشاريعك الحقيقية على الجهاز المختار، كما أبلغ بها الوكيل.", pr_code: "مشاريع الكود", pr_pm: "إدارة المشاريع والمهام",
      pr_no_code: "لا توجد مشاريع كود على هذا الجهاز.", pr_no_pm: "لم يُبلّغ هذا الجهاز عن وحدة إدارة المشاريع.", pr_path: "المسار", pr_kind: "النوع", pr_status: "الحالة",
      pr_analyze: "تحليل", pr_test: "اختبار", pr_send: "إرسال مهمة", pr_send_t: "إرسال مهمة إلى الجهاز", pr_target: "المشروع", pr_target_none: "بدون مشروع محدد",
      pr_task_ph: "اكتب المهمة التي سينفذها الوكيل على جهازك…", pr_sent: "أُرسلت المهمة إلى الجهاز", pr_follow: "تابعها في مساحة العمل", pr_tasks: "المهام", pr_open: "مفتوحة", pr_done: "منجزة",
      pr_title_col: "العنوان", pr_priority: "الأولوية", pr_due: "الاستحقاق", pr_project: "المشروع", pr_ctx: "في المشروع",
      // skills
      sk_title: "المهارات", sk_sub: "المهارات المثبّتة على الجهاز المختار.", sk_note: "إدارة المهارات (تفعيل أو تعطيل أو إضافة) تتم من الجهاز نفسه، فلا يوجد أمر مباشر آمن لتغييرها عن بُعد. هذه الصفحة للعرض فقط.",
      sk_search: "ابحث في المهارات", sk_name: "الاسم", sk_desc: "الوصف", sk_enabled: "مفعّلة", sk_disabled: "معطّلة", sk_builtin: "مدمجة", sk_user: "مضافة", sk_none: "لا توجد مهارات في اللقطة.", sk_source: "المصدر",
      // models
      md_title: "النماذج", md_sub: "مستويات المنصة ومزوّدو النماذج المضبوطون على جهازك.", md_platform: "مستويات المنصة", md_device: "مزوّدو الجهاز",
      md_platform_note: "تختار المنصة النموذج المناسب لكل مستوى؛ لا تُعرض أسماء النماذج الداخلية.", md_none_platform: "لم يضبط مالك المنصة أي مستوى بعد.",
      tier_strong: "قوي", tier_medium: "متوسط", tier_light: "خفيف", md_tier: "المستوى", md_kind: "النوع", md_where: "الموقع", md_local: "محلي", md_cloud: "سحابي",
      md_default: "الافتراضي", md_key: "المفتاح", md_key_set: "مضبوط", md_key_unset: "غير مضبوط", md_enabled: "مفعّل", md_none_device: "لا يوجد مزوّدون على هذا الجهاز.",
      md_keys_note: "مفاتيح المزوّدين تبقى على جهازك ولا تُرسل إلى المنصة أبداً.", md_available: "متاح", md_provider: "المزوّد",
      // settings
      st_title: "الإعدادات", st_profile: "الملف الشخصي", st_name: "الاسم", st_email: "البريد", st_save: "حفظ", st_saved: "تم الحفظ", st_lang: "اللغة", st_theme: "المظهر",
      st_dark: "داكن", st_light: "فاتح", st_pw: "تغيير كلمة المرور", st_old: "كلمة المرور الحالية", st_new: "كلمة المرور الجديدة", st_new2: "تأكيد كلمة المرور الجديدة",
      st_pw_ok: "تم التغيير وأُنهيت جلساتك الأخرى", st_mismatch: "كلمتا المرور غير متطابقتين", st_sessions: "الجلسات", st_ua: "المتصفح", st_ip: "العنوان", st_last: "آخر نشاط",
      st_current: "هذه الجلسة", st_revoke: "إنهاء", st_revoked: "أُنهيت الجلسة", st_danger: "حذف الحساب", st_danger_p: "يحذف حسابك وبياناتك وأجهزتك المرتبطة نهائياً ولا يمكن التراجع.",
      st_confirm_label: "للتأكيد اكتب بريدك الإلكتروني بالضبط", st_pw_confirm: "كلمة المرور", st_delete: "حذف الحساب نهائياً", st_confirm_bad: "البريد المكتوب لا يطابق بريد حسابك", st_deleted: "تم حذف الحساب",
    },
    en: {
      nav_workspace: "Workspace", nav_projects: "Projects", nav_skills: "Skills", nav_models: "Models", nav_devices: "Devices",
      nav_billing: "Billing", nav_settings: "Settings", nav_account: "Account", nav_admin: "Admin", nav_home: "Home",
      lang_toggle: "العربية", pg_device: "Device", pg_no_device: "No paired devices — pair one from the Devices page.",
      pg_offline: "offline", pg_online: "online", pg_refresh: "Refresh", pg_never: "No snapshot yet",
      pg_synced: "Last sync", pg_no_snapshot: "The device has not sent its inventory yet. Run the agent on the device (wonba device run); it sends one within moments, then every 5 minutes.",
      pg_ago_s: "{n}s ago", pg_ago_m: "{n}m ago", pg_ago_h: "{n}h ago", pg_ago_d: "{n}d ago", pg_yes: "Yes", pg_no: "No", pg_none: "None",
      pr_title: "Projects", pr_sub: "Your real projects on the selected device, as reported by the agent.", pr_code: "Code projects", pr_pm: "Project management & tasks",
      pr_no_code: "No code projects on this device.", pr_no_pm: "This device did not report a project-management module.", pr_path: "Path", pr_kind: "Type", pr_status: "Status",
      pr_analyze: "Analyze", pr_test: "Test", pr_send: "Send task", pr_send_t: "Send a task to the device", pr_target: "Project", pr_target_none: "No specific project",
      pr_task_ph: "Describe the task the agent should run on your computer…", pr_sent: "Task sent to the device", pr_follow: "Follow it in the workspace", pr_tasks: "Tasks", pr_open: "open", pr_done: "done",
      pr_title_col: "Title", pr_priority: "Priority", pr_due: "Due", pr_project: "Project", pr_ctx: "In project",
      sk_title: "Skills", sk_sub: "Skills installed on the selected device.", sk_note: "Managing skills (enable, disable, add) is done on the device itself; there is no safe direct command to change them remotely. This page is read-only.",
      sk_search: "Search skills", sk_name: "Name", sk_desc: "Description", sk_enabled: "Enabled", sk_disabled: "Disabled", sk_builtin: "Built-in", sk_user: "User-added", sk_none: "No skills in the snapshot.", sk_source: "Source",
      md_title: "Models", md_sub: "Platform tiers and the model providers configured on your device.", md_platform: "Platform tiers", md_device: "Device providers",
      md_platform_note: "The platform picks the right model for each tier; internal model names are not shown.", md_none_platform: "The platform owner has not configured any tier yet.",
      tier_strong: "Strong", tier_medium: "Medium", tier_light: "Light", md_tier: "Tier", md_kind: "Type", md_where: "Location", md_local: "Local", md_cloud: "Cloud",
      md_default: "Default", md_key: "Key", md_key_set: "Set", md_key_unset: "Not set", md_enabled: "Enabled", md_none_device: "No providers on this device.",
      md_keys_note: "Provider keys stay on your device and are never sent to the platform.", md_available: "Available", md_provider: "Provider",
      st_title: "Settings", st_profile: "Profile", st_name: "Name", st_email: "Email", st_save: "Save", st_saved: "Saved", st_lang: "Language", st_theme: "Theme",
      st_dark: "Dark", st_light: "Light", st_pw: "Change password", st_old: "Current password", st_new: "New password", st_new2: "Confirm new password",
      st_pw_ok: "Changed; your other sessions were signed out", st_mismatch: "Passwords do not match", st_sessions: "Sessions", st_ua: "Browser", st_ip: "Address", st_last: "Last active",
      st_current: "This session", st_revoke: "Sign out", st_revoked: "Session ended", st_danger: "Delete account", st_danger_p: "Permanently deletes your account, data and paired devices. This cannot be undone.",
      st_confirm_label: "To confirm, type your email address exactly", st_pw_confirm: "Password", st_delete: "Delete account permanently", st_confirm_bad: "The email typed does not match your account email", st_deleted: "Account deleted",
    },
  };
  const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
  let L = store.get("wonba-lang") === "en" ? "en" : "ar";
  if (window.WONBA && WONBA.addStrings) WONBA.addStrings(D);
  const t = (k, vars) => { let s = (D[L] && D[L][k]) || (window.WONBA && WONBA.t(k)) || D.ar[k] || k; if (vars) for (const v in vars) s = s.replace("{" + v + "}", vars[v]); return s; };
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const setDir = () => { document.documentElement.lang = L; document.documentElement.dir = L === "ar" ? "rtl" : "ltr"; };
  setDir();

  function apply(root = document) {
    setDir();
    root.querySelectorAll("[data-i18n]").forEach(n => { n.textContent = t(n.dataset.i18n); });
    root.querySelectorAll("[data-i18n-ph]").forEach(n => { n.placeholder = t(n.dataset.i18nPh); });
  }
  function setLang(l) {
    L = l === "en" ? "en" : "ar"; store.set("wonba-lang", L);
    if (window.WONBA && WONBA.setLang) { WONBA.setLang(L); }           // re-renders api.js pages and fires "wonba:lang"
    else document.dispatchEvent(new CustomEvent("wonba:lang", { detail: L }));
  }
  document.addEventListener("wonba:lang", e => { L = e.detail === "en" ? "en" : "ar"; apply(); syncNav(); });

  const ago = ts => {
    if (!ts) return t("pg_never");
    const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
    return s < 90 ? t("pg_ago_s", { n: s }) : s < 5400 ? t("pg_ago_m", { n: Math.round(s / 60) }) : s < 129600 ? t("pg_ago_h", { n: Math.round(s / 3600) }) : t("pg_ago_d", { n: Math.round(s / 86400) });
  };
  const fmtTime = ts => (ts ? new Date(ts * 1000).toLocaleString(L === "ar" ? "ar-SA" : "en-GB") : "—");

  /* ---- navigation ---- */
  const ORDER = [["/workspace", "nav_workspace"], ["/projects", "nav_projects"], ["/skills", "nav_skills"], ["/models", "nav_models"],
                 ["/devices", "nav_devices"], ["/billing", "nav_billing"], ["/settings", "nav_settings"]];
  let user;                       // undefined = unknown yet, null = signed out
  const userP = (() => { let p; return () => (p ||= fetch("/api/auth/me", { credentials: "same-origin" }).then(r => r.json()).then(j => j.user || null).catch(() => null)); })();
  const isAdmin = u => u && (u.role === "admin" || u.role === "owner");
  const current = href => location.pathname === href || location.pathname === href + ".html";

  function fillLinks(links) {
    const keep = new Map([...links.querySelectorAll("a")].map(a => [a.getAttribute("href"), a]));
    const out = [];
    const home = keep.get("/"); if (home) out.push(home);
    for (const [href, key] of ORDER) { const a = keep.get(href) || (() => { const n = el("a"); n.href = href; return n; })(); a.textContent = t(key); out.push(a); }
    const acc = keep.get("/account"); if (acc) out.push(acc);
    if (isAdmin(user)) { const a = keep.get("/admin") || (() => { const n = el("a"); n.href = "/admin"; return n; })(); a.textContent = t("nav_admin"); out.push(a); }
    out.forEach(a => { if (current(a.getAttribute("href"))) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    const same = out.length === links.children.length && out.every((a, i) => links.children[i] === a);
    if (!same) links.replaceChildren(...out);
    else out.forEach((a, i) => { if (a.textContent !== links.children[i].textContent) links.children[i].textContent = a.textContent; });
  }

  let barLinks = null, barBtn = null;
  function syncNav() {
    if (user === undefined) return;
    const nav = document.getElementById("nav");
    if (nav) {                                                   // api.js page: augment its links when signed in
      const links = nav.querySelector(".links");
      if (links && user && links.querySelector('a[href="/workspace"]')) { obs.disconnect(); fillLinks(links); obs.observe(nav, { childList: true, subtree: true }); }
    } else if (barLinks) {
      fillLinks(barLinks); if (barBtn) barBtn.textContent = t("lang_toggle");
    }
  }
  const obs = new MutationObserver(() => syncNav());

  function legacyBar() {                                          // pages without api.js nav (workspace, devices, billing, admin)
    if (document.getElementById("nav") || document.querySelector(".wb-bar") || !user) return;
    const css = el("style"); css.textContent = ".wb-bar{display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:8px max(3vw,12px);background:#14122a;border-bottom:1px solid #2c2853;font:500 14px system-ui,sans-serif;position:sticky;top:0;z-index:30}" +
      ".wb-bar a{color:#a7a3cc;text-decoration:none;padding:6px 12px;border-radius:999px}.wb-bar a:hover,.wb-bar a[aria-current=page]{color:#eceaff;background:#1c1938}" +
      ".wb-bar .wb-links{display:flex;gap:4px;flex-wrap:wrap}.wb-bar .wb-brand{font-weight:700;color:#eceaff;letter-spacing:.04em;margin-inline-end:8px}" +
      ".wb-bar button{margin-inline-start:auto;min-height:36px;padding:0 12px;border-radius:10px;border:1px solid #2c2853;background:transparent;color:#eceaff;font:inherit;cursor:pointer}" +
      "@media(max-width:760px){.wb-bar .wb-links{order:3;width:100%;overflow-x:auto;flex-wrap:nowrap}.wb-bar a{flex:none}}";
    document.head.append(css);
    const bar = el("header", "wb-bar"); barLinks = el("nav", "wb-links"); barLinks.setAttribute("aria-label", "main");
    const brand = el("a", "wb-brand", "WONBA"); brand.href = "/";
    barLinks.append(brand);
    const own = document.getElementById("langBtn") || document.getElementById("lang");   // billing/admin already carry a language button
    bar.append(barLinks);
    if (!own) { barBtn = el("button", "", t("lang_toggle")); barBtn.type = "button"; barBtn.onclick = () => setLang(L === "ar" ? "en" : "ar"); bar.append(barBtn); }
    document.body.prepend(bar);
    barLinks.querySelector("a.wb-brand").setAttribute("href", "/");
    fillLinks(barLinks);
    barLinks.firstChild.removeAttribute("aria-current");
  }

  /* ---- shared helper: device picker (remembers the choice) ---- */
  async function devices(select, onChange) {
    const api = (window.WONBA && WONBA.api) || (async p => (await fetch(p, { credentials: "same-origin" })).json());
    const { devices: list } = await api("/api/devices");
    const live = (list || []).filter(d => !d.revoked);
    const want = new URLSearchParams(location.search).get("device") || store.get("wonba-device") || "";
    select.replaceChildren(...live.map(d => { const o = el("option", "", d.name + " · " + t(d.online ? "pg_online" : "pg_offline")); o.value = d.id; return o; }));
    if (!live.length) return null;
    select.value = live.some(d => d.id === want) ? want : live[0].id;
    store.set("wonba-device", select.value);
    select.onchange = () => { store.set("wonba-device", select.value); onChange(select.value); };
    return live.find(d => d.id === select.value);
  }

  window.WBI = Object.freeze({ t, lang: () => L, setLang, ago, fmtTime, devices, el, apply });

  document.addEventListener("DOMContentLoaded", async () => {
    apply();
    user = await userP();
    const nav = document.getElementById("nav");
    if (nav) obs.observe(nav, { childList: true, subtree: true });
    legacyBar(); syncNav();
  });
})();
