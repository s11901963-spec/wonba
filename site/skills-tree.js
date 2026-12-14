/* WONBA skill tree: categories -> skills -> subskills, drawn only from real data.
   Data comes from the engine on this computer (GET /api/skill-engine/tree: installed skills, registry, stored checks)
   or, in the browser without the engine, from the browser's own skills (marked untested).
   Nothing is invented: no placeholder skills, no percentages; counts are counts of real skills by status.
   The same file runs in the web app (site/) and in the desktop UI (wonba/ui/static/skilltree.js is an identical copy). */
(function () {
  "use strict";
  const STATUS = { active: "مفعّلة ومختبرة", installed: "مثبتة ولم تُختبر بعد", failed: "فشل اختبارها", update_available: "يتوفر تحديث",
    disabled: "متوقفة", local: "في المتصفح ولم تُختبر" };
  const TESTS = { format: "الصيغة", context: "تصل إلى الوكيل", functional: "مهمة تجريبية", selftest: "الفحص الذاتي", command: "أمر الاختبار" };
  const PERMS = { instructions: "تعليمات فقط", run_commands: "أوامر بموافقتك", python_tools: "أدوات Python داخل WONBA", network: "الشبكة",
    files: "الملفات", browser: "المتصفح", desktop: "سطح المكتب" };
  const ICON = (n) => (typeof window.WI === "function" ? window.WI(n, "s16") : "");
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const date = (t) => { if (!t) return ""; try { return new Date(t * 1000).toLocaleDateString("ar", { year: "numeric", month: "short", day: "numeric" }); } catch { return ""; } };
  const short = (s) => String(s || "").slice(0, 7);

  function css() {
    if (document.getElementById("wst-css")) return;
    const st = h("style"); st.id = "wst-css";
    st.textContent = `.wst{display:grid;gap:12px;margin:12px 0;max-width:980px}
.wst-sum{font-size:14px;color:var(--mute,var(--muted,#8b949e))}.wst-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.wst input[type=text]{flex:1;min-width:200px;min-height:42px;padding:6px 12px;border-radius:var(--r-ctl,10px);border:1px solid var(--line2,var(--line,#30363d));background:var(--bg,#0d1117);color:inherit;font:inherit}
.wst button{min-height:40px}.wst details{border:1px solid var(--line,#30363d);border-radius:var(--r-card,12px);background:var(--card,var(--panel,#161b22))}
.wst details details{border-radius:var(--r-ctl,10px);margin:6px 10px;background:var(--raised,rgba(255,255,255,.02))}
.wst summary{cursor:pointer;padding:10px 14px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;list-style:none}
.wst summary::-webkit-details-marker{display:none}.wst summary::before{content:"";width:7px;height:7px;border-inline-end:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:rotate(-45deg);transition:transform .15s;opacity:.7;flex:none}
html[dir=rtl] .wst summary::before,[dir=rtl] .wst summary::before{transform:rotate(135deg)}.wst details[open]>summary::before{transform:rotate(45deg)}
.wst-t{font-weight:600}.wst-n{font-size:13px;color:var(--mute,var(--muted,#8b949e))}
.wst-chip{font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid var(--line2,var(--line,#30363d));color:var(--ink2,var(--muted,#8b949e))}
.wst-chip.active{color:var(--ok,#3fb950);border-color:currentColor}.wst-chip.failed{color:var(--bad,#f85149);border-color:currentColor}
.wst-chip.update_available{color:var(--warn,#d29922);border-color:currentColor}
.wst-body{padding:0 14px 12px;display:grid;gap:6px;font-size:14px}.wst-body dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 12px;margin:0}
.wst-body dt{color:var(--mute,var(--muted,#8b949e))}.wst-body dd{margin:0;overflow-wrap:anywhere}
.wst-mono{font-family:var(--mono,ui-monospace,monospace);font-size:12.5px;direction:ltr;unicode-bidi:isolate}
.wst-ok{color:var(--ok,#3fb950)}.wst-bad{color:var(--bad,#f85149)}.wst-sub{margin:0;padding-inline-start:18px}
.wst-gaps{border:1px dashed var(--line2,var(--line,#30363d));border-radius:var(--r-card,12px);padding:10px 14px;display:grid;gap:8px}
.wst-cand{border:1px solid var(--line,#30363d);border-radius:var(--r-ctl,10px);padding:10px 12px;display:grid;gap:4px}
.wst-msg{font-size:14px;min-height:20px}.wst a{color:var(--accent-text,var(--acc,#58a6ff))}
@media (max-width:560px){.wst-body dl{grid-template-columns:1fr}.wst-body dt{margin-top:6px}}`;
    document.head.append(st);
  }

  function sourceText(s) {
    const src = s.source || {};
    if (src.kind === "github" && src.repo && !s.builtin) return { text: `GitHub: ${src.repo}${src.path ? "/" + src.path : ""} @ ${short(src.commit)}`, url: src.url };
    if (s.builtin) return { text: "مدمجة في WONBA" + (src.repo ? ` (أصلها ${src.repo}${src.commit ? " @ " + short(src.commit) : ""})` : ""), url: src.url };
    if (src.kind === "package") return { text: "مستوردة من ملف" };
    if (src.kind === "browser") return { text: src.by || "في هذا المتصفح" };
    return { text: "أنشأتها أنت أو أنشأها WONBA على جهازك" };
  }

  function testLine(kind, t) {
    const li = h("li");
    const mark = h("span", t.ok ? "wst-ok" : "wst-bad", t.ok ? "نجح" : "فشل");
    li.append(document.createTextNode((TESTS[kind] || kind) + ": "), mark);
    const extra = [date(t.at)];
    if (t.model) extra.push(t.model === "real" ? "بنموذج حقيقي" : "بنموذج اختبار بديل، لا يحكم على جودة الإجابة");
    if (t.problems && t.problems.length) extra.push(t.problems.slice(0, 3).join("، "));
    li.append(document.createTextNode(" (" + extra.filter(Boolean).join("، ") + ")"));
    return li;
  }

  function skillNode(s, ctx) {
    const d = h("details"); d.dataset.skill = s.name;
    const sum = h("summary");
    sum.append(h("span", "wst-t", s.title || s.name), h("span", "wst-chip " + s.status, STATUS[s.status] || s.status));
    if (s.version) sum.append(h("span", "wst-n wst-mono", "v" + String(s.version).slice(0, 12)));
    d.append(sum);
    const body = h("div", "wst-body"); d.append(body);
    if (s.description) body.append(h("div", "", s.description));
    const dl = h("dl");
    const row = (k, v) => { if (v == null || v === "" || (Array.isArray(v) && !v.length)) return; const dd = h("dd"); if (v instanceof Node) dd.append(v); else dd.textContent = v; dl.append(h("dt", "", k), dd); };
    const src = sourceText(s);
    if (src.url) { const a = h("a", "wst-mono", src.text); a.href = src.url; a.target = "_blank"; a.rel = "noopener"; row("المصدر", a); } else row("المصدر", src.text);
    row("الترخيص", (s.source || {}).license || "");
    row("الحالة", (STATUS[s.status] || s.status) + (s.status_reason ? " (" + s.status_reason + ")" : ""));
    row("آخر تحديث", date(s.last_update));
    if (s.last_check) row("آخر فحص للمصدر", date(s.last_check) + (s.upstream_commit && s.upstream_commit !== (s.source || {}).commit ? " (يتوفر " + short(s.upstream_commit) + ")" : ""));
    row("الصلاحيات", (s.permissions || []).map((p) => PERMS[p] || p).join("، "));
    const dep = s.dependencies || {};
    row("تعتمد على", [...(dep.skills || []), ...(dep.python || []).map((x) => "Python: " + x), ...(dep.tools || []).map((x) => "برنامج: " + x)].join("، "));
    const comp = s.compatibility || {};
    const miss = [...(comp.missing_skills || []), ...(comp.missing_python || []), ...(comp.missing_tools || [])];
    if (miss.length) row("ينقصها", miss.join("، "));
    if (s.adapted) row("تعديل النص", "استُبدل اسم مساعد آخر بعبارة محايدة، والترخيص وإشعار المصدر محفوظان");
    if (s.versions_kept > 1) row("نسخ محفوظة", String(s.versions_kept));
    body.append(dl);
    const tests = Object.entries(s.tests || {});
    if (tests.length) { const ul = h("ul", "wst-sub"); for (const [k, t] of tests) ul.append(testLine(k, t)); body.append(h("div", "wst-n", "نتائج الاختبارات المسجلة"), ul); }
    else body.append(h("div", "wst-n", ctx.browserOnly ? "لا توجد نتائج اختبار: الاختبار يعمل في تطبيق WONBA على جهازك" : "لا توجد نتائج اختبار مسجلة بعد"));
    if ((s.subskills || []).length) {
      const ul = h("ul", "wst-sub");
      for (const sub of s.subskills) ul.append(h("li", "", (sub.title || sub.name) + (sub.kind === "skill" ? " (مهارة، " + (STATUS[sub.status] || sub.status) + ")" : sub.kind === "examples" ? " (مثال)" : " (مرجع)")));
      body.append(h("div", "wst-n", "مهارات فرعية وأجزاء"), ul);
    }
    const acts = h("div", "wst-row");
    const btn = (label, fn, icon) => { const b = h("button", ""); b.type = "button"; b.innerHTML = ICON(icon); b.append(document.createTextNode(label)); b.onclick = async () => { b.disabled = true; try { await fn(); } catch (e) { ctx.say(e.message || String(e), true); } b.disabled = false; }; acts.append(b); };
    if (ctx.actions.verify) btn("اختبرها الآن", () => ctx.actions.verify(s.name), "check");
    if (ctx.actions.evidence) btn("سجل الأدلة", () => ctx.actions.evidence(s.name, body), "book");
    if (ctx.actions.update && s.status === "update_available") btn("حدّثها بعد موافقتك", () => ctx.actions.update(s.name), "download");
    if (ctx.actions.rollback && s.versions_kept > 1) btn("استرجع النسخة السابقة", () => ctx.actions.rollback(s.name), "undo");
    if (acts.childNodes.length) body.append(acts);
    return d;
  }

  function render(root, tree, ctx) {
    css();
    root.replaceChildren();
    root.classList.add("wst");
    const c = tree.counts || {};
    const parts = [`${c.skills || 0} مهارة`];
    for (const k of ["active", "installed", "update_available", "failed", "disabled", "local"]) if (c[k]) parts.push(`${STATUS[k]}: ${c[k]}`);
    if (c.from_github) parts.push(`من GitHub: ${c.from_github}`);
    const head = h("div", "wst-row");
    head.append(h("strong", "", "شجرة المهارات"), h("span", "wst-sum", parts.join(" · ")));
    root.append(head);
    if (tree.goals && tree.goals.items && tree.goals.items.length)
      root.append(h("div", "wst-sum", (tree.goals.source === "profile" ? "مرتبة حسب ملفك: " : "مرتبة حسب مهمتك: ") + tree.goals.items.slice(0, 4).join("، ")));
    if (tree.incidents_open) root.append(h("div", "wst-sum wst-bad", `مشكلات مفتوحة رصدتها المراقبة: ${tree.incidents_open}`));
    if (ctx.browserOnly) root.append(h("div", "wst-sum", "هذه مهارات المتصفح. البحث في GitHub والتثبيت مع الاختبار يعملان عند ربط تطبيق WONBA على جهازك."));
    const msg = h("div", "wst-msg"); msg.setAttribute("role", "status"); msg.setAttribute("aria-live", "polite");
    ctx.say = (t, bad) => { msg.textContent = t || ""; msg.className = "wst-msg" + (bad ? " wst-bad" : ""); };
    if (ctx.actions.search) {
      const bar = h("div", "wst-row"), inp = h("input"); inp.type = "text"; inp.placeholder = "اكتب ما تحتاجه، مثل: تقرير حالة أسبوعي للإدارة"; inp.setAttribute("aria-label", "قدرة تحتاجها");
      const go = h("button", ""); go.type = "button"; go.innerHTML = ICON("globe"); go.append(document.createTextNode("ابحث عن مهارة في GitHub"));
      const box = h("div", "wst");
      go.onclick = async () => { if (!inp.value.trim()) return; go.disabled = true; try { await ctx.actions.search(inp.value.trim(), box); } catch (e) { ctx.say(e.message, true); } go.disabled = false; };
      bar.append(inp, go);
      if (ctx.actions.monitor) { const m = h("button", ""); m.type = "button"; m.innerHTML = ICON("reload"); m.append(document.createTextNode("افحص المصادر الآن")); m.onclick = async () => { m.disabled = true; try { await ctx.actions.monitor(); } catch (e) { ctx.say(e.message, true); } m.disabled = false; }; bar.append(m); }
      root.append(bar, box);
    }
    root.append(msg);
    if ((tree.gaps || []).length) {
      const g = h("div", "wst-gaps");
      g.append(h("div", "wst-t", "قدرات تحتاجها أهدافك ولا تغطيها مهارة مفعّلة"));
      const ul = h("ul", "wst-sub");
      for (const x of tree.gaps) {
        const li = h("li", "", x.title + " (" + (x.category_title || "") + ")");
        if (ctx.actions.search) { const b = h("button", "", "ابحث عنها"); b.type = "button"; b.style.marginInlineStart = "8px"; b.onclick = () => ctx.actions.search(x.title, root.querySelector(".wst .wst") || root); li.append(b); }
        ul.append(li);
      }
      g.append(ul); root.append(g);
    }
    for (const cat of tree.categories || []) {
      const d = h("details"); d.dataset.category = cat.id; if (cat.relevant) d.open = true;
      const sm = h("summary"); sm.append(h("span", "wst-t", cat.title), h("span", "wst-n", `${cat.skills.length} مهارة`));
      if (cat.relevant) sm.append(h("span", "wst-chip", "تخص أهدافك"));
      d.append(sm);
      for (const s of cat.skills) d.append(skillNode(s, ctx));
      root.append(d);
    }
    if (!(tree.categories || []).length) root.append(h("div", "wst-sum", "لا توجد مهارات مثبتة بعد"));
  }

  function candidates(box, plan, ctx) {
    box.replaceChildren();
    if (plan.covered && Object.keys(plan.covered).length) box.append(h("div", "wst-sum", "مغطاة بمهارات مفعّلة: " + Object.values(plan.covered).flat().join("، ")));
    if (!(plan.proposals || []).length) { box.append(h("div", "wst-sum", plan.missing && plan.missing.length ? "لم أجد مرشحين مناسبين" : "لا تحتاج هذه المهمة مهارة جديدة")); return; }
    for (const p of plan.proposals) {
      box.append(h("div", "wst-t", "مرشحون لقدرة: " + p.capability.title));
      const insp = new Map((p.inspected || []).map((i) => [i.repo + "/" + i.path, i]));
      for (const c of p.candidates || []) {
        const card = h("div", "wst-cand"), i = insp.get(c.repo + "/" + c.path);
        card.append(h("div", "wst-t", c.name), h("div", "", c.description || ""));
        card.append(h("div", "wst-n wst-mono", `${c.repo}/${c.path} · ★ ${c.stars} · ${c.license || "ترخيص غير محدد"} · ${String(c.updated_at || "").slice(0, 10)}`));
        if (i && i.ok) card.append(h("div", "wst-n", `فُحصت ملفاتها: ${i.file_list.length} ملف، الخطورة ${({ low: "منخفضة", medium: "متوسطة", high: "عالية" })[i.vetting.risk] || i.vetting.risk}، الترخيص ${i.vetting.license || "غير محدد"}`));
        if (ctx.actions.acquire && (!i || i.installable)) {
          const b = h("button", ""); b.type = "button"; b.innerHTML = ICON("download"); b.append(document.createTextNode("ثبّتها بعد موافقتك ثم اختبرها"));
          b.onclick = async () => { b.disabled = true; try { await ctx.actions.acquire(c, p.capability, plan.goal); } catch (e) { ctx.say(e.message, true); } b.disabled = false; };
          card.append(b);
        }
        box.append(card);
      }
    }
  }

  /* ---------- browser-only tree from the web app's own skills (localStorage) ---------- */
  const RULES = [["testing", /\b(test|testing|e2e|playwright|debug)\b|اختبار/i], ["frontend", /\b(frontend|ui|css|react|website|web app|html)\b|واجه|موقع/i],
    ["backend", /\b(api|backend|server|auth|stripe)\b|خادم/i], ["data", /\b(database|sql|data|csv|chart)\b|بيانات/i],
    ["documents", /\b(docx|pdf|pptx|xlsx|excel|word|powerpoint)\b|مستند|اكسل|وورد|عرض تقديمي/i], ["writing", /\b(report|writing|docs)\b|كتاب|تقرير/i],
    ["design", /\b(design|logo|brand)\b|تصميم|شعار/i], ["automation", /\b(automation|browser|desktop|windows)\b|متصفح|سطح المكتب/i]];
  const CATS = { frontend: "تطوير الواجهات", backend: "تطوير الخوادم وواجهات API", data: "قواعد البيانات والبيانات", testing: "الاختبار والجودة",
    documents: "المستندات والملفات", writing: "الكتابة والتواصل", design: "التصميم", automation: "الأتمتة والأدوات", other: "مهارات أخرى" };
  function browserTree(skills, goals) {
    const cats = {}, by = { auto: "أضافها WONBA تلقائياً", model: "أنشأها النموذج", user: "أنشأتها أنت" };
    for (const [name, k] of Object.entries(skills || {})) {
      const text = [name, k.title, k.description, ...(k.triggers || [])].join(" ");
      const cat = (RULES.find(([, rx]) => rx.test(text)) || ["other"])[0];
      (cats[cat] ||= []).push({ name, title: k.title || name, description: k.description || "", status: k.enabled ? "local" : "disabled",
        source: { kind: "browser", by: by[k.by] || by.user }, permissions: ["instructions"], tests: {}, subskills: [], last_update: null, version: "" });
    }
    const goalText = (goals || []).join(" "), want = RULES.filter(([, rx]) => rx.test(goalText)).map(([c]) => c);
    const order = [...new Set([...want, ...Object.keys(CATS)])];
    const all = Object.values(cats).flat();
    return { ok: true, categories: order.filter((c) => cats[c]).map((c) => ({ id: c, title: CATS[c], relevant: want.includes(c), skills: cats[c] })),
      gaps: [], counts: { skills: all.length, local: all.filter((s) => s.status === "local").length, disabled: all.filter((s) => s.status === "disabled").length },
      goals: { source: goals && goals.length ? "profile" : "", items: goals || [] } };
  }

  /* ---------- hosts ---------- */
  const desktop = typeof window.TOKEN !== "undefined" || (typeof TOKEN !== "undefined" && typeof api === "function" && !document.getElementById("skList"));
  function profileGoals() {
    try { const p = window.WONBA && typeof window.WONBA.getProfile === "function" ? window.WONBA.getProfile() : null; if (!p) return [];
      return [p.role, p.context, p.active_context].filter((x) => typeof x === "string" && x).concat(Array.isArray(p.goals) ? p.goals.map(String) : []); } catch { return []; }
  }
  async function call(method, path, body) {
    if (desktop) { const r = await api(method, path, body); if (r.ok === false) throw new Error(r.error || "تعذّر الطلب"); return r; }
    if (typeof S !== "undefined" && S.eng && typeof eng === "function") return method === "GET" ? eng(path) : eng(path, body || {});
    throw new Error("يحتاج تطبيق WONBA على جهازك");
  }
  const engineOn = () => desktop || (typeof S !== "undefined" && !!S.eng);

  async function waitJob(id, ctx) {
    for (let i = 0; i < 400; i++) {
      const j = await call("GET", "/api/skill-engine/jobs/" + id);
      if (j.status && j.status !== "running") return j;
      ctx.say(desktop ? "بانتظار موافقتك في تبويب المحادثة، ثم الاختبار" : "بانتظار موافقتك في المحادثة، ثم الاختبار");
      await new Promise((r) => setTimeout(r, 1500));
    }
    throw new Error("انتهت المهلة");
  }

  let root = null;
  const ctx = { actions: {}, say: () => {} };
  async function data() {
    if (engineOn()) { const g = profileGoals(); return call("GET", "/api/skill-engine/tree" + (g.length ? "?goal=" + encodeURIComponent(g.join(" ")) : "")); }
    return browserTree(typeof S !== "undefined" ? S.skills : {}, profileGoals());
  }
  async function reload() {
    if (!root) return;
    try { const t = await data(); ctx.browserOnly = !engineOn(); ctx.actions = engineOn() ? actions : {}; render(root, t, ctx); }
    catch (e) { root.replaceChildren(h("div", "wst-sum wst-bad", "تعذّر تحميل شجرة المهارات: " + (e.message || e))); }
  }
  const actions = {
    verify: async (name) => { ctx.say("أختبر " + name + " الآن"); const r = await call("POST", "/api/skill-engine/verify/" + encodeURIComponent(name), {}); await reload(); ctx.say(r.ok ? "نجحت كل الاختبارات" : "لم تنجح: " + (r.reason || ""), !r.ok); },
    evidence: async (name, body) => {
      const r = await call("GET", "/api/skill-engine/evidence/" + encodeURIComponent(name)); const pre = h("pre", "wst-mono");
      pre.style.cssText = "white-space:pre-wrap;max-height:320px;overflow:auto;margin:0";
      const runs = (r.runs || []).slice(0, 8).map((x) => `${date(x.at)}  ${TESTS[x.kind] || x.kind}: ${x.ok ? "نجح" : "فشل"}${x.model ? " (" + (x.model === "real" ? "نموذج حقيقي" : "نموذج اختبار بديل") + ")" : ""}${x.task_id ? "  " + x.task_id : ""}`);
      pre.textContent = [r.notice || "", runs.join("\n"), (r.incidents || []).map((i) => `${date(i.at)} ${i.kind}: ${i.cause} -> ${i.action}`).join("\n")].filter(Boolean).join("\n\n");
      body.append(pre);
    },
    update: async (name) => { const j = await call("POST", "/api/skill-engine/update/" + encodeURIComponent(name), {}); const r = await waitJob(j.job, ctx); await reload(); ctx.say(r.result && r.result.ok ? "حُدّثت واختُبرت" : (r.result && r.result.error) || "لم تُحدّث", !(r.result && r.result.ok)); },
    rollback: async (name) => { const r = await call("POST", "/api/skill-engine/rollback/" + encodeURIComponent(name), {}); await reload(); ctx.say(r.ok ? "استُرجعت النسخة السابقة واختُبرت" : r.error, !r.ok); },
    monitor: async () => { ctx.say("أفحص المصادر والتحديثات والأمان"); const r = await call("POST", "/api/skill-engine/monitor", {}); await reload(); ctx.say(`فُحصت ${r.checked} مهارة · تحديثات: ${(r.updates || []).length} · مشكلات جديدة: ${(r.incidents_opened || []).length}`); },
    search: async (goal, box) => { ctx.say("أبحث في GitHub عن ملفات SKILL.md وأفحص أفضلها"); const p = await call("POST", "/api/skill-engine/plan", { goal }); candidates(box, p, ctx);
      ctx.say(p.missing && p.missing.length ? "" : "هذه المهمة مغطاة بمهارات مفعّلة أو لا تطابق قدرة معروفة"); },
    acquire: async (c, cap, goal) => { const j = await call("POST", "/api/skill-engine/acquire", { repo: c.repo, path: c.path, goal, capability: cap && cap.id }); const r = await waitJob(j.job, ctx);
      await reload(); const res = r.result || {}; ctx.say(res.ok ? `أصبحت ${res.name} مفعّلة بعد نجاح اختباراتها` : "لم تُفعّل: " + (res.error || res.status || ""), !res.ok); },
  };

  function mount() {
    if (root) return;
    const host = desktop ? document.querySelector("#tab-skills .toolbar") : document.querySelector("#skills .hint");
    if (!host) return;
    root = h("section"); root.id = "skill-tree"; root.setAttribute("aria-label", "شجرة المهارات"); host.after(root);
    const tab = document.querySelector(desktop ? '[data-tab="skills"]' : '[data-t="skills"]');
    if (tab) tab.addEventListener("click", () => setTimeout(reload, 50));
    if (!desktop && typeof window.renderSkills === "function") {          // browser skills changed: redraw
      const orig = window.renderSkills; window.renderSkills = function () { const r = orig.apply(this, arguments); if (!engineOn()) reload(); return r; };
    }
    reload();
  }
  window.WONBA_SKILLS = { tree: data, reload, render: (el, t) => render(el, t, { actions: {}, say: () => {} }) };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
