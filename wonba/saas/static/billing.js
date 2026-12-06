/* Billing page: every number and button comes from /api/billing/* (no sample data). */
(() => {
  const LANG = (localStorage.getItem("wonba-lang") || "ar") === "en" ? "en" : "ar";
  const T = {
    ar: { title: "الاشتراك والفوترة", home: "الرئيسية", current: "باقتك الحالية", pending: "دفعة بانتظار التأكيد", plans: "الباقات",
      payments: "سجل المدفوعات", date: "التاريخ", plan: "الباقة", amount: "المبلغ", status: "الحالة", invoice: "الفاتورة",
      month: "شهرياً", free: "مجاناً", sar: "ر.س", perDay: "مهمة يومياً", perMonth: "مهمة شهرياً", devices: "أجهزة مرتبطة",
      cloud: "نماذج سحابية", local: "نماذج محلية", prio: "أولوية التنفيذ", yes: "نعم", no: "لا", unlimited: "بلا حد",
      yourPlan: "باقتك الحالية", subscribe: "اشترك", upgrade: "ترقية", downgrade: "تخفيض", backFree: "العودة للمجانية",
      cancel: "إلغاء التجديد", resume: "استئناف الاشتراك", renews: "يتجدد/ينتهي في", endsAt: "ينتهي في", canceling: "أُلغي التجديد؛ تبقى المزايا حتى",
      expired: "انتهى اشتراكك السابق وعدت للباقة المجانية.", scheduled: "تبدأ باقة", on: "في", today: "اليوم", thisMonth: "هذا الشهر",
      login: "سجّل الدخول لرؤية اشتراكك.", loginLink: "تسجيل الدخول", pay: "متابعة الدفع", bank: "تحويل بنكي",
      ref: "رقم المرجع (اكتبه في وصف التحويل)", iban: "الآيبان", bankName: "البنك", accName: "اسم الحساب",
      noBank: "لم يضبط المالك بيانات الحساب البنكي بعد؛ تواصل مع الدعم.", afterConfirm: "يُفعَّل الاشتراك بعد تأكيد المالك لاستلام المبلغ.",
      paid: "مدفوعة", pendingS: "بانتظار التأكيد", failed: "فشلت", view: "عرض", print: "طباعة", close: "إغلاق",
      confirmCancel: "سيتوقف التجديد وتبقى مزايا باقتك حتى نهاية الفترة المدفوعة. متابعة؟", ok: "تأكيد", back: "تراجع",
      payOk: "✓ تم تأكيد الدفع وتفعيل اشتراكك.", payWait: "لم يؤكد مزود الدفع العملية بعد. سنحدّث الحالة عند التأكيد.",
      payFail: "✗ لم تكتمل عملية الدفع.", invTitle: "فاتورة ضريبية مبسطة", seller: "البائع", buyer: "المشتري", subtotal: "المبلغ قبل الضريبة",
      vat: "ضريبة القيمة المضافة", total: "الإجمالي", vatNo: "الرقم الضريبي", lang: "English", none: "لا توجد مدفوعات بعد." },
    en: { title: "Subscription & billing", home: "Home", current: "Your plan", pending: "Payment awaiting confirmation", plans: "Plans",
      payments: "Payment history", date: "Date", plan: "Plan", amount: "Amount", status: "Status", invoice: "Invoice",
      month: "per month", free: "Free", sar: "SAR", perDay: "tasks per day", perMonth: "tasks per month", devices: "linked devices",
      cloud: "Cloud models", local: "Local models", prio: "Execution priority", yes: "Yes", no: "No", unlimited: "Unlimited",
      yourPlan: "Current plan", subscribe: "Subscribe", upgrade: "Upgrade", downgrade: "Downgrade", backFree: "Back to Free",
      cancel: "Cancel renewal", resume: "Resume subscription", renews: "Renews/ends on", endsAt: "Ends on", canceling: "Renewal canceled; benefits remain until",
      expired: "Your previous subscription ended; you are on the Free plan.", scheduled: "Plan", on: "starts on", today: "Today", thisMonth: "This month",
      login: "Sign in to see your subscription.", loginLink: "Sign in", pay: "Continue to payment", bank: "Bank transfer",
      ref: "Reference (put it in the transfer description)", iban: "IBAN", bankName: "Bank", accName: "Account name",
      noBank: "The owner has not set bank details yet; contact support.", afterConfirm: "Your plan activates once the owner confirms receipt.",
      paid: "Paid", pendingS: "Pending", failed: "Failed", view: "View", print: "Print", close: "Close",
      confirmCancel: "Renewal stops and your benefits stay until the end of the paid period. Continue?", ok: "Confirm", back: "Back",
      payOk: "✓ Payment confirmed and your plan is active.", payWait: "The payment provider has not confirmed yet. Status updates on confirmation.",
      payFail: "✗ The payment did not complete.", invTitle: "Simplified tax invoice", seller: "Seller", buyer: "Buyer", subtotal: "Subtotal",
      vat: "VAT", total: "Total", vatNo: "VAT number", lang: "العربية", none: "No payments yet." },
  }[LANG];
  if (LANG === "en") { document.documentElement.lang = "en"; document.documentElement.dir = "ltr"; }
  const $ = s => document.querySelector(s);
  const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };
  const fmtDate = ts => ts ? new Date(ts * 1000).toLocaleDateString(LANG === "ar" ? "ar-SA-u-ca-gregory" : "en-GB", { year: "numeric", month: "long", day: "numeric" }) : "—";
  const money = s => LANG === "ar" ? `${s} ${T.sar}` : `${T.sar} ${s}`;
  const planName = p => p ? (LANG === "ar" ? p.name_ar : p.name_en) : "";
  const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|;\s*)wonba_csrf=([^;]+)/) || [])[1] || "");
  async function api(path, body) {
    const r = await fetch(path, { method: body ? "POST" : "GET", credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json", "X-CSRF": csrf() } : {}, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({ ok: false, error: "HTTP " + r.status }));
    if (!r.ok || j.ok === false) { const e = new Error(j.error || "HTTP " + r.status); e.status = r.status; throw e; }
    return j;
  }
  const say = (text, kind = "") => { const m = $("#msg"); m.className = "msg " + kind; m.textContent = text; };
  const ask = text => new Promise(res => { $("#askText").textContent = text; const d = $("#askDlg");
    $("#askYes").onclick = () => { d.close(); res(true); }; $("#askNo").onclick = () => { d.close(); res(false); }; d.showModal(); });

  // static labels
  const label = { tTitle: "title", tHome: "home", tCurrent: "current", tPending: "pending", tPlans: "plans", tPayments: "payments", thDate: "date",
    thPlan: "plan", thAmount: "amount", thStatus: "status", thInvoice: "invoice", printBtn: "print", closeInv: "close", askYes: "ok", askNo: "back", langBtn: "lang" };
  for (const [id, k] of Object.entries(label)) { const n = document.getElementById(id); if (n) n.textContent = T[k]; }
  document.title = T.title + " — WONBA";
  $("#langBtn").onclick = () => { localStorage.setItem("wonba-lang", LANG === "ar" ? "en" : "ar"); location.reload(); };
  $("#closeInv").onclick = () => $("#invDlg").close();
  $("#printBtn").onclick = () => window.print();

  let ME = null, PLANS = [];
  const lim = v => (v == null || v < 0) ? T.unlimited : String(v);

  function renderPlans() {
    const box = $("#plans"); box.replaceChildren();
    const cur = ME?.subscription?.plan;
    for (const p of PLANS) {
      const c = el("article", "cardb plan" + (cur && cur.id === p.id ? " cur" : ""));
      c.append(el("h3", "", planName(p)));
      const price = el("div", "price", p.price_halalas ? money(p.price_sar) : T.free);
      if (p.price_halalas) price.append(el("small", "", " / " + T.month));
      c.append(price);
      const ul = el("ul");
      ul.append(el("li", "", `${lim(p.limits.tasks_per_day)} ${T.perDay}`), el("li", "", `${lim(p.limits.tasks_per_month)} ${T.perMonth}`),
        el("li", "", `${lim(p.limits.devices)} ${T.devices}`), el("li", "", `${T.cloud}: ${p.features.cloud_models ? T.yes : T.no}`),
        el("li", "", `${T.prio}: ${p.features.priority ?? 0}`));
      c.append(ul);
      const b = el("button", "btn pri");
      b.type = "button";
      if (!ME) { b.textContent = p.price_halalas ? T.subscribe : T.free; b.onclick = () => location.assign("/login?next=/billing"); }
      else if (cur.id === p.id) { b.textContent = T.yourPlan; b.disabled = true; }
      else if (!p.price_halalas) { b.textContent = T.backFree; b.className = "btn"; b.onclick = cancelSub; }
      else {
        b.textContent = cur.price_halalas === 0 ? T.subscribe : (p.price_halalas > cur.price_halalas ? T.upgrade : T.downgrade);
        b.onclick = () => checkout(p.id, b);
      }
      c.append(b);
      box.append(c);
    }
  }

  function renderMe() {
    const s = ME.subscription, p = s.plan, info = $("#subInfo");
    $("#subBox").hidden = false; info.replaceChildren();
    info.append(el("div", "price", planName(p)));
    if (s.status === "expired") info.append(el("p", "muted", T.expired));
    if (s.period_end) info.append(el("p", "muted", (s.cancel_at_period_end ? T.canceling : T.renews) + " " + fmtDate(s.period_end)));
    if (s.scheduled) info.append(el("p", "muted", `${T.scheduled} ${planName(PLANS.find(x => x.id === s.scheduled.plan_id))} ${T.on} ${fmtDate(s.scheduled.starts_at)}`));
    const u = $("#usageBox"); u.replaceChildren();
    for (const [k, used, max] of [[T.today, ME.usage.today.task || 0, ME.limits.tasks_per_day], [T.thisMonth, ME.usage.this_month.task || 0, ME.limits.tasks_per_month]]) {
      u.append(el("div", "", `${k}: ${used} / ${lim(max)}`));
      const m = el("div", "meter"), i = el("i"); i.style.width = (max > 0 ? Math.min(100, used / max * 100) : 0) + "%"; m.append(i); u.append(m);
    }
    const a = $("#subActions"); a.replaceChildren();
    if (p.price_halalas && !s.cancel_at_period_end) { const b = el("button", "btn dan", T.cancel); b.type = "button"; b.onclick = cancelSub; a.append(b); }
    if (p.price_halalas && s.cancel_at_period_end) { const b = el("button", "btn", T.resume); b.type = "button";
      b.onclick = async () => { try { await api("/api/billing/resume", {}); await load(); } catch (e) { say("✗ " + e.message, "bad"); } }; a.append(b); }
    const pend = ME.pending_payments || [];
    $("#pendBox").hidden = !pend.length;
    if (pend.length) { const pi = $("#pendInfo"); pi.replaceChildren();
      for (const x of pend) pi.append(el("p", "", `${planName(PLANS.find(q => q.id === x.plan_id)) || x.plan_id} — ${money(x.amount_sar)} — ${x.provider} — ${x.id}`)); }
  }

  async function renderPayments() {
    const rows = (await api("/api/billing/payments")).payments, tb = $("#payRows");
    $("#payBox").hidden = false; tb.replaceChildren();
    if (!rows.length) { const tr = el("tr"), td = el("td", "muted", T.none); td.colSpan = 5; tr.append(td); tb.append(tr); return; }
    for (const r of rows) {
      const tr = el("tr");
      const st = { paid: T.paid, pending: T.pendingS, failed: T.failed }[r.status] || r.status;
      tr.append(el("td", "num", fmtDate(r.created)), el("td", "", planName(PLANS.find(p => p.id === r.plan_id)) || r.plan_id),
        el("td", "num", money(r.amount_sar)));
      const s = el("td"); s.append(el("span", "badge " + r.status, st)); tr.append(s);
      const inv = el("td");
      if (r.invoice_no) { const b = el("button", "btn", T.view); b.type = "button"; b.onclick = () => showInvoice(r.invoice_no); inv.append(el("span", "mono hide-sm", r.invoice_no + " "), b); }
      tr.append(inv); tb.append(tr);
    }
  }

  async function showInvoice(no) {
    try {
      const v = (await api("/api/billing/invoices/" + encodeURIComponent(no))).invoice, b = $("#invBody");
      b.replaceChildren(el("h2", "", T.invTitle), el("p", "mono", v.no + " · " + v.issued_at));
      const t = el("table");
      const add = (k, val) => { const tr = el("tr"); tr.append(el("th", "", k), el("td", "", val)); t.append(tr); };
      add(T.seller, [v.seller.name, v.seller.address].filter(Boolean).join(" — "));
      if (v.seller.vat_number) add(T.vatNo, v.seller.vat_number);
      add(T.buyer, [v.buyer.name, v.buyer.email].filter(Boolean).join(" — "));
      add(T.plan, `${LANG === "ar" ? v.item.name_ar : v.item.name_en} (${v.item.period_days})`);
      add(T.subtotal, money(v.subtotal_sar)); add(`${T.vat} (${Math.round(v.vat_rate * 100)}%)`, money(v.vat_sar)); add(T.total, money(v.amount_sar));
      b.append(t); $("#invDlg").showModal();
    } catch (e) { say("✗ " + e.message, "bad"); }
  }

  async function checkout(planId, btn) {
    btn.disabled = true;
    try {
      const r = await api("/api/billing/checkout", { plan_id: planId });
      if (r.checkout_url && /^https?:\/\//.test(r.checkout_url)) { location.assign(r.checkout_url); return; }
      if (r.instructions) {
        const i = r.instructions, box = $("#pendInfo"); $("#pendBox").hidden = false; box.replaceChildren(el("h3", "", T.bank));
        const t = el("table"); const add = (k, v) => { const tr = el("tr"); tr.append(el("th", "", k), el("td", "mono", v)); t.append(tr); };
        add(T.amount, money(i.amount_sar)); add(T.ref, i.reference);
        if (i.iban) { add(T.bankName, i.bank_name || "—"); add(T.accName, i.account_name || "—"); add(T.iban, i.iban); }
        box.append(t, el("p", "muted", i.iban ? T.afterConfirm : T.noBank)); box.scrollIntoView({ behavior: "smooth" });
      }
    } catch (e) { say("✗ " + e.message, "bad"); } finally { btn.disabled = false; }
  }

  async function cancelSub() {
    if (!(await ask(T.confirmCancel))) return;
    try { await api("/api/billing/cancel", {}); await load(); } catch (e) { say("✗ " + e.message, "bad"); }
  }

  async function load() {
    PLANS = (await api("/api/billing/plans")).plans;
    try { ME = await api("/api/billing/me"); } catch (e) { if (e.status === 401) ME = null; else throw e; }
    renderPlans();
    if (ME) { renderMe(); await renderPayments(); }
    else { const m = $("#msg"); m.className = "msg"; m.replaceChildren(el("span", "", T.login + " ")); const a = el("a", "lnk", T.loginLink); a.href = "/login?next=/billing"; m.append(a); }
  }

  (async () => {
    try {
      const pid = new URLSearchParams(location.search).get("payment");
      if (pid) {
        try { const r = await api("/api/billing/return?payment=" + encodeURIComponent(pid));
          say(r.status === "paid" ? T.payOk : r.status === "failed" ? T.payFail : T.payWait, r.status === "paid" ? "ok" : r.status === "failed" ? "bad" : "");
        } catch (e) { say("✗ " + e.message, "bad"); }
        history.replaceState(null, "", "/billing");
      }
      await load();
    } catch (e) { say("✗ " + e.message, "bad"); }
  })();
})();
