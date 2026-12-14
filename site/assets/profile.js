/* WONBA working context: how the person works (software developer, frontend, backend, AI researcher, designer,
   entrepreneur, content creator, student, business operator), learned slowly from what they write. One message never
   sets it: a plain statement ("أنا مطوّر", "I'm a designer") needs one more message that supports it, and evidence from
   requests needs at least three messages. Every point of evidence is kept so the person can see it, remove it, choose
   the context themselves or turn the whole thing off. The rules are the same as the desktop engine's
   (wonba/memory/profile_rules.json; tests/test_profile.py checks that the two copies match).
   For the other parts of WONBA: window.WONBA.getProfile() and window.WONBA.trainingAllowed(). */
(() => {
  "use strict";
  /*RULES*/const RULES = {"version":1,"window":60,"explicit_weight":3,"implicit_needed":3,"roles":{"developer":{"ar":"مطوّر برمجيات","en":"Software developer","explicit":["(^|[\\s,.،])(انا|اني|كوني)\\s+(مطور|مبرمج|مهندس برمجيات|مهندس برمجه)","(اشتغل|اعمل|شغلي|وظيفتي)\\s+(كمطور|كمبرمج|مطور|مبرمج|في البرمجه|بالبرمجه|برمجه)","\\b(i am|i'm|im|i work as)\\s+(an?\\s+)?((senior|junior|lead|full[- ]?stack|web|software|mobile|android|ios|game)\\s+)*(developer|programmer|software engineer|coder|dev)\\b"],"words":["```","function","bug","debug","stack trace","traceback","exception","compile","git","github","python","javascript","typescript","java","c++","rust","golang","npm","pip install","variable","regex","algorithm","refactor","unit test","pytest","docker","typeerror","syntaxerror","null pointer","برمجه","كود","الكود","داله","دالة","خطا برمجي","متغير","خوارزميه","سكربت","بايثون","جافاسكربت","ترمينال","مكتبه برمجيه","اختبار وحده"],"instruction":"The user is a software developer: use precise technical terms, show working code in fenced blocks, explain architecture, debugging steps and trade-offs, and recommend sound engineering practice (tests, version control, clear interfaces)."},"frontend":{"ar":"مطوّر واجهات","en":"Frontend developer","explicit":["(مطور|مبرمج|مهندس)\\s+(واجهات|فرونت|فرونت اند|الواجهات|واجهه اماميه)","\\b(front[- ]?end|ui)\\s+(developer|engineer|dev)\\b"],"words":["react","vue","angular","svelte","css","tailwind","html","dom","jsx","component","responsive","frontend","front-end","next.js","nextjs","vite","webpack","flexbox","grid layout","واجهه المستخدم","صفحه ويب","متجاوب","فرونت"],"parent":"developer","instruction":"The user builds frontends: focus on UI components, state, CSS and layout, accessibility, browser behaviour and frontend frameworks; give component-level code."},"backend":{"ar":"مطوّر خوادم","en":"Backend developer","explicit":["(مطور|مبرمج|مهندس)\\s+(باك|باك اند|خوادم|الخوادم|الخلفيه|انظمه خلفيه)","\\b(back[- ]?end|server[- ]side|api)\\s+(developer|engineer|dev)\\b"],"words":["endpoint","rest api","graphql","database","sql","postgres","mysql","mongodb","redis","backend","back-end","jwt","oauth","migration","microservice","queue","orm","express","fastapi","django","flask","قاعده بيانات","قواعد البيانات","خادم","سيرفر","باك اند","استعلام"],"parent":"developer","instruction":"The user builds backends: focus on APIs, data models and databases, authentication, security, performance, reliability and deployment."},"ai_researcher":{"ar":"باحث في الذكاء الاصطناعي","en":"AI researcher","explicit":["(باحث|باحثه)\\s+(في|ب)\\s*(الذكاء الاصطناعي|ذكاء اصطناعي|تعلم الاله|معالجه اللغه|الرؤيه الحاسوبيه)","(انا|اعمل|اشتغل)\\s+.{0,12}(تدريب|بتدريب)\\s+(النماذج|نماذج)","\\b(ai|ml|machine learning|nlp|deep learning)\\s+(researcher|research engineer|scientist)\\b","\\b(i am|i'm)\\s+(an?\\s+)?(researcher|phd student)\\s+in\\s+(ai|machine learning|nlp|computer vision)\\b"],"words":["fine-tune","finetune","fine tune","dataset","transformer","llm","embedding","pytorch","tensorflow","loss curve","epoch","gradient","benchmark","lora","checkpoint","tokenizer","hugging face","huggingface","inference","تدريب النموذج","تدريب نموذج","نموذج لغوي","بيانات التدريب","شبكه عصبيه","تعلم الاله","تعلم عميق"],"instruction":"The user researches AI: discuss models, data, training and evaluation with exact terminology, state assumptions, and give numbers only when they were measured."},"designer":{"ar":"مصمّم","en":"Designer","explicit":["(^|[\\s,.،])(انا|اني|كوني)\\s+(مصمم|مصممه|ديزاينر|مصمم جرافيك|مصمم واجهات)","(اشتغل|اعمل|شغلي|وظيفتي)\\s+(كمصمم|مصمم|مصممه|بالتصميم|في التصميم|تصميم)","\\b(i am|i'm|im|i work as)\\s+(an?\\s+)?((ui|ux|ui/ux|graphic|product|web|visual|brand)\\s+)*designer\\b"],"words":["figma","sketch app","photoshop","illustrator","typography","font pairing","color palette","colour palette","design system","wireframe","mockup","ui/ux","brand identity","logo","kerning","هويه بصريه","شعار","لوحه الوان","الوان","خطوط","نموذج اولي","تصميم الواجهه","فيجما","تصميم"],"instruction":"The user is a designer: focus on visual design, layout, typography, colour, design systems, accessibility and creative workflow; describe what things look like and why."},"entrepreneur":{"ar":"رائد أعمال","en":"Entrepreneur","explicit":["(^|[\\s,.،])(انا|اني)\\s+(رائد|رائده)\\s+اعمال","(^|[\\s,.،])(انا|اني)\\s+(مؤسس|موسس|مؤسسه|موسسه|شريك مؤسس)","(عندي|املك|اسست|اسسنا|اطلقت)\\s+(شركه ناشئه|ستارت ?اب|مشروع ناشئ|شركتي)","\\b(i am|i'm)\\s+(an?\\s+)?(entrepreneur|founder|co-?founder|startup founder)\\b","\\bmy startup\\b"],"words":["startup","business plan","customers","go-to-market","pricing","revenue","investors","funding","mvp","competitors","market size","unit economics","pitch deck","شركه ناشئه","خطه عمل","العملاء","تسعير","ايرادات","مستثمرين","تمويل","منافسين","دراسه جدوي","نموذج عمل","السوق المستهدف"],"instruction":"The user is an entrepreneur: connect answers to business objectives (product, customers, pricing, operations, strategy), be concise and decision-oriented, and name risks and next steps."},"content_creator":{"ar":"صانع محتوى","en":"Content creator","explicit":["(^|[\\s,.،])(انا|اني)\\s+(صانع|صانعه)\\s+محتوي","(^|[\\s,.،])(انا|اني)\\s+(يوتيوبر|بلوقر|بلوجر|مدون|مدونه|مؤثر|موثر|ستريمر)","\\b(i am|i'm)\\s+(an?\\s+)?(content creator|youtuber|blogger|influencer|streamer|podcaster)\\b"],"words":["youtube","tiktok","instagram","reels","video script","thumbnail","followers","podcast","newsletter","caption","محتوي","يوتيوب","تيك توك","انستقرام","سكريبت فيديو","متابعين","منشور","بودكاست","قناتي","مقطع"],"instruction":"The user creates content: focus on the audience, formats, hooks, scripts, posting rhythm and platform specifics; give ready-to-use drafts."},"student":{"ar":"طالب","en":"Student","explicit":["(^|[\\s,.،])(انا|اني)\\s+(طالب|طالبه)","(^|[\\s,.،])(انا|اني)\\s+ادرس\\s","\\b(i am|i'm)\\s+(an?\\s+)?((high school|university|college|graduate|undergrad|phd|master'?s)\\s+)?student\\b","\\bi study\\b"],"words":["homework","assignment","exam","quiz","lecture","university","college","semester","thesis","study for","واجب","اختبار","امتحان","محاضره","الماده","جامعه","الجامعه","كليه","مذاكره","بحث تخرج","الترم","الدكتور طلب"],"instruction":"The user is a student: explain step by step, check understanding with short questions, give examples and practice, and help them learn rather than only handing over answers to graded work."},"business_operator":{"ar":"مدير أعمال وتشغيل","en":"Business operator","explicit":["(^|[\\s,.،])(انا|اني)\\s+(صاحب|صاحبه|مدير|مديره)\\s+(محل|متجر|مطعم|شركه|مكتب|مؤسسه|موسسه|مستودع|عياده)","(ادير|اشغل)\\s+(محل|متجر|مطعم|شركه|مكتب|مؤسسه|موسسه|مستودع|عياده)","\\bi (own|run|manage) (a|an|my) (shop|store|restaurant|business|company|office|clinic|warehouse)\\b","\\b(i am|i'm)\\s+(an?\\s+)?(business owner|shop owner|store manager|operations manager|office manager)\\b"],"words":["invoice","inventory","employees","payroll","suppliers","purchase order","accounting","shift schedule","quotation","فاتوره","فواتير","مخزون","المخزون","موظفين","رواتب","موردين","محاسبه","عرض سعر","جدول الدوام","المبيعات"],"instruction":"The user runs business operations: focus on practical, ready-to-use outputs (documents, invoices, inventory, staff, processes, tools) and plain language."}}}/*END RULES*/;
  const KEY0 = "wonba-profile-v1", MAX_EVIDENCE = 200;
  /* the same folding for messages, words and patterns: no diacritics, one form of alef, ya, ta marbuta and hamza */
  const fold = (s) => String(s || "").normalize("NFKC")
    .replace(/[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]/g, "")
    .replace(/[أإآٱ]/g, "ا").replace(/ى/g, "ي").replace(/ة/g, "ه").replace(/ؤ/g, "و").replace(/ئ/g, "ي").replace(/[’‘]/g, "'");
  const norm = (s) => fold(s).toLowerCase();
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const ascii = (w) => /^[\x00-\x7f]+$/.test(w);
  const ROLES = Object.entries(RULES.roles || {}).map(([id, r]) => ({
    id, ar: r.ar, en: r.en, parent: r.parent || "", instruction: r.instruction,
    explicit: r.explicit.map((p) => new RegExp(fold(p), "i")),
    words: r.words.map((w0) => { const w = norm(w0); return ascii(w) ? { w, rx: new RegExp("(^|[^a-z0-9])" + esc(w) + "([^a-z0-9]|$)") } : { w, rx: null }; }),
  }));
  const byId = new Map(ROLES.map((r) => [r.id, r]));
  const blank = () => ({ v: 1, enabled: true, manual: "", training_opt_in: false, evidence: [], updated: 0 });
  let key = KEY0, st = load(KEY0);
  const subs = new Set();

  function load(k) {
    try { const j = JSON.parse(localStorage.getItem(k) || "null"); if (j && j.v === 1 && Array.isArray(j.evidence)) return { ...blank(), ...j }; } catch { /* storage off */ }
    return blank();
  }
  function save(touch = true) {
    if (touch) st.updated = Date.now();
    try { localStorage.setItem(key, JSON.stringify(st)); } catch { /* storage full: kept for this visit */ }
    for (const f of subs) { try { f(get()); } catch { /* a listener's own error */ } }
  }
  const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36); };

  /* what one message says about the person: explicit statements and words of a field */
  function match(text) {
    const t = norm(text), out = [];
    if (t.trim().length < 2) return out;
    for (const r of ROLES) {
      const ex = r.explicit.findIndex((rx) => rx.test(t));
      if (ex >= 0) { out.push({ role: r.id, kind: "explicit", rule: "statement " + (ex + 1) }); continue; }
      const w = r.words.find((x) => (x.rx ? x.rx.test(t) : t.includes(x.w)));
      if (w) out.push({ role: r.id, kind: "implicit", rule: w.w.trim() });
    }
    return out;
  }
  function observe(text, conversation = "") {
    const found = match(text);
    if (!found.length) return [];
    const at = Date.now(), msg = hash(norm(text)) + ":" + conversation;
    const excerpt = String(text).replace(/\s+/g, " ").trim().slice(0, 140);
    const added = found.map((f, i) => ({ id: at.toString(36) + i + Math.random().toString(36).slice(2, 5), ...f, excerpt, conversation, msg, at }));
    st.evidence = [...st.evidence, ...added].slice(-MAX_EVIDENCE);
    save();
    return added;
  }

  /* scores from the latest evidence: a statement counts 3 (the latest statement 3 more), a message with words of a
     field 1; a field counts only once it qualifies */
  function scores() {
    const ev = st.evidence.slice(-(RULES.window || 60));
    const lastExplicit = [...ev].reverse().find((e) => e.kind === "explicit");
    const W = RULES.explicit_weight || 3, NEED = RULES.implicit_needed || 3;
    const rows = ROLES.map((r) => {
      const mine = ev.filter((e) => e.role === r.id || (byId.get(e.role)?.parent === r.id));
      const explicit = mine.filter((e) => e.kind === "explicit" && e.role === r.id).length;
      const msgs = new Set(mine.map((e) => e.msg)).size;
      const implicitMsgs = new Set(mine.filter((e) => e.kind === "implicit").map((e) => e.msg)).size;
      const latest = lastExplicit && lastExplicit.role === r.id ? W : 0;
      const qualifies = (explicit >= 1 && msgs >= 2) || implicitMsgs >= NEED;
      return { id: r.id, label: r.ar, label_en: r.en, parent: r.parent || null, score: W * Math.min(explicit, 2) + Math.min(implicitMsgs, 10) + latest,
        explicit, messages: msgs, qualifies, needed: qualifies ? 0 : explicit >= 1 ? 2 - msgs : Math.max(0, NEED - implicitMsgs) };
    }).sort((a, b) => b.score - a.score);
    return rows;
  }
  function primary(rows) {
    if (!st.enabled) return null;
    if (st.manual && byId.has(st.manual)) return { id: st.manual, source: "user" };
    let top = rows.find((r) => r.qualifies);
    if (!top) return null;
    const child = rows.find((r) => r.qualifies && r.parent === top.id);
    if (child) top = child;
    return { id: top.id, source: top.explicit > 0 ? "explicit" : "evidence" };
  }
  function instructionFor(id) {
    const r = byId.get(id);
    if (!r) return "";
    const p = r.parent ? byId.get(r.parent) : null;
    return "Working context of this user (learned from their messages; they can change it in Settings): "
      + (p ? p.instruction + " " : "") + r.instruction
      + " Adapt to the actual request: when it is outside this context, answer it on its own terms.";
  }
  function get() {
    const rows = scores(), p = primary(rows);
    return {
      enabled: !!st.enabled,
      role: p ? p.id : null,
      label: p ? byId.get(p.id).ar : "",
      label_en: p ? byId.get(p.id).en : "",
      source: p ? p.source : null,
      manual: st.manual || null,
      roles: rows,
      evidence: st.evidence.slice().reverse().map((e) => ({ id: e.id, role: e.role, label: byId.get(e.role)?.ar || e.role, kind: e.kind, rule: e.rule,
        excerpt: e.excerpt, conversation: e.conversation, at: e.at })),
      instruction: p ? instructionFor(p.id) : "",
      training_opt_in: !!st.training_opt_in,
      updated: st.updated,
    };
  }
  const P = {
    rules: RULES, roles: () => ROLES.map((r) => ({ id: r.id, label: r.ar, label_en: r.en, parent: r.parent || null })),
    match, observe, get,
    instruction: () => get().instruction,
    setEnabled(on) { st.enabled = !!on; save(); },
    setRole(id) { st.manual = id && byId.has(id) ? id : ""; save(); },
    forget(id) { st.evidence = st.evidence.filter((e) => e.id !== id); save(); },
    clear() { st.evidence = []; st.manual = ""; save(); },
    setTrainingOptIn(on) { st.training_opt_in = !!on; save(); },
    trainingAllowed: () => !!st.training_opt_in,
    /* the store follows the account: one per person on a shared browser */
    useStore(k) { key = k || KEY0; st = load(key); save(false); },
    state: () => JSON.parse(JSON.stringify(st)),
    replace(s) { if (s && s.v === 1 && Array.isArray(s.evidence)) { st = { ...blank(), ...s }; save(false); } },
    onChange(f) { subs.add(f); return () => subs.delete(f); },
  };
  window.WonbaProfile = P;
  window.WONBA = window.WONBA || {};
  window.WONBA.getProfile = () => P.get();
  window.WONBA.trainingAllowed = () => P.trainingAllowed();
})();
