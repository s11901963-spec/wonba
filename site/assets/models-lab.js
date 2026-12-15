/* WONBA: the owner's model development dashboard. Every number comes from GET /api/models/lab (owner only): the
   server's real level models, the model registry, the monitoring record and the lab history that the CI workflows keep.
   Five kinds are shown apart and never mixed: weight training, adapter training, memory improvement, skill
   acquisition, prompt optimization. An empty kind says so plainly. */
(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const ls = (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } };
  const BASE = (window.WONBA_API || "").replace(/\/+$/, "");
  const API = BASE + "/api/models/lab";
  const GPU_API = BASE + "/api/models/gpu_train";
  const h = (tag, attrs, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) e.setAttribute(k, v === true ? "" : v);
    for (const k of kids.flat()) if (k != null && k !== false) e.append(k instanceof Node ? k : String(k));
    return e;
  };
  const card = (title, note, ...kids) => h("section", { class: "card" }, h("h2", {}, title), note ? h("p", { class: "note" }, note) : null, ...kids);
  const empty = (t) => h("p", { class: "empty" }, t);
  const mono = (t) => h("span", { class: "mono" }, t);
  const pct = (v) => (v == null ? "—" : `${Number(v).toFixed(1)}`);
  const short = (s, n = 12) => String(s || "").slice(0, n);
  const table = (heads, rows) => rows.length ? h("div", { class: "tbl" }, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x) => h("th", {}, x)))),
    h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => (c instanceof Node ? h("td", {}, c) : h("td", {}, c == null ? "—" : String(c))))))))) : null;
  const STATUS = { "awaiting-approval": ["اجتاز التقييم، ينتظر موافقتك", "wait"], active: ["معتمد ويعمل", "ok"], approved: ["معتمد", "ok"],
    rejected: ["مرفوض", "bad"], failed: ["فشل", "bad"], unusable: ["غير صالح (البصمة لا تطابق)", "bad"], retired: ["سابق", ""],
    "rolled-back": ["تم التراجع عنه", ""], candidate: ["مرشّح", "wait"] };
  const status = (s) => { const [t, c] = STATUS[s] || [s || "—", ""]; return h("span", { class: "st " + c }, t); };
  const SUITE = { tools: "اختيار الأدوات (مجموعة WONBA الثابتة)", heldout: "اختيار الأدوات (عناصر محجوزة من البيانات)", reasoning: "الاستدلال",
    coding: "البرمجة (اختبارات حقيقية)", screen: "التحكم بالشاشة", planning: "التخطيط", memory: "استرجاع الذاكرة" };
  const VERDICT = { better: "أفضل بفرق مؤكد", maybe_better: "أفضل بفرق غير مؤكد", not_better: "ليس أفضل", regression: "تراجع" };
  const TRAIN = { lora: "قابل للتدريب هنا (LoRA)", "not-here": "أوزان مفتوحة، أكبر من أجهزتنا", none: "واجهة برمجية فقط: لا يُدرَّب" };

  function gate(msg, detail) {
    const g = $("#gate");
    g.replaceChildren(h("p", {}, msg), detail ? h("p", { class: "empty" }, detail) : null);
    g.hidden = false;
    $("#body").hidden = true;
  }

  async function load() {
    const key = ls("wonba.ownerKey"), tok = ls("wonba.session");
    if (!key && !tok) {
      gate("هذا القسم لمالك WONBA فقط.", "سجّل الدخول بحساب المالك، أو فعّل وضع المالك من الإعدادات.");
      return;
    }
    let r;
    try {
      r = await fetch(API, { cache: "no-store", headers: { ...(key ? { "x-owner-key": key } : {}), ...(tok ? { Authorization: "Bearer " + tok } : {}) } });
    } catch (e) {
      gate("تعذّر الوصول إلى خادم WONBA.", String(e && e.message || e));
      return;
    }
    const j = await r.json().catch(() => ({}));
    if (r.status === 403) { try { localStorage.removeItem("wonba.isOwner"); } catch { /* storage off */ } gate("هذا القسم لمالك WONBA فقط.", "الحساب الحالي ليس حساب المالك."); return; }
    if (!r.ok) { gate("لم يرجع الخادم البيانات.", (j.error && j.error.message) || "HTTP " + r.status); return; }
    try { localStorage.setItem("wonba.isOwner", "1"); } catch { /* storage off */ }
    $("#gate").hidden = true;
    render(j);
  }

  function evalRows(v) {
    const cmp = (v.evaluations && v.evaluations.comparison) || {};
    return Object.entries(cmp).map(([s, c]) => [SUITE[s] || s, mono(`${c.n}`), mono(pct(c.baseline)), mono(pct(c.candidate)),
      h("span", { class: "mono " + (c.delta > 0 ? "up" : c.delta < 0 ? "down" : "") }, (c.delta > 0 ? "+" : "") + pct(c.delta)),
      mono(`${c.wins} / ${c.losses}`), mono(String(c.p))]);
  }

  function versionCard(v, bases) {
    const b = bases[v.base] || {};
    const ck = v.checkpoint || {};
    const files = Object.entries(ck.files || {});
    const main = files.find(([f]) => /safetensors|\.bin$/.test(f)) || files[0];
    const t = v.evaluations && v.evaluations.target_combined;
    const hw = v.hardware || {};
    const cfg = v.config || {};
    return h("div", { class: "kind" },
      h("h3", {}, h("span", { class: "mono" }, v.id), " ", status(v.status)),
      h("p", { class: "note" }, `${v.kind_label || v.kind} · المهمة: ${v.task} · الأساس: `, mono(`${b.model || v.base}@${short(b.revision)}`),
        ` (${b.license || "—"}) · الإصدار السابق: `, mono(v.previous || "الأوزان الأصلية")),
      t ? h("p", {}, "الهدف قبل وبعد على نفس العناصر: ", mono(`${pct(t.baseline)} → ${pct(t.candidate)}`), ` (${t.n} عنصر، أفضل في ${t.wins} وأسوأ في ${t.losses}، p = `, mono(String(t.p)), ")") : null,
      table(["المجموعة", "عناصر", "قبل", "بعد", "الفرق", "أفضل / أسوأ", "p"], evalRows(v)) || empty("لا يوجد تقييم مسجّل لهذا الإصدار."),
      h("ul", { class: "reasons" }, ((v.decision && v.decision.reasons) || []).map((x) => h("li", { class: "ltr" }, x))),
      h("details", {}, h("summary", {}, "البيانات والإعدادات ونقطة الحفظ والجهاز"),
        h("p", { class: "note" }, "مجموعة البيانات: ", mono((v.dataset && v.dataset.version) || "—"), " · ",
          ((v.dataset && v.dataset.sources) || []).map((s) => `${s.id}@${short(s.revision, 10)} (${s.license})`).join("، ")),
        h("p", { class: "note" }, "التدريب: ", mono(`${cfg.method || (cfg.plan && cfg.plan.method) || "lora"} rank ${cfg.rank ?? "—"} lr ${cfg.lr ?? "—"} · ${cfg.examples_seen ?? "—"} مثال · ${cfg.minutes ?? "—"} دقيقة · ${cfg.device || "—"} ${cfg.dtype || ""}`)),
        v.training && v.training.validation_loss_before != null ? h("p", { class: "note" }, "خسارة التحقق قبل وبعد: ", mono(`${v.training.validation_loss_before} → ${v.training.validation_loss_after}`)) : null,
        h("p", { class: "note" }, "نقطة الحفظ: ", main ? mono(`${main[0]} sha256 ${short(main[1], 16)}…`) : "لا يوجد ملف محفوظ",
          ck.location ? [" · ", h("a", { href: (v.run && v.run.url) || "#", target: "_blank", rel: "noopener" }, "ملفات التشغيل")] : null),
        h("p", { class: "note" }, "الجهاز: ", mono(`${(hw.cpu && hw.cpu.cores) || "—"} أنوية · ${hw.ram_gb ?? "—"} GB RAM · ${(hw.gpus || []).length ? hw.gpus.map((g) => g.name).join(", ") : "بدون GPU"} · ${hw.disk_free_gb ?? "—"} GB قرص`)),
        v.run ? h("p", { class: "note" }, h("a", { href: v.run.url, target: "_blank", rel: "noopener" }, "سجل التشغيل على GitHub")) : null));
  }

  function gpuTrainCard() {
    const modelInput = h("input", { type: "text", id: "gpuModel", placeholder: "Qwen/Qwen2.5-7B-Instruct", style: "width:100%;max-width:360px" });
    const taskInput = h("input", { type: "text", id: "gpuTask", placeholder: "tool-choice", style: "width:160px" });
    const budgetInput = h("input", { type: "number", id: "gpuBudget", value: "60", min: "5", max: "240", style: "width:90px" });
    const dryRun = h("input", { type: "checkbox", id: "gpuDryRun", checked: true });
    const result = h("p", { class: "note", id: "gpuResult" }, "لا يُنشئ أي شيء مالاً إلا بعد إلغاء وضع «تقدير التكلفة فقط» عمداً.");
    const btn = h("button", { type: "button", id: "gpuGo" }, "ابدأ");
    btn.addEventListener("click", async () => {
      const key = ls("wonba.ownerKey"), tok = ls("wonba.session");
      const model = modelInput.value.trim();
      if (!model) { result.textContent = "اكتب معرّف نموذج أولاً."; return; }
      btn.disabled = true;
      result.textContent = "جارٍ الإرسال…";
      try {
        const r = await fetch(GPU_API, {
          method: "POST",
          headers: { "content-type": "application/json", ...(key ? { "x-owner-key": key } : {}), ...(tok ? { Authorization: "Bearer " + tok } : {}) },
          body: JSON.stringify({ model, task: taskInput.value.trim() || "tool-choice", budget_minutes: Number(budgetInput.value) || 60, dry_run: !!dryRun.checked }),
        });
        const j = await r.json().catch(() => ({}));
        result.textContent = r.ok ? (j.note || "تم الإرسال.") : ((j.error && j.error.message) || ("HTTP " + r.status));
      } catch (e) {
        result.textContent = "تعذّر الوصول إلى خادم WONBA: " + String((e && e.message) || e);
      } finally {
        btn.disabled = false;
      }
    });
    return card("ابدأ تدريباً حقيقياً على معالج رسومي سحابي", "يستأجر معالجاً رسومياً حقيقياً (RunPod) عبر GitHub Actions لتدريب نموذج أكبر من حدود أجهزة CI المجانية (انظر docs/systems/gpu-training-bridge.md). فعّل «تقدير التكلفة فقط» دائماً أولاً: لا يُنشئ معالجاً ولا ينفق مالاً، ويُظهر التكلفة المتوقعة فقط.",
      h("div", { style: "display:flex;flex-wrap:wrap;gap:8px;align-items:center" },
        h("label", {}, "النموذج: ", modelInput), h("label", {}, "المهمة: ", taskInput), h("label", {}, "حد الدقائق: ", budgetInput),
        h("label", {}, dryRun, " تقدير التكلفة فقط (لا تدريب حقيقي)"), btn),
      result);
  }

  function kindBox(title, tag, what, items, line) {
    return h("div", { class: "kind" }, h("h3", {}, title), h("span", { class: "tag" }, tag), h("p", { class: "note" }, what),
      items.length ? h("ul", {}, items.map(line)) : empty("لا توجد سجلات لهذا النوع بعد."));
  }

  function render(d) {
    const reg = d.registry || { versions: [], bases: {} };
    const versions = (reg.versions || []).slice().reverse();
    const k = d.kinds || {};
    const incidents = [...((d.monitor && d.monitor.incidents) || []), ...((reg.incidents) || [])];
    const body = $("#body");
    body.replaceChildren();
    body.hidden = false;
    const count = (s) => versions.filter((v) => v.status === s).length;
    body.append(h("section", { class: "kpis" },
      h("div", { class: "card kpi" }, h("b", {}, versions.length), h("span", {}, "إصدار مدرّب مسجّل")),
      h("div", { class: "card kpi" }, h("b", {}, count("active") + count("approved")), h("span", {}, "معتمد")),
      h("div", { class: "card kpi" }, h("b", {}, count("awaiting-approval")), h("span", {}, "ينتظر موافقتك")),
      h("div", { class: "card kpi" }, h("b", {}, count("rejected") + count("failed")), h("span", {}, "مرفوض أو فاشل")),
      h("div", { class: "card kpi" }, h("b", {}, incidents.length), h("span", {}, "حادثة مسجّلة"))));

    body.append(gpuTrainCard());

    const levels = Object.entries(d.active || {});
    body.append(card("النموذج العامل الآن", "النموذج الأول المفعّل لكل مستوى في الخادم. لا يتغير بالتدريب إلا بعد موافقتك.",
      table(["المستوى", "النموذج"], levels.map(([t, m]) => [t, m ? mono(m) : "لا يوجد"])) || empty("لا توجد مستويات مسجّلة.")));

    body.append(card("خمسة أنواع من التحسين، كل نوع وحده", "تدريب الأوزان والمحوّلات يغيّر النموذج نفسه. الذاكرة والمهارات والتعليمات تغيّر ما حوله فقط، وأوزانه كما هي.",
      h("div", { class: "kinds" },
        kindBox("تدريب الأوزان", "تدريب أوزان", "أوزان جديدة كاملة للنموذج (ضبط دقيق كامل).", k.weight_training || [],
          (v) => h("li", {}, mono(v.id), " ", status(v.status))),
        kindBox("تدريب المحوّلات", "تدريب محوّل", "ملف LoRA صغير فوق الأوزان الأصلية، والأصل لا يُمس.", k.adapter_training || [],
          (v) => h("li", {}, mono(v.id), " ", status(v.status))),
        kindBox("تحسين الذاكرة", "تحسين ذاكرة", "إعدادات استرجاع الذاكرة والمعرفة. الأوزان لا تتغير.", k.memory_improvement || [],
          (e) => h("li", {}, `${e.note || e.id}: ${VERDICT[e.verdict] || e.verdict} (${pct(e.delta)})`)),
        kindBox("اكتساب المهارات", "اكتساب مهارة", "مهارات تُضاف من مصادر حقيقية وتُختبر. الأوزان لا تتغير. سجلها الكامل في قسم المهارات.", k.skill_acquisition || [],
          (e) => h("li", {}, e.name || e.id || "")),
        kindBox("تحسين التعليمات", "تحسين تعليمات", "تعليمات وأمثلة يجربها مختبر التطور على مجموعات ثابتة. الأوزان لا تتغير.", k.prompt_optimization || [],
          (e) => h("li", {}, `${e.note || e.id}: ${VERDICT[e.verdict] || e.verdict} (الفرق ${pct(e.delta)}، ${e.day || ""})`))),
      (k.model_routing || []).length ? h("p", { class: "note" }, "تجارب التبديل إلى نموذج موجود (ليست تدريباً): ",
        k.model_routing.map((e) => `${e.note || e.id}: ${VERDICT[e.verdict] || e.verdict}`).join("، ")) : null));

    body.append(card("الإصدارات المدرّبة والتقييم مقابل الأصل", "كل إصدار قيس هو والنموذج الأصلي على العناصر نفسها. يُرفض أي إصدار تراجع في قدرة مهمة أو لم يتحسن بفرق مؤكد.",
      versions.length ? h("div", { class: "kinds" }, versions.map((v) => versionCard(v, reg.bases || {})))
        : empty(d.registry_source && !d.registry_source.ok ? `سجل النماذج غير متاح: ${d.registry_source.error}.` : "لم يُسجَّل أي تدريب بعد.")));

    const ds = new Map();
    for (const v of versions) if (v.dataset && v.dataset.version && !ds.has(v.dataset.version)) ds.set(v.dataset.version, v.dataset);
    body.append(card("إصدارات البيانات", "مصادر مفتوحة برخص مقبولة، بعد إزالة التكرار والعناصر الموجودة في الاختبارات الثابتة والأسرار والبيانات الشخصية.",
      table(["الإصدار", "المصادر والرخص", "تدريب / تحقق / اختبار", "حُذف"], [...ds.values()].map((x) => {
        const c = x.counts || {}, s = x.splits || {};
        const sens = Object.values(c.sensitive_removed || {}).reduce((a, b) => a + b, 0);
        return [mono(x.version), (x.sources || []).filter((y) => y.id).map((y) => `${y.id}@${short(y.revision, 8)} (${y.license})`).join("، "),
          mono(`${(s.train || {}).rows ?? "—"} / ${(s.validation || {}).rows ?? "—"} / ${(s.test || {}).rows ?? "—"}`),
          `مكرر ${c.exact_duplicates ?? 0}، شبه مكرر ${c.near_duplicates ?? 0}، من الاختبارات ${c.contaminated ?? 0}، أسرار وبيانات شخصية ${sens}`];
      })) || empty("لا توجد إصدارات بيانات مسجّلة.")));

    const inv = d.inventory || [];
    body.append(card("النماذج القابلة للتدريب", "نماذج أوزانها مفتوحة برخصة تسمح وحجمها يناسب أجهزة التدريب المجانية.",
      table(["النموذج", "الرخصة", "السبب"], inv.filter((m) => m.trainable_here).map((m) => [mono(m.id), m.license, m.why])) || empty("لا يوجد نموذج قابل للتدريب في القائمة.")));
    body.append(card("جرد النماذج", "كل نموذج يستخدمه الخادم. ما لم يُتحقق منه مكتوب unknown.",
      table(["النموذج", "الدور", "المزوّد", "الأوزان", "الرخصة", "البنية", "السياق", "التدريب", "التشغيل"], inv.map((m) => [mono(m.id), m.role,
        m.provider, m.open_weight === true ? "مفتوحة" : m.open_weight === false ? "واجهة برمجية فقط" : "غير معروف", m.license, m.architecture, m.context,
        TRAIN[m.training] || m.training, m.where])) || empty("لا توجد نماذج.")));

    const inf = (d.inference && d.inference.today) || [];
    const week = (d.inference && d.inference.last_7_days) || [];
    const lastDay = (d.levels || []).slice(-1)[0];
    body.append(card("المراقبة", "توفر النماذج وأخطاء الاستدلال والتراجعات وسلامة نقاط الحفظ، والحوادث المسجلة.",
      h("h3", {}, "أخطاء الاستدلال حسب المستوى"),
      table(["المستوى", "اليوم: إجابات / أخطاء / مشغول", "7 أيام: إجابات / أخطاء / مشغول", "متوسط الزمن"], week.map((w) => {
        const t = inf.find((x) => x.tier === w.tier) || {};
        return [w.tier, mono(`${t.ok ?? 0} / ${t.failed ?? 0} / ${t.busy ?? 0}`), mono(`${w.ok ?? 0} / ${w.failed ?? 0} / ${w.busy ?? 0}`), mono(`${w.avg_ms ?? "—"} ms`)];
      })) || empty("لا توجد طلبات مسجّلة في آخر 7 أيام."),
      h("h3", { style: "margin-top:12px" }, "التوفر في آخر فحص يومي"),
      lastDay ? table(["المستوى", "يعمل", "صحيحة بالكامل"], Object.entries(lastDay.levels || {}).map(([t, x]) => [t, x.working ? "نعم" : "لا", mono(pct(x.fully_right))]))
        : empty("لا يوجد فحص يومي مسجّل."),
      lastDay ? h("p", { class: "note" }, `الفحص اليومي: ${lastDay.day}، ${lastDay.n} خطوة لكل مستوى.`) : null,
      h("h3", { style: "margin-top:12px" }, "الحوادث"),
      incidents.length ? h("ul", { class: "reasons" }, incidents.slice(-20).reverse().map((x) => h("li", {}, `${x.t || ""} · ${x.kind}: `, h("span", { class: "ltr" }, x.evidence || ""), x.action ? ` · ${x.action}` : "")))
        : empty("لا توجد حوادث مسجّلة."),
      d.monitor && d.monitor.checked_at ? h("p", { class: "note" }, `آخر مراقبة: ${d.monitor.checked_at}`) : empty("لم تعمل المراقبة اليومية بعد.")));

    const failed = versions.filter((v) => v.status === "failed");
    body.append(card("أخطاء التدريب", null, failed.length ? h("ul", { class: "reasons" }, failed.map((v) => h("li", {}, mono(v.id), " ", v.run ? h("a", { href: v.run.url, target: "_blank", rel: "noopener" }, "السجل") : "")))
      : empty("لا توجد تدريبات فاشلة مسجّلة.")));
    body.append(h("p", { class: "note" }, `آخر تحديث: ${d.generated_at || ""}`));
  }

  load();
})();
