/* WONBA owner dashboard: every control calls a real /api/admin endpoint. Data is rendered as text only. */
(() => {
  "use strict";
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const el = (t, txt, cls) => { const e = document.createElement(t); if (txt != null) e.textContent = txt; if (cls) e.className = cls; return e; };
  const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|;\s*)wonba_csrf=([^;]+)/) || [])[1] || "");
  async function api(path, body) {
    const r = await fetch(path, { method: body ? "POST" : "GET", credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json", "X-CSRF": csrf() } : {}, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({ ok: false, error: "HTTP " + r.status }));
    if (!r.ok || j.ok === false) { const e = new Error(j.error || "HTTP " + r.status); e.status = r.status; throw e; }
    return j;
  }
  const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
  let lang = store.get("wonba-lang") || "ar", me = null, upage = 1;
  const EN = { title: "Owner dashboard", home: "Home", gateTitle: "Owners and admins only", login: "Sign in", tOverview: "Overview",
    tUsers: "Users", tPlans: "Plans", tPayments: "Payments", tSettings: "Settings", tModels: "Models", tLogs: "Logs",
    stats: "Live figures from the database", refresh: "Refresh", search: "Search", email: "Email", name: "Name", role: "Role",
    status: "Status", plan: "Plan", lastLogin: "Last sign-in", actions: "Actions", nameAr: "Name (Arabic)", nameEn: "Name (English)",
    price: "Price (SAR/month)", limits: "Limits", planEdit: "Add or edit a plan", limitsJson: "Limits (JSON, -1 = unlimited)",
    features: "Features (one per line)", active: "Active", save: "Save", amount: "Amount", provider: "Provider", date: "Date",
    smtp: "Email (SMTP)", security: "Security", smtpPass: "SMTP password (never shown)", from: "From", ownerEmail: "Owner admin email",
    supportEmail: "Support email", siteName: "Product name", payProvider: "Payment provider", paySecret: "Payment secret key (never shown)",
    payHook: "Webhook secret (never shown)", testEmail: "Send test email", kind: "Kind", model: "Model", key: "Key",
    addModel: "Add a platform model", label: "Brand name", apiKey: "API key (never shown)", default: "Default",
    adminLog: "Admin actions and errors", actor: "By", action: "Action", target: "Target", details: "Details", outbox: "Email outbox",
    to: "To", subject: "Subject", error: "Error" };
  const L = (ar, en) => (lang === "en" ? en : ar);
  function tr() {
    for (const e of $$("[data-t]")) {
      const n = [...e.childNodes].find(x => x.nodeType === 3 && x.nodeValue.trim()); if (!n) continue;
      if (!e.dataset.ar) e.dataset.ar = n.nodeValue;
      n.nodeValue = lang === "en" ? (EN[e.dataset.t] || e.dataset.ar) : e.dataset.ar;
    }
    document.documentElement.lang = lang; document.documentElement.dir = lang === "en" ? "ltr" : "rtl"; $("#lang").textContent = lang === "en" ? "ع" : "EN";
  }
  function toast(msg, err) { const t = $("#toast"); t.textContent = msg; t.className = "show" + (err ? " err" : ""); clearTimeout(toast.h); toast.h = setTimeout(() => (t.className = ""), 4500); }
  const fail = e => toast("✗ " + e.message, true);
  const dt = ts => (ts ? new Date(ts * 1000).toLocaleString(lang === "en" ? "en-GB" : "ar-SA") : "—");
  const sar = h => ((h || 0) / 100).toFixed(2);
  function rowOf(cells) { const tr = el("tr"); for (const c of cells) { const td = el("td"); if (c instanceof Node) td.append(c); else td.textContent = c ?? ""; tr.append(td); } return tr; }
  function btn(txt, fn, cls) { const b = el("button", txt, cls); b.type = "button"; b.onclick = () => fn(b); return b; }

  // ---------------------------------------------------------------- tabs
  const loaders = {};
  function show(p) { $$("#tabs button").forEach(b => b.classList.toggle("sel", b.dataset.p === p)); $$("main section").forEach(s => s.classList.toggle("sel", s.dataset.p === p)); loaders[p]?.().catch(fail); }
  $("#tabs").onclick = e => { const p = e.target.closest("button")?.dataset.p; if (p) show(p); };

  // ---------------------------------------------------------------- overview
  const CARDS = [["users_total", "المستخدمون", "Users"], ["users_active_30d", "نشطون (30 يوماً)", "Active (30 days)"], ["free_users", "مجانيون", "Free"],
    ["paid_users", "مشتركون مدفوعون", "Paid"], ["revenue_month_sar", "إيرادات الشهر (ريال)", "Revenue this month (SAR)"],
    ["new_subscriptions_month", "اشتراكات جديدة هذا الشهر", "New subscriptions"], ["canceled_subscriptions_month", "اشتراكات ملغاة هذا الشهر", "Canceled"],
    ["users_registered_month", "تسجيلات هذا الشهر", "Sign-ups this month"], ["failed_payments_month", "مدفوعات فاشلة هذا الشهر", "Failed payments"],
    ["users_suspended", "حسابات موقوفة", "Suspended"], ["devices_active", "أجهزة مرتبطة", "Linked devices"], ["emails_failed_month", "رسائل لم تُرسل", "Emails not sent"]];
  loaders.overview = async () => {
    const s = await api("/api/admin/stats"); const box = $("#cards"); box.replaceChildren();
    for (const [k, ar, en] of CARDS) { const c = el("div", null, "card"); const v = el("b", k === "revenue_month_sar" ? Number(s[k]).toFixed(2) : String(s[k] ?? 0)); v.id = "st-" + k; c.append(el("span", L(ar, en)), v); box.append(c); }
    const m = me.modules; $("#mods").textContent = L(`الوحدات: الفوترة ${m.billing ? "✓" : "✗"} · البريد ${m.mailer ? (me.mail_configured ? "✓" : "غير مضبوط") : "✗"} · الأجهزة ${m.devices ? "✓" : "✗"}`,
      `Modules: billing ${m.billing ? "✓" : "✗"} · mail ${m.mailer ? (me.mail_configured ? "✓" : "not configured") : "✗"} · devices ${m.devices ? "✓" : "✗"}`);
  };
  $("#refreshStats").onclick = () => loaders.overview().catch(fail);

  // ---------------------------------------------------------------- users
  loaders.users = async () => {
    const q = new URLSearchParams({ q: $("#uq").value, status: $("#ust").value, page: upage, per: 25 });
    const r = await api("/api/admin/users?" + q); const tb = $("#urows"); tb.replaceChildren();
    for (const u of r.users) {
      const acts = el("div", null, "row"), editable = u.role !== "owner" && u.id !== me.user.id && (u.role !== "admin" || me.owner);
      if (editable) acts.append(btn(u.status === "suspended" ? L("تفعيل", "Unsuspend") : L("إيقاف", "Suspend"), async () => {
        await api(`/api/admin/users/${u.id}/${u.status === "suspended" ? "unsuspend" : "suspend"}`, {}); toast("✓"); loaders.users(); }, u.status === "suspended" ? "" : "danger"));
      if (editable && me.owner) { const sel = el("select"); for (const r2 of ["user", "admin"]) { const o = el("option", r2); o.value = r2; sel.append(o); } sel.value = u.role;
        sel.onchange = () => api(`/api/admin/users/${u.id}/role`, { role: sel.value }).then(() => toast("✓"), e => { fail(e); sel.value = u.role; }); acts.append(sel); }
      const st = el("span", u.status, "st-" + u.status);
      tb.append(rowOf([u.id, el("span", u.email, "mono"), u.name, u.role, st, u.plan_id ? `${u.plan_id} (${sar(u.price_halalas)})` : L("مجاني", "free"), dt(u.last_login), acts]));
    }
    $("#upage").textContent = `${r.page} / ${Math.max(1, Math.ceil(r.total / r.per))} · ${r.total}`;
    $("#uprev").disabled = r.page <= 1; $("#unext").disabled = r.page * r.per >= r.total;
  };
  $("#userSearch").onsubmit = e => { e.preventDefault(); upage = 1; loaders.users().catch(fail); };
  $("#uprev").onclick = () => { upage = Math.max(1, upage - 1); loaders.users().catch(fail); };
  $("#unext").onclick = () => { upage++; loaders.users().catch(fail); };

  // ---------------------------------------------------------------- plans
  loaders.plans = async () => {
    const tb = $("#prows"); tb.replaceChildren();
    let r; try { r = await api("/api/admin/plans"); } catch (e) { tb.append(rowOf([e.message])); return; }
    for (const p of r.plans) {
      const lim = typeof p.limits === "string" ? p.limits : JSON.stringify(p.limits || {});
      tb.append(rowOf([el("span", p.id, "mono"), p.name_ar, p.name_en, sar(p.price_halalas), el("span", lim, "mono"), p.active ? "✓" : "✗",
        btn(L("تعديل", "Edit"), () => { $("#pl_id").value = p.id; $("#pl_ar").value = p.name_ar || ""; $("#pl_en").value = p.name_en || ""; $("#pl_price").value = sar(p.price_halalas);
          $("#pl_limits").value = lim; const f = typeof p.features === "string" ? JSON.parse(p.features || "[]") : p.features || []; $("#pl_feat").value = f.join("\n"); $("#pl_active").value = p.active ? "1" : "0"; })]));
    }
  };
  $("#planForm").onsubmit = async e => { e.preventDefault();
    let limits; try { limits = JSON.parse($("#pl_limits").value || "{}"); } catch { return toast(L("الحدود ليست JSON صحيحاً", "Limits are not valid JSON"), true); }
    try { await api("/api/admin/plans", { id: $("#pl_id").value.trim(), name_ar: $("#pl_ar").value, name_en: $("#pl_en").value, price_sar: Number($("#pl_price").value || 0),
      limits, features: $("#pl_feat").value.split("\n").map(s => s.trim()).filter(Boolean), active: $("#pl_active").value === "1" }); toast("✓"); loaders.plans(); } catch (er) { fail(er); } };

  // ---------------------------------------------------------------- payments
  loaders.payments = async () => {
    const tb = $("#payrows"); tb.replaceChildren();
    const r = await api("/api/admin/payments?status=" + encodeURIComponent($("#payStatus").value));
    for (const p of r.payments) tb.append(rowOf([el("span", p.id, "mono"), el("span", p.email || "", "mono"), p.plan_id, sar(p.amount_halalas) + " " + (p.currency || "SAR"),
      p.status, p.provider, dt(p.paid_at || p.created), p.status === "pending" ? btn(L("تأكيد الدفع", "Confirm payment"), async () => { await api(`/api/admin/payments/${p.id}/confirm`, {}); toast("✓"); loaders.payments(); }, "pri") : ""]));
  };
  $("#payLoad").onclick = () => loaders.payments().catch(fail);

  // ---------------------------------------------------------------- settings (owner)
  const SECRETS = ["smtp_password", "payment_secret_key", "payment_webhook_secret"];
  function fillSettings(r) { for (const [k, v] of Object.entries(r.settings)) { const i = $("#s_" + k); if (i) i.value = v ?? ""; }
    for (const k of SECRETS) { $("#k_" + k).textContent = r.secrets_set[k] ? L("✓ محفوظ (مخفي)", "✓ stored (hidden)") : L("غير محفوظ", "not set"); $("#x_" + k).value = ""; } }
  loaders.settings = async () => fillSettings(await api("/api/admin/settings"));
  $("#setForm").onsubmit = async e => { e.preventDefault(); const body = {};
    for (const i of $$("#setForm [id^=s_]")) body[i.id.slice(2)] = i.type === "number" ? (i.value ? Number(i.value) : "") : i.value.trim();
    for (const k of SECRETS) { const v = $("#x_" + k).value; if (v) body[k] = v; }
    try { fillSettings(await api("/api/admin/settings", body)); toast("✓"); } catch (er) { fail(er); } };
  $("#testMail").onsubmit = async e => { e.preventDefault(); $("#tm_res").textContent = "…";
    try { const r = await api("/api/admin/test-email", { to: $("#tm_to").value.trim() || undefined }); $("#tm_res").textContent = r.result.status + (r.result.error ? " — " + r.result.error : ""); }
    catch (er) { $("#tm_res").textContent = "✗ " + er.message; } };

  // ---------------------------------------------------------------- models (owner)
  const embRefresh = async () => {
    const s = await api("/api/admin/models/embedded"); const T = { strong: "قوي", medium: "متوسط", light: "خفيف" };
    const have = Object.keys(s.models).map(t => `${T[t]}: ${s.models[t].file} (${(s.models[t].size / 2 ** 30).toFixed(2)} GB)${s.enabled_tiers.includes(t) ? " ✓ معتمد" : ""}`);
    $("#embStatus").textContent = `المحرك: ${s.runtime.installed ? "✓ " + (s.runtime.tag || "") : "غير مثبّت"} · ذاكرة الخادم ${s.ram_gb} GB (الموصى به: ${T[s.recommended_tier]}) · ` + (have.join(" | ") || "لا نماذج");
  };
  $("#embInstall").onclick = async () => { const r = $("#embRes");
    try { await api("/api/admin/models/embedded/install", { tier: $("#embTier").value }); r.textContent = "…";
      const t = setInterval(async () => { const j = await api("/api/admin/models/embedded/job"); const p = j.progress || {};
        r.textContent = j.running ? `${p.label || ""} ${p.total ? Math.round(100 * p.done / p.total) + "%" : ""}` : (j.error ? "✗ " + j.error : "✓");
        if (!j.running) { clearInterval(t); embRefresh(); } }, 2000); } catch (e) { r.textContent = "✗ " + e.message; } };
  const embSet = enabled => async () => { try { await api("/api/admin/models/embedded/enable", { enabled }); toast("✓"); embRefresh(); loaders.models(); } catch (e) { fail(e); } };
  $("#embEnable").onclick = embSet(true); $("#embDisable").onclick = embSet(false);
  loaders.models = async () => {
    embRefresh().catch(() => {});
    const r = await api("/api/admin/models"); const sel = $("#m_kind");
    if (!sel.options.length) for (const k of r.kinds) { const o = el("option", k); o.value = k; sel.append(o); }
    const tb = $("#mrows"); tb.replaceChildren();
    for (const m of r.models) { const res = el("span", "", "chip");
      tb.append(rowOf([el("span", m.id + (m.default ? " ★" : ""), "mono"), m.kind + " · " + ({strong: "قوي", medium: "متوسط", light: "خفيف"}[m.tier] || "متوسط"), el("span", m.base_url, "mono"), m.model, m.key_set ? "✓" : "—",
        (() => { const d = el("div", null, "row"); d.append(btn(L("اختبار", "Test"), async () => { res.textContent = "…"; try { const t = await api(`/api/admin/models/${m.id}/test`, {});
          res.textContent = t.reachable ? "✓ " + t.models.slice(0, 4).join(", ") : "✗ " + t.error; } catch (e) { res.textContent = "✗ " + e.message; } }),
          btn(L("حذف", "Delete"), async () => { await api(`/api/admin/models/${m.id}/delete`, {}); loaders.models(); }, "danger"), res); return d; })()])); }
  };
  $("#modelForm").onsubmit = async e => { e.preventDefault();
    try { await api("/api/admin/models", { id: $("#m_id").value.trim(), kind: $("#m_kind").value, base_url: $("#m_base").value.trim(), model: $("#m_model").value.trim(),
      label: $("#m_label").value.trim(), api_key: $("#m_key").value || undefined, default: $("#m_def").value === "1", tier: $("#m_tier").value }); $("#m_key").value = ""; toast("✓"); loaders.models(); } catch (er) { fail(er); } };

  // ---------------------------------------------------------------- logs
  loaders.logs = async () => {
    const [l, o] = await Promise.all([api("/api/admin/logs?limit=200"), api("/api/admin/outbox?limit=100")]);
    $("#lrows").replaceChildren(...l.logs.map(x => rowOf([dt(x.ts), el("span", x.actor || (x.actor_id ?? "system"), "mono"), x.action, x.target, el("span", JSON.stringify(x.detail), "mono")])));
    $("#orows").replaceChildren(...o.outbox.map(x => rowOf([dt(x.ts), el("span", x.to_addr, "mono"), x.subject, x.status, x.error])));
  };
  $("#logLoad").onclick = () => loaders.logs().catch(fail);

  // ---------------------------------------------------------------- boot
  $("#lang").onclick = () => { lang = lang === "en" ? "ar" : "en"; store.set("wonba-lang", lang); tr(); show($("#tabs button.sel")?.dataset.p || "overview"); };
  $("#theme").onclick = () => { const h = document.documentElement, t = h.dataset.theme === "light" ? "dark" : "light"; h.dataset.theme = t; document.body.dataset.theme = t; store.set("wonba-theme", t); };
  const th = store.get("wonba-theme"); if (th) { document.documentElement.dataset.theme = th; document.body.dataset.theme = th; }
  tr();
  api("/api/admin/me").then(r => {
    me = r; $("#who").textContent = r.user.email; $("#role").textContent = r.user.role;
    if (!r.owner) $$("[data-owner]").forEach(b => b.remove());
    $("#main").hidden = false; show("overview");
  }).catch(e => { $("#gate").hidden = false; $("#gateMsg").textContent = e.status === 401 ? L("سجّل الدخول بحساب المالك أو مشرف.", "Sign in with an owner or admin account.") : e.message; });
})();
