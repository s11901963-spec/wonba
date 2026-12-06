/* WONBA: the owner's platform models (Models tab). Keys are sent once to the server,
   stored encrypted there, and never shown again; customers only ever see the tier name. */
(() => {
  const API = (window.WONBA_API || "") + "/api/owner/models";
  const TL = { max: "🔥 ماكس", strong: "🟣 قوي", medium: "🔵 متوسط", light: "🟢 خفيف", fast: "⚡ سريع" };
  const KIND = { openai: "متوافق مع OpenAI (OrcaRouter، DeepSeek، OpenRouter…)", gemini: "Google Gemini (مفتاح AI Studio)" };
  const $ = (s, r = document) => r.querySelector(s);
  const h = (tag, attrs = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null) continue;
      if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    for (const k of kids) if (k !== null && k !== undefined) e.append(k);
    return e;
  };
  const ownerKey = () => { try { return localStorage.getItem("wonba.ownerKey") || ""; } catch { return ""; } };
  const setOwnerKey = v => { try { localStorage.setItem("wonba.ownerKey", v); } catch {} };
  async function api(method, body) {
    const r = await fetch(API, { method, headers: { "Content-Type": "application/json", "x-owner-key": ownerKey() }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j && j.error && j.error.message) || "HTTP " + r.status);
    return j;
  }
  const field = (label, input) => h("label", {}, h("span", {}, label), input);
  const hint = text => h("p", { style: "font-size:14px;color:var(--mute);margin:4px 0 10px" }, text);

  function locked(box, msg) {
    const inp = h("input", { type: "password", class: "mono", dir: "ltr", placeholder: "مفتاح المالك", autocomplete: "off", style: "flex:1" });
    const go = h("button", { class: "yes", type: "button", onclick: () => { const v = inp.value.trim(); if (v) { setOwnerKey(v); load(box); } } }, "دخول");
    inp.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); go.click(); } });
    box.replaceChildren(
      h("h3", { style: "margin:0 0 6px" }, "👑 نماذج المنصة (للمالك)"),
      hint("اربط المستويات الخمسة (ماكس / قوي / متوسط / خفيف / سريع) بنماذجك ومفاتيحك. المفاتيح تُحفظ مشفّرة على الخادم ولا تظهر لأحد، والعملاء يرون اسم المستوى فقط."),
      h("div", { class: "row" }, inp, go),
      h("div", { style: "font-size:14px;margin-top:6px" }, msg || ""));
  }

  async function load(box) {
    box.dataset.state = "loading";
    try { render(box, await api("GET")); box.dataset.state = "ready"; }
    catch (e) { locked(box, "✗ " + e.message); box.dataset.state = "locked"; }
  }

  function modelLine(box, m) {
    const res = h("span", { style: "font-size:13px" });
    const act = (label, fn, cls) => h("button", { type: "button", class: cls, onclick: async () => { res.textContent = "…"; try { await fn(); } catch (e) { res.textContent = "✗ " + e.message; } } }, label);
    const keyIn = h("input", { type: "password", class: "mono", dir: "ltr", placeholder: "المفتاح الجديد", autocomplete: "off", hidden: "" });
    const keySave = act("حفظ المفتاح", async () => { const v = keyIn.value.trim(); if (!v) return void (res.textContent = "اكتب المفتاح أولاً"); await api("POST", { action: "update", id: m.id, api_key: v }); keyIn.value = ""; res.textContent = "✓ حُفظ المفتاح"; }, "yes");
    keySave.hidden = true;
    return h("div", { class: "row", style: "align-items:center;flex-wrap:wrap;gap:6px;margin-top:6px", "data-id": String(m.id) },
      h("span", { class: "mono", dir: "ltr" }, (m.note ? m.note + " · " : "") + (m.model || "تلقائي")),
      h("span", { class: "badge" }, m.key_hint ? "مفتاح " + m.key_hint : "بلا مفتاح"),
      h("span", { class: "badge" }, m.enabled ? "مفعّل" : "متوقف"),
      act("اختبار", async () => { const t = await api("POST", { action: "test", id: m.id }); res.textContent = t.ok ? "✓ يعمل (" + (t.ms / 1000).toFixed(1) + " ث) · " + t.model : "✗ لم يعمل: " + t.error + " (" + t.status + ")"; }),
      act("النماذج المتاحة", async () => { const r = await api("POST", { action: "remote_models", id: m.id }); res.textContent = r.ids.length ? r.ids.slice(0, 12).join("، ") : "لا توجد نماذج"; }),
      act(m.enabled ? "إيقاف" : "تفعيل", async () => { await api("POST", { action: "update", id: m.id, enabled: !m.enabled }); load(box); }),
      act("تغيير المفتاح", async () => { keyIn.hidden = !keyIn.hidden; keySave.hidden = keyIn.hidden; res.textContent = ""; if (!keyIn.hidden) keyIn.focus(); }),
      act("حذف", async () => { if (!confirm("حذف هذا النموذج ومفتاحه من الخادم؟")) return void (res.textContent = ""); await api("POST", { action: "delete", id: m.id }); load(box); }),
      keyIn, keySave, res);
  }

  function render(box, data) {
    const models = Array.isArray(data.models) ? data.models : [];
    const tiers = h("div");
    for (const t of Object.keys(TL)) {
      const rows = models.filter(m => m.tier === t);
      const card = h("div", { class: "m", style: "margin:8px 0", "data-tier": t }, h("strong", {}, TL[t]));
      if (!rows.length) card.append(h("div", { style: "font-size:14px;color:var(--mute)" }, "لا يوجد نموذج خاص لهذا المستوى؛ يُستخدم نموذج المنصة الافتراضي."));
      for (const m of rows) card.append(modelLine(box, m));
      tiers.append(card);
    }
    const sel = (opts, val) => { const s = h("select"); for (const [k, v] of Object.entries(opts)) { const o = h("option", { value: k }, v); if (k === val) o.selected = true; s.append(o); } return s; };
    const fTier = sel(TL, "strong"), fKind = sel(KIND, "openai");
    const fBase = h("input", { class: "mono", dir: "ltr", placeholder: "https://api.orcarouter.ai/v1" });
    const fModel = h("input", { class: "mono", dir: "ltr", placeholder: "deepseek/deepseek-chat" });
    const fKey = h("input", { type: "password", class: "mono", dir: "ltr", autocomplete: "off", placeholder: "المفتاح" });
    const fNote = h("input", { placeholder: "وصف قصير (اختياري)", maxlength: "80" });
    const msg = h("div", { style: "font-size:14px;margin-top:6px" });
    const kindUI = () => { const g = fKind.value === "gemini"; fBase.placeholder = g ? "اتركه فارغاً (خدمة جوجل الافتراضية)" : "https://api.orcarouter.ai/v1"; fModel.placeholder = g ? "اتركه فارغاً = أحدث نموذج تلقائياً" : "deepseek/deepseek-chat"; };
    fKind.addEventListener("change", kindUI); kindUI();
    const add = h("button", { class: "yes", type: "submit" }, "إضافة وربط بالمستوى");
    const form = h("form", { class: "grid", style: "margin-top:6px" },
      field("المستوى", fTier), field("نوع الخدمة", fKind), field("رابط الخدمة", fBase), field("اسم النموذج", fModel), field("المفتاح (يُحفظ مشفّراً على الخادم)", fKey), field("وصف", fNote),
      h("div", { class: "row", style: "align-items:end" }, add));
    form.addEventListener("submit", async e => {
      e.preventDefault(); msg.textContent = "…"; add.disabled = true;
      try {
        const body = { action: "add", tier: fTier.value, kind: fKind.value, base_url: fBase.value.trim().replace(/\/+$/, ""), model: fModel.value.trim(), api_key: fKey.value.trim(), note: fNote.value.trim() };
        if (!body.api_key) throw new Error("اكتب المفتاح");
        if (body.kind === "openai" && (!/^https:\/\//.test(body.base_url) || !body.model)) throw new Error("النوع المتوافق مع OpenAI يحتاج رابطاً يبدأ بـ https:// واسم نموذج");
        const r = await api("POST", body); fKey.value = "";
        const t = await api("POST", { action: "test", id: r.id }).catch(() => null);
        await load(box);
        const note = $("#ownerModelsMsg", box);
        if (note) note.textContent = t && t.ok ? "✓ أُضيف ويعمل · " + t.model : "✓ أُضيف. الاختبار: " + (t ? "✗ " + t.error + " (" + t.status + ")" : "تعذّر");
      } catch (err) { msg.textContent = "✗ " + err.message; } finally { add.disabled = false; }
    });
    const recent = Array.isArray(data.recent) ? data.recent : [];
    const log = h("div", { style: "font-size:13px;color:var(--mute);margin-top:6px" });
    for (const r of recent.slice(0, 10)) log.append(h("div", { class: "mono", dir: "ltr" }, new Date(r.created_at).toLocaleTimeString() + " · " + (TL[r.tier] || r.tier) + " · " + (r.ok ? "✓" : "✗ " + r.error) + " · " + r.ms + "ms"));
    const out = h("button", { type: "button", onclick: () => { setOwnerKey(""); locked(box, ""); } }, "خروج");
    box.replaceChildren(
      h("div", { class: "row", style: "align-items:center;justify-content:space-between" }, h("h3", { style: "margin:0" }, "👑 نماذج المنصة (للمالك)"), out),
      hint("هذه النماذج تخدم كل العملاء حسب المستوى. المفاتيح مشفّرة على الخادم ولا تُعرض، والعملاء لا يرون أسماء النماذج."),
      h("div", { id: "ownerModelsMsg", style: "font-size:14px" }), tiers,
      h("h4", { style: "margin:16px 0 4px" }, "إضافة نموذج للمنصة"), form, msg,
      recent.length ? h("h4", { style: "margin:16px 0 4px" }, "آخر الطلبات") : null, recent.length ? log : null);
  }

  function mount() {
    const sec = $("#models");
    if (!sec || $("#ownerModels")) return;
    const box = h("div", { id: "ownerModels", style: "margin-top:22px;padding-top:14px;border-top:1px solid var(--line)" });
    sec.append(box);
    locked(box, "");
    if (ownerKey()) load(box);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
