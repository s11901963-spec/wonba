/* WONBA UI - every view is driven by real engine events or real API responses. */
"use strict";
const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const qs = new URLSearchParams(location.search);
if (qs.get("token")) { sessionStorage.setItem("wonba-token", qs.get("token")); history.replaceState(null, "", "/"); }
const TOKEN = sessionStorage.getItem("wonba-token") || "";
const RISKY = new Set(["delete", "install", "download", "network_send", "publish", "system_change", "service_control", "persistence", "obfuscated"]);
const CRIT = new Set(["privileged", "destructive", "security_tamper", "credential", "wonba_state"]);
const fmtTime = (t) => t ? new Date(t * 1000).toLocaleTimeString() : "";

async function api(method, path, body) {
  const opt = { method, headers: { "X-WONBA-Token": TOKEN } };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { data = { ok: false, error: "bad response" }; }
  if (!r.ok && data.ok === undefined) data.ok = false;
  data._http = r.status;
  return data;
}
function show(pre, obj) { pre.textContent = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2); }
function riskBadges(cats) {
  const span = el("span");
  (cats || []).forEach(c => span.appendChild(el("span", "risk" + (CRIT.has(c) ? " crit" : RISKY.has(c) ? " high" : ""), c)));
  return span;
}

/* ---------------- tabs ---------------- */
document.querySelectorAll("#tabs button").forEach(b => b.addEventListener("click", () => openTab(b.dataset.tab)));
function openTab(name) {
  document.querySelectorAll("#tabs button").forEach(x => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("active", x.id === "tab-" + name));
  const loaders = { brain: loadBrain, files: () => loadFiles(), monitor: () => { loadSessions(); loadTasks(); }, log: () => { loadCommands(); loadAudit(); },
    skills: loadSkills, undo: loadUndo, settings: loadSettings, terminal: () => { loadSessions(); fitActive(); },
    code: codeLoad, work: workLoad, design: designLoad, genesis: genLoad, ca: caLoad, evo: evoLoad, memory: loadMemory };
  if (loaders[name]) loaders[name]();
}

/* ---------------- chat ---------------- */
const messages = $("#messages");
/* safe Markdown for answers: everything is escaped first; code blocks get a copy button; only http(s) links */
/* answers are drawn by the visual renderer (assets/visual.js): rich markdown, diagrams, charts, comparisons, steps; the plain one stays as a fallback */
const mdActs = (lang, code) => ((/^(html?|svg)$/i.test(lang || "") || /^\s*(<!doctype html|<html[\s>]|<svg[\s>])/i.test(code)) ? '<button type="button" class="md-prev">▶ معاينة</button>' : "") + '<button type="button" class="md-dl">تحميل</button><button type="button" class="md-copy">نسخ</button>';
function mdToHtml(src) { return window.WV ? window.WV.render(src, { codeActions: mdActs }) : mdPlain(src); }
function mdPlain(src) {
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const blocks = [];
  let s = String(src || "").replace(/```([\w+-]*)[ \t]*\n?([\s\S]*?)```/g, (_, lang, code) => { blocks.push({ lang, code: code.replace(/\n$/, "") }); return `\u0000${blocks.length - 1}\u0000`; });
  s = esc(s)
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/^#{1,6}[ \t]*(.+)$/gm, "<strong class=\"md-h\">$1</strong>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>')
    .replace(/^[ \t]*[*\-][ \t]+/gm, "• ")
    .replace(/^---+$/gm, "<hr>")
    .replace(/\n/g, "<br>")
    .replace(/(<strong class="md-h">(?:(?!<\/strong>).)*<\/strong>)(<br>)+/g, "$1").replace(/<hr>(<br>)+/g, "<hr>").replace(/(<br>){3,}/g, "<br><br>");
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => {
    const b = blocks[+i];
    const prev = /^(html?|svg)$/i.test(b.lang) || /^\s*(<!doctype html|<html[\s>]|<svg[\s>])/i.test(b.code);
    return `<div class="md-code" data-lang="${esc(b.lang || "")}"><div class="md-bar"><span>${esc(b.lang || "code")}</span><span class="md-acts">${prev ? '<button type="button" class="md-prev">▶ معاينة</button>' : ""}<button type="button" class="md-dl">تحميل</button><button type="button" class="md-copy">نسخ</button></span></div><pre dir="ltr"><code>${esc(b.code)}</code></pre></div>`;
  });
}
/* code blocks in answers: copy, download as a file, and a live preview of HTML/SVG in a sealed frame */
const CODE_EXT = { html: "html", htm: "html", css: "css", js: "js", javascript: "js", ts: "ts", typescript: "ts", jsx: "jsx", tsx: "tsx",
  python: "py", py: "py", json: "json", bash: "sh", sh: "sh", shell: "sh", powershell: "ps1", ps1: "ps1", bat: "bat", cmd: "bat",
  sql: "sql", java: "java", c: "c", cpp: "cpp", "c++": "cpp", cs: "cs", csharp: "cs", go: "go", rust: "rs", rs: "rs", php: "php",
  ruby: "rb", rb: "rb", kotlin: "kt", swift: "swift", dart: "dart", yaml: "yml", yml: "yml", xml: "xml", svg: "svg",
  md: "md", markdown: "md", csv: "csv", txt: "txt" };
document.addEventListener("click", (e) => {
  const btn = e.target.closest && e.target.closest(".md-copy, .md-dl, .md-prev"); if (!btn) return;
  const box = btn.closest(".md-code"), code = box.querySelector("code").textContent, lang = (box.dataset.lang || "").toLowerCase();
  if (btn.classList.contains("md-copy")) {
    (navigator.clipboard ? navigator.clipboard.writeText(code) : Promise.reject()).then(() => { btn.textContent = "تم النسخ ✓"; setTimeout(() => { btn.textContent = "نسخ"; }, 1500); })
      .catch(() => { btn.textContent = "انسخ يدوياً"; });
  } else if (btn.classList.contains("md-dl")) {
    const ext = CODE_EXT[lang] || (/^\s*<(!doctype|html)/i.test(code) ? "html" : "txt");
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([code], { type: "text/plain;charset=utf-8" }));
    a.download = "wonba-code." + ext; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } else {
    let f = box.querySelector("iframe.md-frame");
    if (f) { f.remove(); btn.textContent = "▶ معاينة"; return; }
    f = document.createElement("iframe"); f.className = "md-frame"; f.title = "معاينة";
    f.setAttribute("sandbox", "allow-scripts allow-forms");     // no same-origin: the preview cannot reach this page
    f.srcdoc = /^\s*<svg[\s>]/i.test(code) ? `<!doctype html><body style="margin:0;display:grid;place-items:center;min-height:100vh">${code}</body>` : code;
    box.append(f); btn.textContent = "✕ إغلاق المعاينة";
  }
});
/* pictures WONBA shows while it works: kept in this computer's memory, fetched with the access token */
async function showPicture(ev) {
  const m = addMsg("pic", ""), fig = el("figure", "pic"), img = el("img"), cap = el("figcaption", "", ev.caption || "");
  img.alt = ev.caption || "صورة"; cap.dir = "auto"; fig.append(img, cap); m.appendChild(fig);
  try {
    const r = await fetch("/api/pictures/" + ev.id, { headers: { "X-WONBA-Token": TOKEN } });
    if (!r.ok) throw new Error("HTTP " + r.status);
    img.addEventListener("load", () => { messages.scrollTop = messages.scrollHeight; }, { once: true });
    img.src = URL.createObjectURL(await r.blob());
    img.addEventListener("click", () => { const box = el("div", "pic-box"), big = el("img"); big.src = img.src; big.alt = img.alt; box.appendChild(big); box.addEventListener("click", () => box.remove()); document.body.appendChild(box); });
    messages.scrollTop = messages.scrollHeight;
  } catch (e) { cap.textContent = "تعذر عرض الصورة: " + e.message; }
}
/* ---------------- screen control: observe -> one step -> check -> next (real mouse and keyboard) ---------------- */
const CU = { run: null };
const CU_STATUS = { starting: "يبدأ…", running: "يعمل", paused: "متوقف مؤقتاً", done: "✓ تم وتأكدت منه", done_unverified: "انتهى بدون إثبات",
  failed: "تعذّر", blocked: "توقف بسبب عائق", stopped: "أُوقف", interrupted: "انقطع — تقدر تكمل" };
const cuMode = () => (document.querySelector('input[name="cu-mode"]:checked') || {}).value || "supervised";
function cuButtons() {
  const st = CU.run && CU.run.status, live = ["running", "paused", "starting"].includes(st);
  $("#cu-pause").classList.toggle("hidden", st !== "running");
  $("#cu-resume").classList.toggle("hidden", !["paused", "interrupted", "blocked", "stopped", "failed"].includes(st));
  $("#cu-stop").classList.toggle("hidden", !live);
  $("#cu-start").disabled = live;
}
function cuShowRun(r) {
  CU.run = r || null;
  $("#cu-status").textContent = r ? `${CU_STATUS[r.status] || r.status}${r.result ? " — " + r.result : ""} · ${r.steps || 0} خطوة` : "";
  cuButtons();
}
async function cuShot(img, id) {
  try { const r = await fetch("/api/pictures/" + id, { headers: { "X-WONBA-Token": TOKEN } }); if (r.ok) img.src = URL.createObjectURL(await r.blob()); } catch (e) { /* picture gone */ }
}
function cuStep(s) {
  const v = s.verify, mark = !s.result || !s.result.ok ? "✗" : v ? (v.ok === true ? "✓" : v.ok === false ? "⚠" : "•") : "•";
  const li = el("li", ""); li.dir = "auto"; li.title = s.outcome || "";
  li.appendChild(el("div", "", `${mark} ${s.say}`));
  li.appendChild(el("div", "muted", s.outcome || ""));
  if (s.alerts && s.alerts.length) li.appendChild(el("div", "cu-alert", "⚠ " + s.alerts.join(" · ")));
  if (s.shot) { const img = el("img", "cu-shot"); img.alt = s.say; cuShot(img, s.shot); img.addEventListener("click", () => { const box = el("div", "pic-box"), big = el("img"); big.src = img.src; box.appendChild(big); box.addEventListener("click", () => box.remove()); document.body.appendChild(box); }); li.appendChild(img); }
  $("#cu-steps").appendChild(li); li.scrollIntoView({ block: "nearest" });
}
document.querySelectorAll('input[name="cu-mode"]').forEach(r => r.addEventListener("change", () => $("#cu-confirm-wrap").classList.toggle("hidden", cuMode() !== "autonomous")));
$("#cu-start").addEventListener("click", async () => {
  const goal = $("#cu-goal").value.trim(), mode = cuMode();
  if (!goal) { $("#cu-status").textContent = "اكتب أو قل وش تبغى يسوي على الشاشة."; return; }
  if (mode === "autonomous" && !$("#cu-confirm").checked) { $("#cu-status").textContent = "للوضع الذاتي: علّم على خانة الموافقة أولاً."; return; }
  $("#cu-steps").innerHTML = "";
  const r = await api("POST", "/api/computer/start", { goal, mode, confirm: mode === "autonomous", level: ($("#level") || {}).value || "" });
  if (!r.ok) { $("#cu-status").textContent = "تعذّر البدء: " + (r.error || r._http); return; }
  cuShowRun({ id: r.id, goal, mode, status: r.status, steps: 0 });
});
for (const op of ["pause", "resume", "stop"]) $("#cu-" + op).addEventListener("click", async () => {
  if (!CU.run) return;
  const r = await api("POST", `/api/computer/${CU.run.id}/${op}`, {});
  if (!r.ok) $("#cu-status").textContent = "تعذّر: " + (r.error || r._http);
});
(function cuVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition, mic = $("#cu-mic");
  if (!SR) { mic.disabled = true; mic.title = "متصفحك ما يدعم التعرّف على الصوت — استخدم Edge أو Chrome"; return; }
  let rec = null;
  mic.addEventListener("click", () => {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.lang = /[\u0600-\u06FF]/.test($("#cu-goal").value) || document.documentElement.lang === "ar" ? "ar-SA" : "en-US";
    rec.interimResults = true; rec.continuous = false;
    const base = $("#cu-goal").value ? $("#cu-goal").value + " " : "";
    rec.onresult = (e) => { let t = ""; for (const r of e.results) t += r[0].transcript; $("#cu-goal").value = base + t; };
    rec.onerror = (e) => { $("#cu-status").textContent = "الميكروفون: " + (e.error === "not-allowed" ? "اسمح للمتصفح باستخدام الميكروفون" : e.error); };
    rec.onend = () => { rec = null; mic.classList.remove("on"); };
    mic.classList.add("on"); rec.start();
  });
})();
(async function cuLoad() {
  const r = await api("GET", "/api/computer");
  if (!r.ok) { $("#cu-status").textContent = r.error || ""; $("#cu-start").disabled = true; return; }
  const m = document.querySelector(`input[name="cu-mode"][value="${r.mode}"]`); if (m) m.checked = true;
  $("#cu-confirm-wrap").classList.toggle("hidden", cuMode() !== "autonomous");
  if (r.capabilities && !r.capabilities.screen) $("#cu-status").textContent = "لا توجد شاشة على هذا الجهاز: " + (r.capabilities.screen_error || "");
  const last = (r.runs || [])[0];
  if (last && ["running", "paused", "interrupted"].includes(last.status)) {
    cuShowRun(last);
    const full = await api("GET", "/api/computer/" + last.id);
    if (full.ok) (full.run.steps || []).forEach(cuStep);
  }
})();
/* ---------------- workspaces: programming, work, design (the assistant works inside each one) ---------------- */
const SPACE = { tasks: {}, codeRoot: "", codeFile: "", designFile: "" };
const SPACE_HINT = {
  code: () => `[مساحة البرمجة — المجلد: ${SPACE.codeRoot || "مساحة العمل"}] اشتغل داخل هذا المجلد: اكتب الكود الحقيقي، شغّله واختبره، وصلّح الأخطاء قبل ما تقول خلصت.\n`,
  work: () => "[مساحة العمل] احفظ الملفات على سطح المكتب ما لم أحدد مكاناً، استخدم excel_build وأدوات المستندات، واقرأ الملف بعد حفظه للتأكد.\n",
  design: () => `[مساحة التصميم — المقاس: ${$("#design-format").selectedOptions[0].textContent} (format=${$("#design-format").value})] اتبع مهارة design-pro: صفحة HTML واحدة في designs/<اسم-قصير-بالإنجليزي>/index.html داخل مساحة العمل بتصميم احترافي، ثم design_check بنفس المقاس وصلّح كل ملاحظة حتى ينجح.${SPACE.designFile ? " التصميم المفتوح الحين: " + SPACE.designFile + " (عدّل عليه إذا طلبت تعديلاً)." : ""}\n`,
};
function spaceLine(log, text, cls) { const d = el("div", "sl " + (cls || "")); d.dir = "auto"; d.textContent = text; log.appendChild(d); log.scrollTop = log.scrollHeight; return d; }
function spaceEvent(sp, ev) {
  const log = $("#" + sp + "-log");
  if (ev.type === "tool_start") spaceLine(log, "🔧 " + (ev.summary || ev.tool), "tool");
  else if (ev.type === "tool_end") spaceLine(log, (ev.ok ? "  ✓ " : "  ✗ ") + ev.tool + (ev.ok ? "" : ": " + (ev.error || ev.status)), ev.ok ? "ok" : "bad");
  else if (ev.type === "assistant_message" && ev.text) { const d = spaceLine(log, "", "ans"); d.innerHTML = mdToHtml(ev.text); }
  else if (ev.type === "approval_request") spaceLine(log, "⚠ بانتظار موافقتك في تبويب المحادثة: " + ev.request.summary, "bad");
  else if (ev.type === "task_status" && !["running", "queued"].includes(ev.status)) {
    spaceLine(log, `— ${STATUS_AR[ev.status] || ev.status}${ev.verified ? " ✓ متحقق منها" : ""}`, ev.verified ? "ok" : "");
    ({ code: () => { codeTree(SPACE.codeRoot); if (SPACE.codeFile) codeOpen(SPACE.codeFile); }, work: workLoad, design: () => designLoad(true) })[sp]();
  }
}
async function spaceSend(sp) {
  const box = $("#" + sp + "-ask"), text = box.value.trim();
  if (!text) return;
  const log = $("#" + sp + "-log"); spaceLine(log, "👤 " + text, "me"); box.value = "";
  const r = await api("POST", "/api/chat", { message: SPACE_HINT[sp]() + text, level: ($("#level") || {}).value || "" });
  if (!r.ok) { spaceLine(log, "تعذّر الإرسال: " + (r.error || r._http), "bad"); return; }
  if (r.task_id) SPACE.tasks[r.task_id] = sp;
}
for (const sp of ["code", "work", "design"]) {
  $("#" + sp + "-send").onclick = () => spaceSend(sp);
  $("#" + sp + "-ask").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) spaceSend(sp); });
}
async function tool(name, args) { return api("POST", "/api/tool", { name, args }); }
// --- programming
async function codeLoad() {
  const r = await api("GET", "/api/projects"), sel = $("#code-proj"), cur = sel.value;
  sel.innerHTML = '<option value="">مساحة العمل</option>';
  (r.projects || []).forEach(p => { const o = el("option", "", p.name); o.value = p.path; sel.appendChild(o); });
  sel.value = cur; if (!SPACE.codeRoot) { const st = await api("GET", "/api/files"); SPACE.codeRoot = st.path || ""; }
  codeTree(SPACE.codeRoot);
}
$("#code-proj").onchange = async () => { const st = $("#code-proj").value ? { path: $("#code-proj").value } : await api("GET", "/api/files"); SPACE.codeRoot = st.path; codeTree(SPACE.codeRoot); };
$("#code-open").onclick = () => { if ($("#code-path").value.trim()) { SPACE.codeRoot = $("#code-path").value.trim(); codeTree(SPACE.codeRoot); } };
async function codeTree(path) {
  const r = await api("GET", "/api/files?path=" + encodeURIComponent(path || "")), ul = $("#code-tree"); ul.textContent = "";
  if (!r.ok) { ul.appendChild(el("li", "muted", r.error)); return; }
  $("#code-where").textContent = r.path;
  if (r.path !== SPACE.codeRoot) { const up = el("li", "", "⬆ .."); up.onclick = () => codeTree(r.parent); ul.appendChild(up); }
  (r.entries || []).filter(e => !e.name.startsWith(".") && e.name !== "node_modules").forEach(e => {
    const li = el("li", "", (e.dir ? "📁 " : "📄 ") + e.name); li.dir = "ltr";
    li.onclick = () => e.dir ? codeTree(e.path) : codeOpen(e.path); ul.appendChild(li);
  });
}
async function codeOpen(path) {
  const r = await api("GET", "/api/files/read?path=" + encodeURIComponent(path));
  SPACE.codeFile = path; $("#code-file").textContent = path; $("#code-frame").classList.add("hidden"); $("#code-editor").classList.remove("hidden");
  $("#code-editor").value = r.ok ? (r.binary ? "(ملف ثنائي لا يُعرض)" : r.text) : r.error; $("#code-editor").readOnly = !r.ok || !!r.binary || !!r.redacted;
}
$("#code-save").onclick = async () => {
  if (!SPACE.codeFile) return;
  const r = await tool("fs_write", { path: SPACE.codeFile, content: $("#code-editor").value });
  $("#code-out").textContent = r.ok ? "✓ انحفظ " + SPACE.codeFile : "✗ " + (r.error || r.status);
};
$("#code-test").onclick = async () => {
  $("#code-out").textContent = "… أختبر";
  const a = await tool("project_analyze", { path: SPACE.codeRoot });
  const name = a.data && (a.data.name || a.data.project && a.data.project.name);
  const r = name ? await tool("project_test", { name }) : a;
  $("#code-out").textContent = (r.ok ? "✓ " : "✗ ") + JSON.stringify(r.data || r.error, null, 1).slice(0, 3000);
};
$("#code-run").onclick = async () => {
  const a = await tool("project_analyze", { path: SPACE.codeRoot });
  const cmds = (a.data && (a.data.commands || a.data.project && a.data.project.commands)) || {};
  const cmd = cmds.dev || cmds.start || cmds.run || "";
  if (!cmd) { $("#code-out").textContent = "ما لقيت أمر تشغيل لهالمجلد. اطلب من المهندس: «شغّل المشروع». " + (a.error || ""); return; }
  await api("POST", "/api/terminal/run", { command: cmd, cwd: SPACE.codeRoot });
  $("#code-out").textContent = "▶ " + cmd + " — تابع المخرجات في تبويب الطرفية";
};
$("#code-preview").onclick = async () => {
  const target = SPACE.codeFile && /\.html?$/i.test(SPACE.codeFile) ? SPACE.codeFile : SPACE.codeRoot;
  const r = await api("POST", "/api/preview", { path: target });
  if (!r.ok) { $("#code-out").textContent = "✗ " + r.error; return; }
  $("#code-editor").classList.add("hidden"); const f = $("#code-frame"); f.classList.remove("hidden"); f.src = r.url;
};
// --- work
async function workLoad() {
  const r = await api("GET", "/api/recent"), ul = $("#work-recent"); ul.textContent = "";
  if (!(r.files || []).length) { ul.appendChild(el("li", "muted", "لا توجد مستندات بعد. اختر من «ابدأ بسرعة» أو اكتب طلبك.")); return; }
  r.files.forEach(f => {
    const li = el("li", ""), name = el("span", "", `${({ ".xlsx": "📊", ".docx": "📝", ".pptx": "📽️", ".pdf": "📄" })[f.name.slice(f.name.lastIndexOf(".")).toLowerCase()] || "📄"} ${f.name}`);
    const when = el("span", "muted", " · " + new Date(f.mtime * 1000).toLocaleString());
    const op = el("button", "", "فتح"); op.onclick = async () => { $("#work-out").textContent = "… أفتح"; const x = await tool("office_open", { path: f.path }); $("#work-out").textContent = x.ok ? `✓ انفتح${x.data && x.data.program ? " في " + x.data.program : ""}` : "✗ " + (x.error || (x.data && x.data.error) || x.status); };
    li.dir = "auto"; li.title = f.path; li.append(name, when, op); ul.appendChild(li);
  });
}
$("#work-refresh").onclick = workLoad;
document.querySelectorAll("#tab-work .quick button").forEach(b => b.onclick = () => {
  if (b.dataset.tabgo) { openTab(b.dataset.tabgo); return; }
  $("#work-ask").value = b.dataset.q; $("#work-ask").focus();
});
// --- design
async function designLoad(openNewest) {
  const st = await api("GET", "/api/files"), root = (st.path || "") + (/\\/.test(st.path || "") ? "\\designs" : "/designs");
  const r = await api("GET", "/api/files?path=" + encodeURIComponent(root)), ul = $("#design-list"); ul.textContent = "";
  const items = (r.entries || []).filter(e => e.dir).sort((a, b) => b.mtime - a.mtime);
  if (!items.length) { ul.appendChild(el("li", "muted", "لا توجد تصاميم بعد. اطلب من المصمم تصميماً.")); return; }
  items.forEach(e => { const li = el("li", "", "🎨 " + e.name); li.dir = "auto"; li.onclick = () => designOpen(e.path, e.name); ul.appendChild(li); });
  if (openNewest || !SPACE.designFile) designOpen(items[0].path, items[0].name);
}
async function designOpen(dir, name) {
  const r = await api("POST", "/api/preview", { path: dir });
  if (!r.ok) { $("#design-out").textContent = "✗ " + r.error; return; }
  SPACE.designFile = dir; $("#design-name").textContent = name; $("#design-frame").src = r.url;
}
$("#design-refresh").onclick = () => designLoad(false);
$("#design-check").onclick = async () => {
  if (!SPACE.designFile) return;
  $("#design-out").textContent = "… أرسمه بمقاسه وأفحصه";
  const r = await tool("design_check", { path: SPACE.designFile, format: $("#design-format").value });
  const d = r.data || {};
  $("#design-out").textContent = !r.ok ? "✗ " + (r.error || d.error || r.status) : d.passed ? "✅ نجح الفحص: جاهز للنشر" :
    `⚠ ${d.summary_ar}\n` + (d.issues || []).slice(0, 8).map(i => "• " + i.kind + ": " + (i.text || "")).join("\n") + "\n(اطلب من المصمم: «صلّح ملاحظات الفحص»)";
};
async function publishPath(path, outSel) {
  $(outSel).textContent = "… أنشر (وافق على طلب النشر)";
  const r = await tool("publish_page", { path });
  const d = r.data || {};
  if (!r.ok) { $(outSel).textContent = "✗ " + (r.error || d.error || r.status); return; }
  $(outSel).innerHTML = ""; const a = el("a", "", d.url); a.href = d.url; a.target = "_blank"; a.rel = "noopener";
  $(outSel).append((d.updated ? "✓ تحدّث الرابط: " : "✓ انتشر: "), a);
}
$("#design-publish").onclick = () => SPACE.designFile && publishPath(SPACE.designFile, "#design-out");
$("#code-publish").onclick = () => publishPath(SPACE.codeFile && /\.html?$/i.test(SPACE.codeFile) ? SPACE.codeFile : SPACE.codeRoot, "#code-out");
$("#design-folder").onclick = () => { if (SPACE.designFile) { openTab("files"); loadFiles(SPACE.designFile); } };
$("#design-png").onclick = async () => {
  if (!SPACE.designFile) return;
  $("#design-out").textContent = "… أصوّره";
  const sep = SPACE.designFile.includes("\\") ? "\\" : "/";
  const r = await tool("show_image", { source: "html", path: SPACE.designFile + sep + "index.html", caption: $("#design-name").textContent });
  $("#design-out").textContent = r.ok ? "✓ الصورة في المحادثة (تقدر تحفظها من هناك)" : "✗ " + (r.error || r.status);
};
/* ---------------- Genesis: goal -> plan with proofs -> approval -> real work within a time budget ---------------- */
const GEN = { plan: null, id: "", timer: null };
const GEN_STATE = { ready: "جاهز", running: "يعمل", pausing: "يوقف بعد المهمة الحالية", paused: "متوقف مؤقتاً", stopping: "يوقف…", stopped: "أُوقف",
  done: "✅ تحقق الهدف", blocked: "⛔ متوقف بسبب عائق", needs_you: "✋ يحتاجك", budget_used: "⏱ انتهى الوقت", interrupted: "انقطع — تقدر تكمل" };
const TASK_AR = { PENDING: "⏳", RUNNING: "⚙️", DONE: "✅", SKIPPED: "↷", FAILED: "❌", BLOCKED: "⛔", INTERRUPTED: "⏸", STUCK: "⚠️" };
async function genLoad() {
  const r = await api("GET", "/api/genesis"), ul = $("#gen-list"); ul.textContent = "";
  if (!(r.goals || []).length) ul.appendChild(el("li", "muted", "ما عندك أهداف بعد."));
  (r.goals || []).forEach(g => { const li = el("li", "", `${GEN_STATE[g.state] || g.state} · ${(g.goal || "").slice(0, 90)}`); li.dir = "auto"; li.onclick = () => genOpen(g.id); ul.appendChild(li); });
  if (!GEN.id && (r.goals || []).length) genOpen(r.goals[0].id);
}
function genPlanView(p) {
  const box = $("#gen-preview"); box.textContent = "";
  if (!p.ok) { box.appendChild(el("p", "bad", p.error || "تعذّر التخطيط")); return; }
  box.appendChild(el("p", "", "🎯 النتيجة المطلوبة: " + (p.outcome || "")));
  const ol = el("ol", "gen-plan");
  p.tasks.forEach((t, i) => {
    const li = el("li", ""); li.dir = "auto";
    const ti = el("input"); ti.value = t.title; ti.dir = "auto";
    const dw = el("div", "muted small", (t.done_when ? "✔ يثبت بـ: " + t.done_when : "") + (t.minutes ? ` · ~${t.minutes} د` : ""));
    const rm = el("button", "", "✕"); rm.title = "احذف المهمة"; rm.onclick = () => { p.tasks.splice(i, 1); genPlanView(p); };
    ti.oninput = () => { t.title = ti.value; };
    li.append(ti, rm, dw); ol.appendChild(li);
  });
  box.appendChild(ol);
  if ((p.assumptions || []).length) box.appendChild(el("p", "muted small", "افتراضات: " + p.assumptions.join(" · ")));
  if ((p.risks || []).length) box.appendChild(el("p", "muted small", "مخاطر: " + p.risks.join(" · ")));
  if (p.note) box.appendChild(el("p", "muted small", p.note));
  const add = el("button", "", "➕ مهمة"); add.onclick = () => { p.tasks.push({ title: "", detail: "", done_when: "", depends_on: [] }); genPlanView(p); };
  const go = el("button", "primary", `✅ وافقت — ابدأ (${p.estimate_min ? "تقدير ~" + p.estimate_min + " دقيقة" : p.tasks.length + " مهام"})`);
  go.onclick = async () => {
    const tasks = p.tasks.filter(t => t.title.trim());
    const r = await api("POST", "/api/genesis/start", { goal: $("#gen-goal").value.trim(), outcome: p.outcome, tasks, budget_min: +$("#gen-budget").value, autonomy: $("#gen-autonomy").value });
    if (!r.ok) { box.appendChild(el("p", "bad", r.error || "تعذّر البدء")); return; }
    box.textContent = ""; $("#gen-goal").value = ""; genOpen(r.id); genLoad();
  };
  box.append(add, go);
}
$("#gen-plan").onclick = async () => {
  const goal = $("#gen-goal").value.trim(); if (!goal) return;
  $("#gen-preview").textContent = "… أفهم الهدف وأخطط (قد يأخذ دقيقة)";
  GEN.plan = await api("POST", "/api/genesis/plan", { goal, level: ($("#level") || {}).value || "" });
  genPlanView(GEN.plan);
};
async function genOpen(id) {
  GEN.id = id; clearTimeout(GEN.timer);
  const r = await api("GET", "/api/genesis/" + id);
  if (!r.ok) return;
  $("#gen-run").classList.remove("hidden");
  $("#gen-title").textContent = r.goal;
  $("#gen-state").textContent = (GEN_STATE[r.state] || r.state) + (r.reason ? " — " + r.reason : "");
  $("#gen-time").textContent = ` · الوقت: ${r.used_min} من ${r.budget_min} دقيقة · ${({ assisted: "مساعد", supervised: "بإشراف", autonomous: "ذاتي" })[r.autonomy] || ""}`;
  $("#gen-appr").textContent = r.approvals ? ` · ⚠ ${r.approvals} بانتظار موافقتك (تبويب المحادثة)` : "";
  $("#gen-prog").style.width = Math.round(100 * (r.progress || 0)) + "%";
  const ol = $("#gen-tasks"); ol.textContent = "";
  r.tasks.forEach(t => {
    const li = el("li", "gen-task " + (t.status || "").toLowerCase()); li.dir = "auto";
    li.appendChild(el("div", "", `${TASK_AR[t.status] || "•"} ${t.title}${t.stage && t.status === "RUNNING" ? " — " + t.stage : ""}${t.attempts > 1 ? " (محاولة " + t.attempts + ")" : ""}`));
    if (t.last_error) li.appendChild(el("div", "bad small", t.last_error.slice(0, 240)));
    (t.evidence || []).forEach(e => li.appendChild(el("div", "ok small", "دليل: " + String(e).slice(0, 200))));
    if ((t.files || []).length) li.appendChild(el("div", "muted small", "ملفات: " + t.files.map(f => f.path || f).join("، ").slice(0, 240)));
    ol.appendChild(li);
  });
  const lg = $("#gen-log"); lg.textContent = ""; (r.log || []).slice().reverse().forEach(x => { const li = el("li", "", `${fmtTime(x.t)} ${x.text}`); li.dir = "auto"; lg.appendChild(li); });
  const live = ["running", "pausing", "stopping"].includes(r.state);
  $("#gen-go").disabled = live; $("#gen-one").disabled = live; $("#gen-pause").disabled = r.state !== "running"; $("#gen-stop").disabled = !live;
  if (live) GEN.timer = setTimeout(() => genOpen(id), 3000);
}
for (const [btn, op] of [["#gen-go", "run"], ["#gen-one", "one"], ["#gen-pause", "pause"], ["#gen-stop", "stop"]])
  $(btn).onclick = async () => { if (!GEN.id) return; const r = await api("POST", `/api/genesis/${GEN.id}/${op}`, {}); if (!r.ok) $("#gen-out").textContent = r.error || ""; genOpen(GEN.id); genLoad(); };
$("#gen-report").onclick = async () => {
  const r = await api("POST", `/api/genesis/${GEN.id}/report`, {});
  const box = $("#gen-extra"); box.textContent = ""; const d = el("div", "md"); d.dir = "auto"; d.innerHTML = mdToHtml(r.markdown || r.error || ""); box.appendChild(d);
};
$("#gen-improve").onclick = async () => {
  $("#gen-out").textContent = "… أراجع النتيجة وأقترح";
  const r = await api("POST", `/api/genesis/${GEN.id}/improve`, { level: ($("#level") || {}).value || "" });
  $("#gen-out").textContent = ""; const box = $("#gen-extra"); box.textContent = "";
  if (!r.ok) { box.appendChild(el("p", "bad", r.error)); return; }
  const picks = r.ideas.map(i => { const l = el("label", "gen-idea"), c = el("input"); c.type = "checkbox"; c.checked = true; l.dir = "auto"; l.append(c, ` ${i.title} — `, el("span", "muted small", i.why || i.detail)); box.appendChild(l); return [c, i]; });
  const b = el("button", "primary", "➕ أضف المختار ونفّذه"); b.onclick = async () => { await api("POST", `/api/genesis/${GEN.id}/add`, { ideas: picks.filter(([c]) => c.checked).map(([, i]) => i) }); box.textContent = ""; genOpen(GEN.id); };
  box.appendChild(b);
};
/* ---------------- Custom Agents: user-named agent = instructions + a real, chosen subset of WONBA's own tools ---- */
const CA = { tools: [], editing: null };
$("#ca-budget").onchange = () => $("#ca-hours-wrap").classList.toggle("hidden", $("#ca-budget").value !== "long");
function caRenderTools(selected) {
  const sel = new Set(selected || []);
  const box = $("#ca-tools"); box.textContent = "";
  CA.tools.forEach(t => {
    const l = el("label", "chk"); l.dir = "ltr"; const c = el("input"); c.type = "checkbox"; c.value = t.name; c.checked = sel.has(t.name);
    l.append(c, ` ${t.name}`, el("span", "muted small", " — " + (t.description || "").slice(0, 90)));
    box.appendChild(l);
  });
}
function caResetForm() {
  CA.editing = null; $("#ca-name").value = ""; $("#ca-instructions").value = ""; $("#ca-budget").value = "normal";
  $("#ca-hours-wrap").classList.add("hidden"); $("#ca-hours").value = 8; $("#ca-create").textContent = "➕ أنشئ الوكيل";
  $("#ca-cancel-edit").classList.add("hidden"); caRenderTools([]);
}
async function caLoad() {
  const r = await api("GET", "/api/custom_agents");
  if (!r.ok) return;
  CA.tools = r.available_tools || [];
  if (!CA.editing) caRenderTools([]);
  const ul = $("#ca-list"); ul.textContent = "";
  if (!(r.agents || []).length) ul.appendChild(el("li", "muted", "ما أنشأت أي وكيل مخصص بعد."));
  (r.agents || []).forEach(a => {
    const li = el("li", ""); li.dir = "auto";
    li.appendChild(el("div", "", `🧩 ${a.name} — ${a.tools.length} أداة · ${a.budget_level === "long" ? "ميزانية " + (a.hours || 8) + " ساعة" : "ميزانية عادية"}`));
    li.appendChild(el("div", "muted small", (a.instructions || "").slice(0, 160)));
    const bar = el("div", "toolbar");
    const run = el("button", "primary", "▶ شغّل"); run.onclick = () => caOpenRun(a);
    const edit = el("button", "", "✎ عدّل"); edit.onclick = () => caEdit(a);
    const del = el("button", "stop", "✕ احذف"); del.onclick = async () => {
      if (!confirm(`حذف الوكيل «${a.name}»؟`)) return;
      await api("POST", `/api/custom_agents/${a.id}/delete`, {}); caLoad();
    };
    bar.append(run, edit, del); li.appendChild(bar); ul.appendChild(li);
  });
}
function caEdit(a) {
  CA.editing = a.id; $("#ca-name").value = a.name; $("#ca-instructions").value = a.instructions;
  $("#ca-budget").value = a.budget_level; $("#ca-hours-wrap").classList.toggle("hidden", a.budget_level !== "long");
  $("#ca-hours").value = a.hours || 8; $("#ca-create").textContent = "💾 احفظ التعديل"; $("#ca-cancel-edit").classList.remove("hidden");
  caRenderTools(a.tools); $("#ca-name").scrollIntoView({ behavior: "smooth" });
}
$("#ca-cancel-edit").onclick = caResetForm;
$("#ca-create").onclick = async () => {
  const name = $("#ca-name").value.trim(), instructions = $("#ca-instructions").value.trim();
  const tools = Array.from($("#ca-tools").querySelectorAll("input:checked")).map(c => c.value);
  const budget_level = $("#ca-budget").value, hours = budget_level === "long" ? +$("#ca-hours").value : null;
  if (!name || !instructions) { $("#ca-out").textContent = "اكتب الاسم والتعليمات"; return; }
  const body = { name, instructions, tools, budget_level, hours };
  const r = CA.editing ? await api("POST", `/api/custom_agents/${CA.editing}/update`, body) : await api("POST", "/api/custom_agents", body);
  $("#ca-out").textContent = r.ok ? "" : (r.error || "تعذّر الحفظ");
  if (r.ok) { caResetForm(); caLoad(); }
};
function caOpenRun(a) {
  $("#ca-run-card").classList.remove("hidden"); $("#ca-run-title").textContent = `▶ تشغيل: ${a.name}`;
  $("#ca-run-msg").value = ""; $("#ca-run-result").textContent = ""; $("#ca-run-out").textContent = "";
  $("#ca-run-go").onclick = async () => {
    const message = $("#ca-run-msg").value.trim(); if (!message) return;
    $("#ca-run-out").textContent = "… يعمل";
    const r = await api("POST", `/api/custom_agents/${a.id}/run`, { message });
    $("#ca-run-out").textContent = "";
    const box = $("#ca-run-result"); box.textContent = "";
    if (!r.ok && r.error) { box.appendChild(el("p", "bad", r.error)); return; }
    box.appendChild(el("p", "", `الحالة: ${r.status || ""} · ${r.verified ? "تحقق ✅" : "غير متحقق ⚠️"}`));
    const d = el("div", "md"); d.dir = "auto"; d.innerHTML = mdToHtml(r.message || ""); box.appendChild(d);
  };
}
caResetForm();
/* ---------------- Evolution lab: measure -> weaknesses -> candidates -> experiment -> your approval ---------------- */
const EVO = { data: null, timers: {}, suites: {}, kinds: {} };
const EVO_STATUS = { production: "🟢 في العمل الفعلي", candidate: "مرشّح", archived: "مؤرشف" };
const EVO_VERDICT = { better: "✅ أفضل (مؤكد)", maybe_better: "🟡 أفضل غير مؤكد", not_better: "➖ ليس أفضل", regression: "🔻 تراجع",
  inconclusive: "⚠ غير حاسم (أخطاء اتصال)" };
const EVO_JOB = { eval: "تقييم", propose: "اقتراح تحسينات", experiment: "تجربة مقارنة", promote: "اعتماد (ينتظر موافقتك)", rollback: "استرجاع (ينتظر موافقتك)",
  check: "فحص تراجع", dataset: "موافقة على بيانات", train: "تدريب" };
function evoKind(k) { return el("span", "evo-kind " + k, (EVO.kinds[k] || k).split(" — ")[0]); }
function evoScores(sc) {
  const d = el("span", "small");
  Object.entries(sc || {}).forEach(([k, v]) => d.appendChild(el("span", "evo-suite", `${EVO.suites[k] || k}: ${v}`)));
  return d;
}
async function evoLoad() {
  const r = await api("GET", "/api/evolution");
  if (!r.ok) { $("#evo-prod").textContent = r.error || "المختبر غير متاح"; return; }
  EVO.data = r; EVO.suites = r.suite_names || {}; EVO.kinds = r.kinds || {};
  const p = r.production || {}, box = $("#evo-prod"); box.textContent = "";
  const row = el("div", "evo-prod-box"), nt = el("span", "small", p.note || ""); nt.dir = "auto"; row.append(el("b", "", p.id || "—"), evoKind(p.kind || "base"), nt); box.appendChild(row);
  const last = evoLast(p);
  box.appendChild(el("div", "small", last ? `آخر قياس على قسم الاختبار: ${last.overall}/100 (${Object.keys(last.suites).length} أقسام)` : "لم يُقَس بعد — اضغط «قِس الآن».")); if (last) box.appendChild(evoScores(last.suites));
  if (p.validated && Object.keys(p.validated).length) { box.appendChild(el("div", "muted small", "الدرجات المعتمدة عند اعتماده:")); box.appendChild(evoScores(p.validated)); }
  $("#evo-auto").checked = !!r.auto_restore; $("#evo-tol").value = r.tolerance; $("#evo-hours").value = r.check_hours;
  evoJobs(r.jobs || []); evoRuns(r.runs || []); evoVersions(r.versions || []); evoTrain(r); evoChecks(r.checks || []);
}
function evoLast(v) { return (v.evals || []).filter(e => e.split === "test").slice(-1)[0]; }
function evoJobs(jobs) {
  const ul = $("#evo-jobs"); ul.textContent = "";
  const live = jobs.filter(j => j.status === "running" || Date.now() / 1000 - (j.finished || 0) < 600);
  if (!live.length) ul.appendChild(el("li", "muted", "لا شيء يعمل الآن."));
  live.forEach(j => {
    const li = el("li", ""); li.dir = "auto";
    const st = j.status === "running" ? `⚙️ ${Math.round(100 * (j.progress || 0))}% ${j.now || ""}` : j.status === "done" ? "✅ انتهى" : "❌ " + (j.error || "فشل");
    li.append(el("b", "", (EVO_JOB[j.kind] || j.kind) + " "), el("span", "", st));
    const res = j.result || {};
    if (j.status === "done" && res.ok === false) li.appendChild(el("div", "bad small", res.error || ""));
    if (j.status === "done" && res.overall !== undefined) li.appendChild(el("span", "small", ` · النتيجة ${res.overall}/100`));
    if (j.status === "done" && res.compare) li.appendChild(el("span", "small", ` · ${EVO_VERDICT[res.compare.verdict] || ""} (${res.compare.delta >= 0 ? "+" : ""}${res.compare.delta})`));
    if (j.status === "done" && res.regression !== undefined) li.appendChild(el("span", res.regression ? "bad small" : "small", res.regression ? " · 🔻 تراجع" + (res.restore && res.restore.restored ? ` — رُجّع ${res.restore.to}` : "") : " · لا تراجع"));
    if (j.status === "done" && res.next) li.appendChild(el("div", "small", res.next));
    if (j.status === "done" && res.candidates) li.appendChild(el("span", "small", ` · ${res.candidates.length} إصدارات مرشّحة جديدة في سجل الإصدارات`));
    if (j.status === "running" && ["promote", "rollback", "dataset"].includes(j.kind)) {
      li.appendChild(el("span", "bad", " ⚠ بانتظار موافقتك في لوحة الموافقات أسفل الشاشة"));
    } else if (j.status === "running") { const c = el("button", "", "إلغاء"); c.onclick = () => api("POST", `/api/evolution/job/${j.id}/cancel`, {}); li.appendChild(c); }
    if (j.status === "running") evoWatch(j.id);
    ul.appendChild(li);
  });
}
function evoWatch(id) {
  if (EVO.timers[id]) return;
  EVO.timers[id] = setInterval(async () => {
    const r = await api("GET", "/api/evolution/job/" + id);
    if (!r.ok || r.job.status !== "running") { clearInterval(EVO.timers[id]); delete EVO.timers[id]; evoLoad(); if (r.ok && r.job.result && r.job.result.report) evoShowReport(r.job.result.id); return; }
    const d = EVO.data; if (d) { d.jobs = (d.jobs || []).map(j => j.id === id ? r.job : j); evoJobs(d.jobs); }
  }, 2000);
}
async function evoStart(path, body) {
  const r = await api("POST", path, body || {});
  if (!r.ok) { alertBox(r.error || "تعذّر"); return null; }
  await evoLoad(); if (r.job) evoWatch(r.job.id); return r;
}
function alertBox(text) { const li = el("li", "bad", text); li.dir = "auto"; $("#evo-jobs").prepend(li); }
function evoRuns(runs) {
  const box = $("#evo-runs"); box.textContent = "";
  if (!runs.length) { box.appendChild(el("p", "muted small", "ما فيه تقييمات بعد.")); return; }
  const t = el("table"); t.innerHTML = "<tr><th>الوقت</th><th>الإصدار</th><th>القسم</th><th>الإجمالي</th><th>الأقسام</th><th>النموذج</th></tr>";
  runs.forEach(x => {
    const tr = el("tr"); tr.style.cursor = "pointer"; tr.onclick = () => evoRun(x.id);
    tr.append(el("td", "", new Date(x.started * 1000).toLocaleString()), el("td", "", x.version || "—"), el("td", "", x.split === "test" ? "اختبار" : x.split === "dev" ? "تطوير" : x.split),
      el("td", "score", String(x.overall)), el("td", "note"), el("td", "small", x.model || ""));
    tr.children[4].appendChild(evoScores(x.suites)); t.appendChild(tr);
  });
  const wrap = el("div", "tbl"); wrap.appendChild(t); box.appendChild(wrap);
}
async function evoRun(id) {
  const r = await api("GET", "/api/evolution/run/" + id), box = $("#evo-run-detail"); box.textContent = "";
  if (!r.ok) { box.appendChild(el("p", "bad", r.error)); return; }
  box.appendChild(el("h4", "", `نقاط الضعف في ${id} (${r.run.overall}/100)`));
  r.weaknesses.weakest.forEach(w => {
    const d = el("div", "md"); d.dir = "auto";
    d.appendChild(el("b", "", `${w.suite_ar}: ${w.score}/100`));
    if (w.errors) d.appendChild(el("div", "muted small", `(${w.errors} سؤال ما رد عليه الخادم — مستبعد من الدرجة)`));
    if (w.weak_tags.length) d.appendChild(el("div", "small", "الأضعف: " + w.weak_tags.map(([t, v]) => `${t} ${v}`).join(" · ")));
    w.failures.forEach(f => d.appendChild(el("div", "muted small", `✗ ${f.id} ${f.tag ? "(" + f.tag + ")" : ""}: ${f.error || f.note || ""} ${f.answer ? "← " + f.answer.slice(0, 120) : ""}`)));
    box.appendChild(d);
  });
  const prod = (EVO.data || {}).production || {};
  if (r.run.version === prod.id) {
    const b = el("button", "primary", "💡 اقترح إصدارات تعالج نقاط الضعف");
    b.onclick = () => evoStart("/api/evolution/propose", { run: id });
    box.appendChild(b);
    box.appendChild(el("p", "muted small", "تحسين التعليمات يُبنى من أخطاء «قسم التطوير» فقط، والحكم يكون على «قسم الاختبار» — حتى لا يغش الإصدار الجديد."));
  }
}
function evoVersions(vs) {
  const box = $("#evo-versions"); box.textContent = "";
  const t = el("table"); t.innerHTML = "<tr><th>الإصدار</th><th>النوع</th><th>الوصف</th><th>الحالة</th><th>آخر نتيجة</th><th></th></tr>";
  vs.forEach(v => {
    const tr = el("tr"), last = evoLast(v), acts = el("td");
    const st = (EVO_STATUS[v.status] || v.status) + (v.approved ? " · معتمد" : "");
    tr.append(el("td", "score", v.id), el("td"), el("td", "note", v.note || ""), el("td", "small", st),
      el("td", "small", (last ? `${last.overall}/100 (${Object.keys(last.suites).length} أقسام)` : "—") + (v.verdict ? " · " + (EVO_VERDICT[v.verdict] || v.verdict) : "")), acts);
    tr.children[1].appendChild(evoKind(v.kind)); tr.children[2].dir = "auto";
    if (v.status !== "production") {
      const ex = el("button", "", "🧪 قارن بالإنتاج"); ex.onclick = () => evoStart("/api/evolution/experiment", { candidate: v.id, limit: $("#evo-quick").checked ? 4 : 0 }); acts.appendChild(ex);
      if (v.last_experiment && v.verdict !== "regression" && v.status === "candidate") { const ok = el("button", "primary", "✅ اعتمد"); ok.title = "يطلب موافقتك"; ok.onclick = () => evoStart("/api/evolution/promote", { version: v.id }); acts.appendChild(ok); }
      if (v.approved && v.status === "archived") { const rb = el("button", "", "↩ استرجع"); rb.onclick = () => evoStart("/api/evolution/rollback", { version: v.id }); acts.appendChild(rb); }
    }
    if (v.kind === "finetuned") {
      const base = vs.find(x => x.kind === "model" && ((x.config || {}).model || {}).local_dir === ((v.config || {}).model || {}).base);
      if (base) { const cb = el("button", "", "⚖ قبل/بعد التدريب"); cb.onclick = () => evoStart("/api/evolution/experiment", { candidate: v.id, baseline: base.id, suites: ["screen"], limit: $("#evo-quick").checked ? 4 : 0 }); acts.appendChild(cb); }
    }
    if (v.last_experiment) { const rp = el("button", "", "📄 التقرير"); rp.onclick = () => evoShowReport(v.last_experiment); acts.appendChild(rp); }
    t.appendChild(tr);
  });
  const wrap = el("div", "tbl"); wrap.appendChild(t); box.appendChild(wrap);
}
async function evoShowReport(eid) {
  const r = await api("GET", "/api/evolution/experiment/" + eid), box = $("#evo-report"); box.textContent = "";
  const md = (r.markdown || r.error || "").split("\n"), d = el("div", "md"); d.dir = "rtl";
  const head = md.filter(l => !l.startsWith("|")), cut = head.findIndex(l => l.startsWith("**ملاحظة"));
  const top = el("div"); top.innerHTML = mdToHtml(head.slice(0, cut < 0 ? head.length : cut).join("\n").trim()); d.appendChild(top);
  const c = (r.experiment || {}).compare;
  if (c) {
    const wrap = el("div", "tbl"), t = el("table");
    t.innerHTML = "<tr><th>القسم</th><th>قبل</th><th>المرشّح</th><th>الفرق</th><th>فوز/خسارة</th><th>p</th></tr>";
    Object.entries(c.suites).forEach(([s, x]) => {
      const tr = el("tr"); tr.append(el("td", "", EVO.suites[s] || s), el("td", "", String(x.a)), el("td", "score", String(x.b)),
        el("td", x.delta > 0 ? "up" : x.delta < 0 ? "down" : "", (x.delta > 0 ? "+" : "") + x.delta), el("td", "", `${x.wins}/${x.losses}`), el("td", "", String(x.p)));
      t.appendChild(tr);
    });
    wrap.appendChild(t); d.appendChild(wrap);
  }
  if (cut >= 0) { const end = el("div"); end.innerHTML = mdToHtml(head.slice(cut).join("\n").trim()); d.appendChild(end); }
  box.appendChild(d);
}
function evoTrain(r) {
  const tr = r.training || {}, box = $("#evo-train-ready"); box.textContent = "";
  const libs = Object.entries(tr.libraries || {}).map(([k, v]) => `${v ? "✓" : "✗"} ${k}`).join(" · ");
  box.appendChild(el("div", tr.ready ? "ok" : "muted", (tr.ready ? "✅ هذا الجهاز جاهز للتدريب" : "⚠ هذا الجهاز ما يقدر يدرّب بعد") + ` (${libs}${tr.gpu ? " · GPU" : " · بدون GPU"})`));
  if (!tr.ready) box.appendChild(el("div", "muted small", tr.how || ""));
  const ds = $("#evo-datasets"); ds.textContent = "";
  (r.datasets || []).slice(0, 6).forEach(d => {
    const row = el("div", "toolbar small"); row.dir = "auto";
    row.appendChild(el("span", "", `${d.id}: ${d.rows} مثال (${Object.entries(d.sources || {}).map(([k, v]) => k + " " + v).join("، ")}) · بصمة ${d.sha} · ${d.approved ? "✅ موافق عليها" : "⏳ تحتاج موافقتك"}`));
    if (!d.approved) { const a = el("button", "", "✅ وافق على استخدامها"); a.onclick = () => evoStart(`/api/evolution/dataset/${d.id}/approve`, {}); row.appendChild(a); }
    else { const t = el("button", "primary", "🏋 درّب"); t.disabled = !tr.ready; t.title = tr.ready ? "" : "ثبّت المكتبات أولاً"; t.onclick = () => evoStart("/api/evolution/train", { dataset: d.id, base: $("#evo-base").value.trim(), budget: +$("#evo-budget").value }); row.appendChild(t); }
    ds.appendChild(row);
  });
}
function evoChecks(cs) {
  const ul = $("#evo-checks"); ul.textContent = "";
  if (!cs.length) ul.appendChild(el("li", "muted", "ما فيه فحوص بعد."));
  cs.forEach(c => {
    const li = el("li", c.regression ? "bad" : "");
    const what = c.note ? "📏 أول قياس: صار هو المرجع لهذا الإصدار" : c.regression ? "🔻 تراجع في " + Object.keys(c.drops || {}).map(s => EVO.suites[s] || s).join("، ") +
      (c.restore && c.restore.restored ? ` — رُجّع تلقائياً للإصدار ${c.restore.to}` : c.restore && c.restore.recommend ? ` — يُنصح باسترجاع الإصدار ${c.restore.recommend}` : "") : "✅ لا تراجع";
    const w = el("span", "", what + " "), when = el("span", "muted", `(${new Date(c.t * 1000).toLocaleString()})`);
    w.dir = "rtl"; when.dir = "ltr";                       // keep the version number next to its words
    li.append(el("b", "", `الإصدار ${c.production}: `), w, when);
    ul.appendChild(li);
  });
}
$("#evo-measure").onclick = () => evoStart("/api/evolution/evaluate", { split: "test", limit: $("#evo-quick").checked ? 4 : 0 });
$("#evo-check").onclick = () => evoStart("/api/evolution/check", { limit: $("#evo-quick").checked ? 4 : 0 });
$("#evo-snap").onclick = async () => { const r = await api("POST", "/api/evolution/knowledge", {}); if (!r.ok) alertBox(r.error); evoLoad(); };
$("#evo-build-ds").onclick = async () => {
  const sources = []; if ($("#evo-src-syn").checked) sources.push("synthetic_screen"); if ($("#evo-src-proven").checked) sources.push("proven_steps");
  const r = await api("POST", "/api/evolution/dataset", { sources }); if (!r.ok) alertBox(r.error); evoLoad();
};
$("#evo-save-opts").onclick = async () => {
  const r = await api("POST", "/api/evolution/options", { auto_restore: $("#evo-auto").checked, tolerance: +$("#evo-tol").value, check_hours: +$("#evo-hours").value });
  $("#evo-opts-out").textContent = r.ok ? "✓ حُفظ" : r.error; evoLoad();
};
function addMsg(cls, text) { const m = el("div", "msg " + cls); m.dir = "auto"; if (cls === "final" || (cls === "" && text)) m.innerHTML = mdToHtml(text); else m.textContent = text; messages.appendChild(m); messages.scrollTop = messages.scrollHeight; return m; }
$("#chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const t = $("#chat-input").value.trim(); if (!t) return;
  $("#chat-input").value = "";
  const r = await api("POST", "/api/chat", { message: t, level: $("#level").value });
  if (!r.ok) addMsg("sys", "تعذر الإرسال: " + (r.error || r._http));
});
/* the five model levels (the real model behind each one is not shown) */
const LEVEL_ICON = { max: "🔥", strong: "🟣", medium: "🔵", light: "🟢", fast: "⚡" };
async function loadLevels() {
  const r = await api("GET", "/api/levels");
  if (!r.ok) return;
  const saved = localStorage.getItem("wonba-level") || r.default || "medium";
  document.querySelectorAll("select.level").forEach(sel => {
    sel.replaceChildren(...r.levels.map(l => {
      const o = el("option", "", `${LEVEL_ICON[l.id] || ""} ${l.label}`);
      o.value = l.id; o.title = l.hint + (l.available ? "" : " — غير مربوط بنموذج بعد");
      if (!l.available) o.textContent += " (غير مربوط)";
      return o;
    }));
    sel.value = saved;
    sel.onchange = () => { localStorage.setItem("wonba-level", sel.value); document.querySelectorAll("select.level").forEach(s => { s.value = sel.value; }); };
  });
}
$("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#chat-send").click(); } });
const toolCards = new Map(); const deltas = new Map();

/* ---------------- approvals ---------------- */
const apprCards = new Map();
function renderApproval(req) {
  if (apprCards.has(req.id)) return;
  const card = el("div", "appr");
  card.appendChild(el("div", "", `${req.tool}`)).appendChild(riskBadges(req.categories));
  card.appendChild(el("code", "", req.summary || "")).dir = "auto";
  (req.reasons || []).forEach(r => card.appendChild(el("div", "muted small", "• " + r)));
  if (req.details && req.details.args) { const d = el("details"); d.appendChild(el("summary", "", "التفاصيل")); d.appendChild(el("pre", "small", JSON.stringify(req.details.args, null, 2))); card.appendChild(d); }
  const btns = el("div", "btns");
  const decide = async (approve, scope) => { btns.querySelectorAll("button").forEach(b => b.disabled = true); const r = await api("POST", `/api/approvals/${req.id}`, { approve, scope }); if (!r.ok) { addMsg("sys", "فشل القرار: " + r.error); } };
  const yes = el("button", "yes", "موافقة لهذه المرة"); yes.onclick = () => decide(true, "once"); btns.appendChild(yes);
  if (req.grantable) { const t = el("button", "", "موافقة لبقية المهمة"); t.onclick = () => decide(true, "task"); btns.appendChild(t); }
  const no = el("button", "no", "رفض"); no.onclick = () => decide(false, "once"); btns.appendChild(no);
  card.appendChild(btns);
  $("#approval-list").appendChild(card); apprCards.set(req.id, card); updateApprovals();
}
function updateApprovals() {
  const n = apprCards.size; $("#approvals").classList.toggle("hidden", n === 0);
  $("#appr-count").classList.toggle("hidden", n === 0); $("#appr-count").textContent = n;
}
function resolveApproval(id, status) { const c = apprCards.get(id); if (c) { c.remove(); apprCards.delete(id); } updateApprovals(); }

/* ---------------- terminal ---------------- */
const sessions = new Map(); let activeSid = null;
const termHost = $("#term-host"), termTabs = $("#term-tabs");
function ensureSession(sid, info) {
  let s = sessions.get(sid);
  if (!s) {
    s = { sid, info: info || {}, buf: [], term: null, status: (info && info.status) || "running" };
    const b = el("button", "running", (info && (info.title || info.command || info.kind)) ? String(info.command || info.title || info.kind).slice(0, 28) : sid);
    b.onclick = () => selectSession(sid); s.tab = b; termTabs.appendChild(b); sessions.set(sid, s);
  } else if (info) { Object.assign(s.info, info); }
  return s;
}
function attachTerm(s) {
  if (s.term) return;
  s.el = el("div", "term-pane"); termHost.appendChild(s.el);
  s.term = new Terminal({ convertEol: true, fontSize: 13, scrollback: 10000, cursorBlink: true, theme: { background: "#0b0f14" } });
  s.fit = new FitAddon.FitAddon(); s.term.loadAddon(s.fit); s.term.open(s.el);
  s.buf.forEach(d => s.term.write(d)); s.buf = [];
  s.term.onData(d => { if (s.status === "running") api("POST", `/api/terminal/${s.sid}/input`, { data: d }); });
}
function selectSession(sid) {
  const s = sessions.get(sid); if (!s) return;
  activeSid = sid; attachTerm(s);
  sessions.forEach(x => { if (x.el) x.el.classList.toggle("active", x.sid === sid); x.tab.classList.toggle("active", x.sid === sid); });
  renderInfo(); fitActive();
}
function fitActive() {
  const s = sessions.get(activeSid); if (!s || !s.fit || !$("#tab-terminal").classList.contains("active")) return;
  try { s.fit.fit(); if (s.status === "running") api("POST", `/api/terminal/${s.sid}/resize`, { cols: s.term.cols, rows: s.term.rows }); } catch (e) { /* not visible yet */ }
}
window.addEventListener("resize", () => { clearTimeout(window._ft); window._ft = setTimeout(fitActive, 200); });
function renderInfo() {
  const s = sessions.get(activeSid); if (!s) return;
  const i = s.info;
  const state = s.status === "running" ? "running" : `${s.status} exit=${s.exit_code}`;
  $("#term-info").textContent = `▶ WONBA ${i.kind || "command"} | ${i.shell || ""} | ${i.backend || ""} | pid ${i.pid || "?"} | ${i.cwd || ""}\n$ ${i.command || "(interactive shell)"}\n[${state}]${s.duration ? " " + s.duration.toFixed(2) + "s" : ""}`;
}
function tabClass(s) { s.tab.className = (s.status === "running" ? "running" : s.exit_code === 0 ? "exit-ok" : "exit-bad") + (s.sid === activeSid ? " active" : ""); }
$("#run-btn").onclick = async () => {
  const c = $("#run-cmd").value.trim(); if (!c) return;
  const r = await api("POST", "/api/terminal/run", { command: c, shell: $("#run-shell").value });
  if (!r.ok) addMsg("sys", "تعذر التشغيل: " + r.error); else $("#run-cmd").value = "";
};
$("#run-cmd").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#run-btn").click(); });
$("#shell-btn").onclick = async () => { const r = await api("POST", "/api/terminal/shell", { shell: $("#run-shell").value }); if (!r.ok) addMsg("sys", "تعذر فتح الطرفية: " + r.error); else { ensureSession(r.session_id, r); selectSession(r.session_id); } };
$("#term-kill").onclick = async () => { if (!activeSid) return; const r = await api("POST", `/api/terminal/${activeSid}/kill`); if (r.ok === false) addMsg("sys", "تعذر الإيقاف: " + r.error); };
$("#term-reload").onclick = async () => {
  const s = sessions.get(activeSid); if (!s) return; attachTerm(s);
  const r = await api("GET", `/api/terminal/${activeSid}/output?offset=0`);
  if (r.ok) { s.term.reset(); s.term.write(r.data || ""); } else addMsg("sys", r.error);
};
$("#term-refresh").onclick = loadSessions;
async function loadSessions() {
  const r = await api("GET", "/api/terminal/sessions"); if (!r.ok) return;
  const t = $("#sessions"); t.textContent = "";
  const hdr = t.insertRow(); ["session", "command", "status", "pid"].forEach(h => hdr.appendChild(el("th", "", h)));
  (r.sessions || []).forEach(x => {
    const s = ensureSession(x.session_id, x); if (x.status) { s.status = x.status; s.exit_code = x.exit_code; tabClass(s); }
    const row = t.insertRow(); [x.session_id, x.command || x.kind || "", x.status + (x.exit_code !== undefined && x.exit_code !== null ? ` (${x.exit_code})` : ""), x.pid || ""].forEach(v => row.insertCell().textContent = v);
    row.onclick = () => { openTab("terminal"); selectSession(x.session_id); };
  });
}

/* ---------------- files ---------------- */
let wsPath = "";
async function loadFiles(path) {
  const p = path || $("#files-path").value || wsPath;
  const r = await api("GET", "/api/files?path=" + encodeURIComponent(p || ""));
  const ul = $("#files-list"); ul.textContent = "";
  if (!r.ok) { ul.appendChild(el("li", "muted", r.error)); return; }
  $("#files-path").value = r.path; $("#files-up").dataset.parent = r.parent || "";
  (r.entries || []).forEach(e => { const li = el("li", "", (e.dir ? "📁 " : "📄 ") + e.name); li.dir = "auto"; li.onclick = () => e.dir ? loadFiles(e.path) : viewFile(e.path); ul.appendChild(li); });
}
async function viewFile(path) {
  const r = await api("GET", "/api/files/read?path=" + encodeURIComponent(path));
  $("#file-name").textContent = path;
  show($("#file-view"), r.ok ? (r.binary ? `[ملف ثنائي ${r.size} بايت]` : r.text + (r.truncated ? "\n…[مقتطع]" : "")) : r.error);
}
$("#files-go").onclick = () => loadFiles();
$("#files-up").onclick = () => loadFiles($("#files-up").dataset.parent);
$("#files-ws").onclick = () => loadFiles(wsPath);
function addChange(ev) { const li = el("li", "", `${fmtTime(ev.ts)} ${ev.action || ""} ${ev.path || ""}`); li.dir = "auto"; li.onclick = () => { openTab("files"); viewFile(ev.path); }; $("#changes").prepend(li); }

/* ---------------- monitor / log / tasks ---------------- */
function timeline(text, cls) { const li = el("li", cls || "", text); li.dir = "auto"; $("#timeline").prepend(li); while ($("#timeline").children.length > 300) $("#timeline").lastChild.remove(); }
async function loadTasks() {
  const r = await api("GET", "/api/tasks"); const t = $("#tasks"); t.textContent = ""; if (!r.ok) return;
  (r.tasks || []).forEach(x => {
    const row = t.insertRow(); [x.id, x.goal, x.status, x.verified ? "✓ verified" : ""].forEach(v => { const c = row.insertCell(); c.textContent = v || ""; c.dir = "auto"; });
    if (!["completed", "done"].includes(x.status)) { const b = el("button", "", "استكمال"); b.onclick = () => api("POST", `/api/tasks/${x.id}/resume`); row.insertCell().appendChild(b); }
  });
}
$("#tasks-refresh").onclick = loadTasks; $("#sess-refresh").onclick = loadSessions;
async function loadCommands() {
  const r = await api("GET", "/api/commands?limit=200"); const t = $("#commands"); t.textContent = "";
  if (!r.ok) { t.insertRow().insertCell().textContent = r.error; return; }
  const hdr = t.insertRow(); ["time", "command", "exit", "status", "duration", "backend"].forEach(h => hdr.appendChild(el("th", "", h)));
  (r.commands || []).forEach(c => {
    const row = t.insertRow(); [fmtTime(c.started), c.command, c.exit_code, c.status, c.ended && c.started ? (c.ended - c.started).toFixed(2) + "s" : "", c.backend].forEach(v => { const cell = row.insertCell(); cell.textContent = v === null || v === undefined ? "" : v; cell.dir = "ltr"; });
    row.onclick = () => { openTab("terminal"); ensureSession(c.session_id, { command: c.command, status: c.status, shell: c.shell, cwd: c.cwd, backend: c.backend, pid: c.pid }); selectSession(c.session_id); $("#term-reload").click(); };
  });
}
async function loadAudit() {
  const r = await api("GET", "/api/audit?limit=200"); const ul = $("#audit"); ul.textContent = "";
  (r.records || []).reverse().forEach(a => ul.appendChild(el("li", "", `#${a.seq} ${a.ts} ${a.type} ${a.tool || ""} ${a.summary || a.command || a.text || ""} ${a.status || ""}`)));
}
$("#cmd-refresh").onclick = loadCommands; $("#audit-refresh").onclick = loadAudit;
$("#audit-verify").onclick = async () => { const r = await api("GET", "/api/audit/verify"); $("#verify-result").textContent = r.ok && r.count !== undefined && r.error === undefined ? `✓ السجل سليم (${r.count} سجل)` : `✗ ${r.error || "فشل"}`; };

/* ---------------- skills: each one shows whether it really works, and can be tested, edited and imported ---------------- */
const SK = { tests: {} };
function skBadge(s) {
  const t = SK.tests[s.name];
  if (t) return t.ok ? "✅" : "⚠️";
  if (!s.enabled) return "⚪";
  if (s.error || (s.missing_requirements || []).length) return "⚠️";
  return "🟢";
}
async function loadSkills() {
  const r = await api("GET", "/api/skills"); const ul = $("#skills"); ul.textContent = "";
  if (!r.ok) { ul.appendChild(el("li", "muted", r.error)); return; }
  const list = r.skills || [];
  $("#skills-sum").textContent = `${list.length} مهارة · مفعّلة ${list.filter(s => s.enabled).length}` +
    (Object.keys(SK.tests).length ? ` · نجح اختبارها ${Object.values(SK.tests).filter(t => t.ok).length} من ${Object.keys(SK.tests).length}` : "");
  list.forEach(s => {
    const li = el("li", "skill-row"); li.dir = "auto";
    const head = el("div", "", `${skBadge(s)} ${s.title || s.name}`); head.title = s.name;
    const sub = el("div", "muted small", (s.description || "").slice(0, 140) + (s.has_tools ? " · فيها أدوات" : "") + (s.builtin ? " · مدمجة" : " · مضافة"));
    const acts = el("div", "skill-acts");
    const tg = el("button", "", s.enabled ? "تعطيل" : "تفعيل");
    tg.onclick = async (e) => { e.stopPropagation(); const x = await api("POST", `/api/skills/${encodeURIComponent(s.name)}/${s.enabled ? "disable" : "enable"}`); if (x.ok === false || x.error) addMsg("sys", "المهارة: " + (x.error || "")); delete SK.tests[s.name]; loadSkills(); };
    const ts = el("button", "", "🧪 اختبار");
    ts.onclick = async (e) => { e.stopPropagation(); await skTest(s.name); loadSkills(); skOpen(s); };
    acts.append(tg, ts); li.append(head, sub, acts);
    li.onclick = () => skOpen(s);
    ul.appendChild(li);
  });
}
async function skTest(name) {
  const t = await api("POST", `/api/skills/${encodeURIComponent(name)}/test`, {});
  SK.tests[name] = t; return t;
}
function skChecks(t) {
  const box = el("ul", "list small");
  (t.checks || []).forEach(c => { const li = el("li", "", `${c.ok ? "✅" : "❌"} ${({ "SKILL.md instructions": "التعليمات موجودة", "enabled": "مفعّلة", "requirements": "المتطلبات", "a matching request brings it to the model": "الطلب المناسب يوصلها للذكاء", "its tools are loaded": "أدواتها محمّلة", "real test": "اختبار حقيقي" })[c.check] || c.check}${c.detail ? " — " + c.detail : ""}`); li.dir = "auto"; box.appendChild(li); });
  if (t.error) box.appendChild(el("li", "", "❌ " + t.error));
  return box;
}
async function skOpen(s) {
  const x = await api("GET", `/api/skills/${encodeURIComponent(s.name)}`), v = $("#skill-view");
  v.textContent = "";
  v.appendChild(el("h3", "", `${skBadge(s)} ${s.title || s.name}`));
  if (SK.tests[s.name]) v.appendChild(skChecks(SK.tests[s.name]));
  else { const b = el("button", "", "🧪 اختبرها الحين"); b.onclick = async () => { await skTest(s.name); loadSkills(); skOpen(s); }; v.appendChild(b); }
  if (s.builtin) {
    v.appendChild(el("p", "muted small", "مهارة مدمجة (للقراءة فقط). كلماتها: " + (s.triggers || []).join("، ")));
    const pre = el("pre", "", x.ok ? (x.instructions || "") : x.error); pre.dir = "auto"; v.appendChild(pre);
    return;
  }
  const d = el("input"); d.value = s.description || ""; d.dir = "auto"; d.placeholder = "الوصف";
  const tr = el("input"); tr.value = (s.triggers || []).join("، "); tr.dir = "auto"; tr.placeholder = "كلمات تستدعيها";
  const ins = el("textarea"); ins.rows = 12; ins.dir = "auto"; ins.value = x.ok ? (x.instructions || "") : "";
  const sv = el("button", "primary", "💾 حفظ واختبار");
  sv.onclick = async () => { const r = await api("POST", `/api/skills/${encodeURIComponent(s.name)}/save`, { description: d.value, triggers: tr.value, instructions: ins.value }); if (!r.ok) { addMsg("sys", r.error); return; } await skTest(s.name); await loadSkills(); skOpen({ ...s, description: d.value, triggers: tr.value.split(/[,،]/).map(t => t.trim()).filter(Boolean) }); };
  v.append(d, tr, ins, sv);
}
$("#skills-refresh").onclick = loadSkills;
$("#skills-testall").onclick = async () => {
  const r = await api("GET", "/api/skills");
  $("#skills-sum").textContent = "… أختبر";
  for (const s of (r.skills || []).filter(s => s.enabled)) await skTest(s.name);
  loadSkills();
};
$("#skill-file").onchange = async (e) => {
  for (const f of e.target.files) {
    const buf = new Uint8Array(await f.arrayBuffer()); let bin = ""; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    addMsg("sys", `📥 أستورد ${f.name}…`);
    const r = await api("POST", "/api/skills/import", { filename: f.name, data: btoa(bin) });
    if (r.ok) { if (r.test) SK.tests[r.name] = r.test; addMsg("sys", `✅ انضافت المهارة ${r.name}` + (r.test ? (r.test.ok ? " وتشتغل" : " لكن اختبارها فيه ملاحظات") : "")); }
    else addMsg("sys", "تعذّر الاستيراد: " + (r.error || r._http));
  }
  e.target.value = ""; loadSkills();
};
$("#skill-create").onclick = async () => {
  const name = $("#skill-name").value.trim().toLowerCase();
  const r = await api("POST", "/api/skills", { name, description: $("#skill-desc").value.trim(), triggers: $("#skill-trig").value, instructions: $("#skill-instr").value });
  if (!r.ok) { $("#skill-view").textContent = "تعذّر: " + (r.error || r._http); return; }
  await skTest(name); await loadSkills(); skOpen({ name, title: name, description: $("#skill-desc").value, triggers: $("#skill-trig").value.split(/[,،]/).map(t => t.trim()).filter(Boolean) });
  ["#skill-name", "#skill-desc", "#skill-trig", "#skill-instr"].forEach(i => { $(i).value = ""; });
};

/* ---------------- undo ---------------- */
async function loadUndo() {
  const r = await api("GET", "/api/undo?status=all"); const t = $("#undo-list"); t.textContent = "";
  if (!r.ok) return;
  const hdr = t.insertRow(); ["time", "change", "kind", "status", ""].forEach(h => hdr.appendChild(el("th", "", h)));
  (r.items || []).forEach(u => {
    const row = t.insertRow(); [fmtTime(u.ts), u.description, u.kind, u.status + (u.result ? " — " + u.result : "")].forEach(v => { const c = row.insertCell(); c.textContent = v || ""; c.dir = "auto"; });
    const c = row.insertCell();
    if (u.status === "available") {
      const b = el("button", "", "تراجع"); c.appendChild(b);
      b.onclick = async () => { const x = await api("POST", `/api/undo/${u.id}`, {}); if (!x.ok) { if (confirm("تعذر التراجع: " + (x.error || x.message) + "\nفرض التراجع؟")) await api("POST", `/api/undo/${u.id}`, { force: true }); } loadUndo(); };
    }
  });
}
$("#undo-refresh").onclick = loadUndo;

/* ---------------- settings & system ---------------- */
async function loadSettings() {
  const st = await api("GET", "/api/status"); if (!st.ok) return;
  $("#cfg-url").value = st.llm.base_url || ""; $("#cfg-model").value = st.llm.model || ""; $("#cfg-offline").checked = !!st.offline;
  $("#cfg-key").placeholder = st.llm.has_key ? "(محفوظ — اتركه فارغاً لعدم التغيير)" : "(لا يوجد مفتاح)";
}
$("#cfg-save").onclick = async () => {
  const llm = { base_url: $("#cfg-url").value.trim(), model: $("#cfg-model").value.trim() };
  if ($("#cfg-key").value) llm.api_key = $("#cfg-key").value;
  show($("#cfg-out"), await api("POST", "/api/config", { llm })); $("#cfg-key").value = ""; refreshStatus();
};
$("#cfg-test").onclick = async () => {
  const r = await api("GET", "/api/models"); show($("#cfg-out"), r);
  const dl = $("#model-list"); dl.textContent = "";
  (r.models || []).forEach(m => { const o = el("option"); o.value = typeof m === "string" ? m : (m.name || m.id || m.model); dl.appendChild(o); });
};
$("#cfg-offline").onchange = async () => { show($("#cfg-out"), await api("POST", "/api/config", { offline: $("#cfg-offline").checked })); refreshStatus(); };
$("#btn-doctor").onclick = async () => show($("#sys-out"), await api("GET", "/api/doctor"));
$("#btn-health").onclick = async () => show($("#sys-out"), await api("GET", "/api/twin/health"));
$("#btn-inventory").onclick = async () => show($("#sys-out"), await api("GET", "/api/twin/inventory"));
$("#btn-snapshot").onclick = async () => show($("#sys-out"), await api("POST", "/api/twin/snapshot", {}));
$("#btn-tools").onclick = async () => { const r = await api("GET", "/api/tools"); show($("#sys-out"), r.ok ? r.tools.map(t => `${t.group}/${t.name}${t.network ? " [net]" : ""} — ${t.description}`).join("\n") : r); };

/* ---------------- stop / status ---------------- */
$("#btn-stop").onclick = async () => { const r = await api("POST", "/api/stop"); if (!r.ok) addMsg("sys", "فشل الإيقاف: " + r.error); refreshStatus(); };
$("#btn-resume").onclick = async () => { await api("POST", "/api/resume"); refreshStatus(); };
function setStopped(on) { $("#stopped-badge").classList.toggle("hidden", !on); $("#btn-resume").classList.toggle("hidden", !on); document.body.classList.toggle("is-stopped", on); }
async function refreshStatus() {
  const st = await api("GET", "/api/status");
  const c = $("#conn");
  if (!st.ok) { c.textContent = st._http === 401 ? "رمز الدخول غير صالح" : "غير متصل"; c.className = "badge danger"; return null; }
  c.textContent = "متصل"; c.className = "badge ok";
  $("#model-badge").textContent = st.llm.model ? "النموذج: " + st.llm.model : "لا يوجد نموذج محدد";
  $("#offline-badge").classList.toggle("hidden", !st.offline); setStopped(st.stopped);
  if (!wsPath) { wsPath = st.workspace; $("#files-path").value = wsPath; }
  return st;
}

/* ---------------- the brain: WONBA's real tools and skills as a 3D network that lights up when they run ---------------- */
const BR = { nodes: [], byId: new Map(), links: [], rotY: 0, rotX: -0.25, zoom: 1, drag: null, pulses: [], hover: null, loaded: false, t0: performance.now() };
const BR_COLOR = { files: "#60a5fa", desktop: "#f472b6", browser: "#34d399", dev: "#fbbf24", system: "#a78bfa", skills: "#f97316",
  exec: "#22d3ee", project: "#e879f9", mcp: "#94a3b8", memory: "#facc15", control: "#f87171", core: "#c4b5fd", twin: "#2dd4bf" };
function brainLayout(data) {
  const groups = data.nodes.filter(n => n.kind === "group");
  const golden = Math.PI * (3 - Math.sqrt(5));
  BR.nodes = []; BR.byId = new Map();
  const add = (n, x, y, z) => { const o = { ...n, x, y, z, glow: 0 }; BR.nodes.push(o); BR.byId.set(n.id, o); return o; };
  add(data.nodes[0], 0, 0, 0);
  groups.forEach((g, i) => {                                // groups on a sphere around the core
    const yv = 1 - (i / Math.max(1, groups.length - 1)) * 2, r = Math.sqrt(1 - yv * yv), th = golden * i;
    const R = 170; const gx = Math.cos(th) * r * R, gy = yv * R * 0.8, gz = Math.sin(th) * r * R;
    add(g, gx, gy, gz);
    const kids = data.nodes.filter(n => n.kind !== "group" && n.kind !== "core" && n.group === g.group);
    kids.forEach((k, j) => {                                 // each group's tools and skills cluster around it
      const a = golden * (j + 1) * 7.3, s = 34 + 10 * Math.sqrt(j + 1), yy = ((j % 7) - 3) * 9;
      add(k, gx * 1.35 + Math.cos(a) * s, gy * 1.25 + yy + Math.sin(a) * s * 0.35, gz * 1.35 + Math.sin(a) * s);
    });
  });
  BR.links = data.links.map(([a, b2]) => [BR.byId.get(a), BR.byId.get(b2)]).filter(l => l[0] && l[1]);
  const s = data.stats;
  $("#brain-stats").innerHTML = `<b>${s.tools}</b> أداة حقيقية · <b>${s.groups}</b> مجموعة · <b>${s.skills}</b> مهارة<br><b>${s.memories}</b> ذكرى · <b>${s.tasks}</b> مهمة · <b>${s.actions}</b> إجراء نُفّذ فعلاً`;
  BR.loaded = true;
}
async function loadBrain() { const r = await api("GET", "/api/brain"); if (r.ok) brainLayout(r); }
function brainProject(n, w, h) {
  const cy = Math.cos(BR.rotY), sy = Math.sin(BR.rotY), cx = Math.cos(BR.rotX), sx = Math.sin(BR.rotX);
  const x1 = n.x * cy - n.z * sy, z1 = n.x * sy + n.z * cy;
  const y1 = n.y * cx - z1 * sx, z2 = n.y * sx + z1 * cx;
  const f = 620 / (620 + z2) * BR.zoom * Math.min(w, h) / 620;
  return { x: w / 2 + x1 * f, y: h / 2 + y1 * f, s: f, z: z2 };
}
function brainFire(toolName, ok) {
  const t = BR.byId.get("t:" + toolName); if (!t) return;
  const g = BR.byId.get("g:" + t.group), c = BR.byId.get("core");
  t.glow = 1; if (g) g.glow = Math.max(g.glow, 0.8); if (c) c.glow = Math.max(c.glow, 0.6);
  if (g && c) BR.pulses.push({ path: [c, g, t], start: performance.now(), ok });
  t.uses = (t.uses || 0) + 1;
  liveItem("#brain-activity", `${new Date().toLocaleTimeString()} ⚡ ${toolName}`, "", 12);
}
function brainDraw() {
  const cv = $("#brain");
  if (!cv || !$("#tab-brain").classList.contains("active")) { requestAnimationFrame(brainDraw); return; }
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  if (!BR.drag) BR.rotY += 0.0022;
  const now = performance.now();
  const P = new Map(BR.nodes.map(n => [n, brainProject(n, w, h)]));
  ctx.lineWidth = 1;
  for (const [a, b2] of BR.links) {                          // synapses
    const p = P.get(a), q = P.get(b2); const glow = Math.max(a.glow, b2.glow);
    ctx.strokeStyle = glow > 0.05 ? `rgba(196,181,253,${0.25 + glow * 0.7})` : (a.kind === "core" ? "rgba(167,139,250,0.28)" : "rgba(96,165,250,0.12)");
    ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
  }
  BR.pulses = BR.pulses.filter(pl => now - pl.start < 1400);  // signals travelling core → group → tool
  for (const pl of BR.pulses) {
    const k = (now - pl.start) / 1400, seg = k < 0.5 ? 0 : 1, u = (k % 0.5) * 2;
    const p = P.get(pl.path[seg]), q = P.get(pl.path[seg + 1]);
    const x = p.x + (q.x - p.x) * u, y = p.y + (q.y - p.y) * u;
    const gr = ctx.createRadialGradient(x, y, 0, x, y, 12); gr.addColorStop(0, pl.ok === false ? "#f87171" : "#fff"); gr.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(x, y, 12, 0, 7); ctx.fill();
  }
  const order = [...BR.nodes].sort((a, b2) => P.get(b2).z - P.get(a).z);
  BR.hover = null;
  for (const n of order) {                                    // neurons, far ones first
    const p = P.get(n); const col = BR_COLOR[n.group] || BR_COLOR.core;
    const base = n.kind === "core" ? 16 : n.kind === "group" ? 8 + Math.min(6, Math.log2(1 + (n.tools || 0))) : 2.2 + Math.min(4, Math.log2(1 + (n.uses || 0)));
    const r = base * p.s * (1 + n.glow * 0.9);
    if (n.glow > 0.02 || n.kind !== "tool") {
      const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 3.2); g.addColorStop(0, col + "cc"); g.addColorStop(1, col + "00");
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(p.x, p.y, r * 3.2, 0, 7); ctx.fill();
    }
    ctx.fillStyle = n.kind === "skill" && !n.ready ? "#64748b" : col; ctx.globalAlpha = Math.max(0.35, Math.min(1, 0.55 + p.s * 0.5));
    ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(1.2, r), 0, 7); ctx.fill(); ctx.globalAlpha = 1;
    if (n.kind !== "tool") { ctx.fillStyle = "#e6edf3"; ctx.font = `${n.kind === "core" ? 15 : 12}px system-ui`; ctx.textAlign = "center"; ctx.fillText(n.label, p.x, p.y - r - 6); }
    if (BR.mouse && Math.hypot(BR.mouse.x - p.x, BR.mouse.y - p.y) < Math.max(6, r + 3)) BR.hover = n;
    n.glow *= 0.965;
  }
  const hv = BR.hover;
  $("#brain-hover").textContent = hv ? `${hv.kind === "tool" ? "🔧" : hv.kind === "skill" ? "🧩" : "🧠"} ${hv.label}${hv.kind === "tool" ? " — نُفّذت " + (hv.uses || 0) + " مرة" : ""}${hv.desc ? "\n" + hv.desc : ""}` : "";
  requestAnimationFrame(brainDraw);
}
(function brainInput() {
  const cv = $("#brain"); if (!cv) return;
  cv.addEventListener("mousedown", e => { BR.drag = { x: e.clientX, y: e.clientY, ry: BR.rotY, rx: BR.rotX }; });
  window.addEventListener("mouseup", () => { BR.drag = null; });
  cv.addEventListener("mousemove", e => {
    const r = cv.getBoundingClientRect(); BR.mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
    if (BR.drag) { BR.rotY = BR.drag.ry + (e.clientX - BR.drag.x) * 0.008; BR.rotX = Math.max(-1.2, Math.min(1.2, BR.drag.rx + (e.clientY - BR.drag.y) * 0.006)); }
  });
  cv.addEventListener("wheel", e => { e.preventDefault(); BR.zoom = Math.max(0.5, Math.min(2.6, BR.zoom * (e.deltaY < 0 ? 1.1 : 0.9))); }, { passive: false });
})();
requestAnimationFrame(brainDraw);

/* ---------------- live computer dashboard ---------------- */
const INPUT_TOOLS = /^(mouse_|keyboard_|key_press|ui_click|ui_set_text|window_|browser_|app_launch|app_open|app_close)/;
const LIVE = { steps: 0, done: 0, pending: new Map() };
function liveItem(id, text, cls, max = 60) {
  const ul = $(id); if (!ul) return; const li = el("li", cls || "", text); li.dir = "auto"; ul.prepend(li);
  while (ul.children.length > max) ul.lastChild.remove();
}
function liveApprovals() {
  const ul = $("#live-approvals"); ul.replaceChildren(...[...LIVE.pending.values()].map(r => { const li = el("li", "", `${r.tool}: ${r.summary || ""}`); li.dir = "auto"; return li; }));
  $("#live-apcount").textContent = LIVE.pending.size; $("#live-apcount").classList.toggle("hidden", !LIVE.pending.size);
}
function liveEvent(ev) {
  const t = fmtTime(ev.ts);
  if (ev.type === "tool_start" && BR.loaded) brainFire(ev.tool, true);
  if (ev.type === "tool_end" && BR.loaded && !ev.ok) brainFire(ev.tool, false);
  if (ev.type === "tool_start") {
    LIVE.steps += 1; $("#live-step").textContent = `${t} ▶ ${ev.tool}: ${ev.summary || ""}`;
    $("#live-prog").style.width = Math.min(95, LIVE.steps * 8) + "%";
    liveItem("#live-timeline", `${t} ▶ ${ev.tool}: ${ev.summary || ""}`);
    if (INPUT_TOOLS.test(ev.tool)) liveItem("#live-input", `${t} ${ev.tool}: ${ev.summary || ""}`);
  } else if (ev.type === "tool_end") {
    liveItem("#live-timeline", `${t} ${ev.ok ? "✓" : "✗"} ${ev.tool} (${ev.duration}s)`, ev.ok ? "" : "muted");
    if (!ev.ok) liveItem("#live-errors", `${t} ${ev.tool}: ${ev.error || ev.status}`);
  } else if (ev.type === "approval_request") { LIVE.pending.set(ev.request.id, ev.request); liveApprovals(); }
  else if (ev.type === "approval_resolved") { LIVE.pending.delete(ev.request_id); liveApprovals(); }
  else if (ev.type === "task_status") {
    $("#live-task").textContent = `${(ev.goal || ev.task_id || "").slice(0, 120)} — ${STATUS_AR[ev.status] || ev.status}`;
    if (ev.status === "running" || ev.status === "queued") { LIVE.steps = 0; $("#live-prog").style.width = "3%"; }
    if (["completed", "failed", "stopped", "denied", "blocked", "unverified", "incomplete"].includes(ev.status)) {
      $("#live-prog").style.width = "100%";
      liveItem(ev.status === "completed" ? "#live-done" : "#live-errors", `${t} ${(ev.goal || ev.task_id || "").slice(0, 80)} — ${STATUS_AR[ev.status] || ev.status}`);
    }
  } else if (ev.type === "stopped") liveItem("#live-errors", `${t} ⏹ ${ev.reason || "إيقاف طارئ"}`);
}
let liveTimer = null, liveBusy = false;
async function liveTick() {
  clearTimeout(liveTimer);
  const on = $("#tab-live").classList.contains("active") && $("#live-on").checked;
  if (on && !liveBusy) {
    liveBusy = true;
    try {
      const r = await fetch("/api/live/screen?ts=" + Date.now(), { headers: { "X-WONBA-Token": TOKEN } });
      if (r.ok) { const u = URL.createObjectURL(await r.blob()); const img = $("#live-img"); const old = img.src; img.src = u; if (old.startsWith("blob:")) URL.revokeObjectURL(old); $("#live-none").classList.add("hidden"); img.classList.remove("hidden"); }
      else { const j = await r.json().catch(() => ({})); $("#live-none").textContent = "لا يمكن عرض الشاشة: " + (j.error || r.status); $("#live-none").classList.remove("hidden"); $("#live-img").classList.add("hidden"); }
      const s = await api("GET", "/api/live/state");
      if (s.ok) {
        const fg = s.foreground || {}; $("#live-app").textContent = fg.title ? `${fg.title}${fg.process ? " — " + fg.process : ""}` : (fg.error || "—");
        $("#live-mouse").textContent = s.mouse ? `الماوس: ${s.mouse.x}, ${s.mouse.y}` : "";
        $("#live-meta").textContent = new Date().toLocaleTimeString() + (s.stopped ? " — ⏹ متوقف" : "");
        $("#live-bwrap").classList.toggle("hidden", !(s.browser && s.browser.open));
        if (s.browser && s.browser.open) {
          $("#live-burl").textContent = s.browser.url || "";
          const rb = await fetch("/api/live/browser?ts=" + Date.now(), { headers: { "X-WONBA-Token": TOKEN } });
          if (rb.ok) { const u = URL.createObjectURL(await rb.blob()); const im = $("#live-bimg"); const old = im.src; im.src = u; if (old.startsWith("blob:")) URL.revokeObjectURL(old); }
        }
      }
    } catch (e) { /* the engine restarted: try again next tick */ }
    liveBusy = false;
  }
  liveTimer = setTimeout(liveTick, on ? 1500 : 3000);
}

/* ---------------- events ---------------- */
function handle(ev) {
  if (ev.task_id && SPACE.tasks[ev.task_id]) spaceEvent(SPACE.tasks[ev.task_id], ev);
  liveEvent(ev);
  switch (ev.type) {
    case "user_message": addMsg("user", ev.text); window.WV && WV.note(ev.text); break;
    case "assistant_delta": {
      let m = deltas.get(ev.task_id); if (!m) { m = addMsg("", ""); deltas.set(ev.task_id, m); }
      m._raw = (m._raw || "") + (ev.text || "");                // progressive: redraw the growing answer a few times a second
      if (!m._tick) m._tick = setTimeout(() => { m._tick = 0; if (deltas.get(ev.task_id) === m) { m.innerHTML = window.WV ? window.WV.render(m._raw, { codeActions: mdActs, streaming: true }) : ""; if (!window.WV) m.textContent = m._raw; messages.scrollTop = messages.scrollHeight; } }, 120);
      break; }
    case "assistant_message": {
      const m = deltas.get(ev.task_id); if (m) { clearTimeout(m._tick); m._tick = 0; m.innerHTML = mdToHtml(ev.text); deltas.delete(ev.task_id); if (ev.final) m.classList.add("final"); }
      else addMsg(ev.final ? "final" : "", ev.text); break; }
    case "tool_start": {
      const m = el("div", "msg tool", `🔧 ${ev.tool} — ${ev.summary || ""} `); m.dir = "auto"; m.appendChild(riskBadges(ev.risk && ev.risk.categories));
      messages.appendChild(m); toolCards.set(ev.call_id, m); messages.scrollTop = messages.scrollHeight; timeline(`${fmtTime(ev.ts)} ▶ ${ev.tool}: ${ev.summary || ""}`); break; }
    case "tool_end": {
      window.WV && WV.note(ev.preview || ""); const m = toolCards.get(ev.call_id); const txt = `${ev.ok ? "✓" : "✗"} ${ev.tool} (${ev.status}, ${ev.duration}s)${ev.error ? " — " + ev.error : ""}`;
      if (m) { m.classList.add(ev.ok ? "ok" : "err"); const d = el("details"); d.appendChild(el("summary", "", txt)); d.appendChild(el("pre", "small", ev.preview || "")); m.appendChild(d); }
      timeline(`${fmtTime(ev.ts)} ${txt}`, ev.ok ? "" : "muted"); break; }
    case "approval_request": renderApproval(ev.request); addMsg("sys", `⚠ بانتظار موافقتك: ${ev.request.summary}`); break;
    case "approval_resolved": resolveApproval(ev.request_id, ev.status); addMsg("sys", `قرار الموافقة: ${ev.status} (${ev.by})`); break;
    case "task_status": $("#task-now").textContent = `${ev.task_id}: ${ev.status}${ev.verified ? " ✓ تم التحقق" : ev.verified === false ? " (غير متحقق)" : ""}`; if (ev.status !== "needs_model" && ev.status !== "running" && ev.status !== "queued") addMsg("sys", `المهمة: ${STATUS_AR[ev.status] || ev.status}${ev.verified ? " ✓ متحقق منها" : ""}`); if (ev.status === "needs_model") { setupForced = true; loadSetup(); } break;
    case "model_fallback": if (ev.note) addMsg("sys", ev.note); break;
    case "task_step": { const li = el("li", "", `${ev.title || ev.step} — ${ev.status}${ev.detail ? ": " + ev.detail : ""}`); li.dir = "auto"; $("#steps").appendChild(li); break; }
    case "direct_result": { window.WV && WV.note(JSON.stringify(ev.result || "").slice(0, 6000)); const m = addMsg("tool", ""); m.appendChild(el("pre", "small", JSON.stringify(ev.result, null, 2).slice(0, 6000))); break; }
    case "chat_image": showPicture(ev); break;
    case "computer_step": if (CU.run && ev.run_id === CU.run.id) { cuStep(ev.step); CU.run.steps = ev.step.n; cuShowRun(CU.run); } break;
    case "computer_run": if (!CU.run || ev.run.id === CU.run.id) cuShowRun(ev.run); if (["done", "done_unverified", "failed", "blocked"].includes(ev.run.status)) addMsg("sys", `🖥️ التحكم بالشاشة: ${CU_STATUS[ev.run.status] || ev.run.status} — ${ev.run.result || ""}`); break;
    case "ui_command_result": if (!ev.result.ok) addMsg("sys", `الأمر لم يُنفَّذ: ${ev.command} — ${ev.result.error || ev.result.status}`); break;
    case "term_start": { const s = ensureSession(ev.session_id, ev); s.status = "running"; tabClass(s); if ($("#follow").checked || !activeSid) selectSession(ev.session_id); timeline(`${fmtTime(ev.ts)} $ ${ev.command || ev.kind}`); break; }
    case "term_output": { const s = ensureSession(ev.session_id); if (s.term) s.term.write(ev.data); else s.buf.push(ev.data); break; }
    case "term_exit": { const s = ensureSession(ev.session_id); s.status = ev.status || "exited"; s.exit_code = ev.exit_code; s.duration = ev.duration; tabClass(s); if (s.sid === activeSid) renderInfo(); break; }
    case "file_changed": addChange(ev); break;
    case "download_progress": { const pct = ev.total ? Math.round(100 * ev.done / ev.total) : null; $("#downloads").textContent = `${ev.url}: ${pct === null ? ev.done + " B" : pct + "%"}`; break; }
    case "stopped": setStopped(true); addMsg("sys", "⏹ تم الإيقاف الطارئ: " + (ev.reason || "")); apprCards.forEach((c, id) => resolveApproval(id)); break;
    case "resumed": setStopped(false); addMsg("sys", "▶ تم الاستئناف"); break;
    case "offline_changed": $("#offline-badge").classList.toggle("hidden", !ev.offline); break;
    case "undo_applied": addMsg("sys", `↶ تراجع: ${ev.ok ? "تم" : "فشل"} — ${ev.message}`); break;
    default: break;
  }
}
let es = null;
function connect(since) {
  es = new EventSource(`/api/events?since=${since}&token=${encodeURIComponent(TOKEN)}`);
  es.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.error(e); } };
  es.onerror = () => { $("#conn").textContent = "إعادة الاتصال…"; $("#conn").className = "badge warn"; };
  es.onopen = () => { $("#conn").textContent = "متصل"; $("#conn").className = "badge ok"; };
}
/* ---------------- first run: a working model in one click ---------------- */
const STEP = { runtime: "تحميل المحرك…", model: "تحميل النموذج…", start: "تشغيل النموذج…" };
const STATUS_AR = { completed: "اكتملت", failed: "تعذّرت", stopped: "أُوقفت", denied: "رُفضت", blocked: "ممنوعة", unverified: "انتهت بدون تحقق", incomplete: "لم تكتمل" };
let setupTimer = null, setupForced = false;
function setSt(id, text, cls) { const e = $(id); e.textContent = text; e.className = "st" + (cls ? " " + cls : ""); }
async function loadSetup() {
  clearTimeout(setupTimer);
  const r = await api("GET", "/api/setup");
  if (!r.ok) { setupTimer = setTimeout(loadSetup, 5000); return; }
  const j = r.job || {}, running = j.state === "running";
  $("#setup").classList.toggle("hidden", !!r.ready && !running && !setupForced);
  const c = r.cloud || {};
  if (c.account) { setSt("#acct-st", `✅ مسجّل باسم ${c.account}${c.unlimited ? " — حساب المالك، بدون حد" : ""}`, "ok"); $("#acct-in").classList.add("hidden"); $("#acct-out").classList.remove("hidden"); }
  else { $("#acct-in").classList.remove("hidden"); $("#acct-out").classList.add("hidden"); if (!$("#acct-st").textContent) setSt("#acct-st", "بدون تسجيل: حد الزوار اليومي.", ""); }
  if (c.connected) setSt("#cloud-st", "✅ متصل بخوادم WONBA", "ok");
  else if (r.cloud_trying) setSt("#cloud-st", "… أبحث عن الخادم");
  else setSt("#cloud-st", c.server ? "الخادم لا يرد الآن" : "الخادم غير متاح بعد", "bad");
  const l = r.local || {}, ct = l.catalog || {};
  const pair = (l.recommended_pair || [l.recommended]).filter((t) => ct[t]);
  if (pair.length) $("#local-desc").textContent = `يشتغل بدون إنترنت بعد التحميل. المناسب لجهازك (${l.ram_gb} GB ذاكرة): ` +
    pair.map((t, i) => `«${ct[t].label}» (${ct[t].size_gb} GB) لمستوى ${i ? "قوي" : "ماكس"}`).join(" و");
  const p = l.progress || {}, pct = p.total ? Math.min(100, Math.round(p.done * 100 / p.total)) : 0;
  $("#local-bar").classList.toggle("hidden", !running);
  $("#local-bar > div").style.width = (j.step === "start" ? 100 : pct || 5) + "%";
  $("#btn-local").disabled = running;
  if (running) setSt("#local-st", (STEP[j.step] || "…") + (pct && j.step !== "start" ? ` ${pct}% (${Math.round(p.done / 1048576)} من ${Math.round(p.total / 1048576)} MB)` : "") + (pct ? "" : " — إن لم يبدأ التحميل فهناك طلب موافقة ينتظرك (لوحة «بانتظار موافقتك»)"));
  else if (j.state === "failed") setSt("#local-st", "تعذّر: " + j.error, "bad");
  else if ((l.installed || []).length) setSt("#local-st", "✅ النموذج المجاني جاهز على جهازك", "ok");
  else setSt("#local-st", "");
  if (r.ready) loadLevels().catch(() => {});
  setupTimer = setTimeout(loadSetup, running || r.cloud_trying ? 1500 : r.ready ? 20000 : 4000);
}
$("#btn-link").onclick = async () => {        // the website drives this app with this link (it stays on this computer)
  const link = location.origin + "/?token=" + encodeURIComponent(TOKEN);
  // one click: the site opens already linked (the link travels after "#", so it never leaves this computer's browser)
  window.open("https://s11901963-spec.github.io/wonba/app.html#engine=" + encodeURIComponent(link), "_blank", "noopener");
  addMsg("sys", "🌐 فتحت موقع WONBA مربوطاً بجهازك: السوالف السريعة والصور وPDF والقوالب ونشر المواقع من الموقع، والأوامر على جهازك تنفّذ هنا مع موافقتك.");
  return;
  try { await navigator.clipboard.writeText(link); addMsg("sys", "✓ نسخت رابط الربط. افتح موقع WONBA، واضغط «🔌 ربط بجهازي»، والصقه هناك. لا تعطه لأحد: من معه الرابط يتحكم بجهازك."); }
  catch { addMsg("sys", "انسخ هذا الرابط والصقه في موقع WONBA عند «🔌 ربط بجهازي» (لا تعطه لأحد):\n" + link); }
};
$("#btn-model").onclick = () => { setupForced = !setupForced; $("#setup").classList.toggle("hidden", !setupForced); if (setupForced) loadSetup(); };
$("#btn-cloud").onclick = async () => {
  setSt("#cloud-st", "… جارِ الاتصال");
  const r = await api("POST", "/api/setup/cloud", {});
  setSt("#cloud-st", r.ok ? "✅ متصل بخوادم WONBA" : (r.error || "تعذّر الاتصال"), r.ok ? "ok" : "bad");
  if (r.ok) { setupForced = false; loadSetup(); }
};
$("#btn-acct").onclick = async () => {
  setSt("#acct-st", "… جارِ تسجيل الدخول");
  const r = await api("POST", "/api/setup/cloud-login", { email: $("#acct-email").value.trim(), password: $("#acct-pass").value });
  $("#acct-pass").value = "";
  setSt("#acct-st", r.ok ? `✅ مسجّل باسم ${r.account}${r.unlimited ? " — حساب المالك، بدون حد" : ""}` : (r.error || "تعذّر تسجيل الدخول"), r.ok ? "ok" : "bad");
  if (r.ok) loadSetup();
};
$("#btn-acct-out").onclick = async () => { await api("POST", "/api/setup/cloud-logout", {}); setSt("#acct-st", "سجّلت الخروج: حد الزوار اليومي.", ""); loadSetup(); };
$("#btn-local").onclick = async () => {
  const r = await api("POST", "/api/setup/local", {});
  if (!r.ok) setSt("#local-st", r.error || "تعذّر البدء", "bad");
  loadSetup();
};
$("#btn-free").onclick = async () => {
  setSt("#keys-st", "… أجرّب المزود المجاني بطلب حقيقي");
  const r = await api("POST", "/api/setup/free", {});
  setSt("#keys-st", r.ok ? "✅ انربط مزود مجاني بدون مفتاح (نموذج GPT-OSS 20B). تنبيه: رسائلك تذهب إلى خدمته." : "❌ " + (r.error || "تعذّر الربط"), r.ok ? "ok" : "bad");
  if (r.ok) { setupForced = false; loadSetup(); }
};
$("#btn-keys").onclick = async () => {
  const key = $("#key-any").value.trim();
  if (!key) return setSt("#keys-st", "الصق المفتاح أولاً", "bad");
  setSt("#keys-st", "… أجرّب المفتاح بطلب حقيقي لكل نموذج");
  const r = await api("POST", "/api/setup/keys", { key, provider: $("#key-provider").value });
  $("#key-any").value = "";
  const ok = (r.tested || []).filter((t) => t.ok).length, bad = (r.tested || []).filter((t) => !t.ok);
  if (r.ok) {
    setSt("#keys-st", `✅ ${r.label}: اشتغل ${ok} من ${(r.tested || []).length} نماذج وانربطت بالمستويات` +
      (bad.length ? ` — ما اشتغل: ${bad.map((t) => t.model).join("، ")}` : ""), "ok");
    setupForced = false; loadSetup();
  } else {
    setSt("#keys-st", `❌ ${r.label ? r.label + ": " : ""}${r.error || "تعذّر الربط"}` +
      (bad.length ? ` (${bad.map((t) => t.model + " ← " + (t.error || "").slice(0, 80)).join(" | ")})` : ""), "bad");
  }
};

(async function init() {
  liveTick();
  loadLevels().catch(() => {});
  loadSetup().catch(() => {});
  const st = await refreshStatus();
  if (!st) { addMsg("sys", "تعذر الاتصال. افتح الرابط الذي طبعه الأمر wonba serve (يتضمن رمز الدخول)."); return; }
  const ap = await api("GET", "/api/approvals"); (ap.pending || []).forEach(renderApproval);
  connect(Math.max(0, st.seq - 3000));
  loadSessions();
  setInterval(refreshStatus, 5000);
  document.body.dataset.ready = "1";
})();

// WONBA's own browser from a panel: the same browser_* tools, risk checks and approvals as the assistant
(() => {
  const st = $("#wb-status"), els = $("#wb-els");
  if (!st) return;
  const tool = async (name, args) => { const j = await api("POST", "/api/tool", { name, args: args || {} }); if (j.ok === false) throw new Error(j.error || j.status); return j.data || {}; };
  function show(d) {
    if (!d || !d.url) return;
    st.textContent = (d.title || "") + " — " + d.url; $("#wb-text").textContent = (d.text || "").slice(0, 3000); els.replaceChildren();
    for (const e of (d.elements || []).slice(0, 60)) {
      const row = document.createElement("div"); row.className = "toolbar";
      const t = document.createElement("span"); t.className = "small"; t.textContent = `#${e.ref} ${String(e.text || e.name || e.placeholder || e.tag || "").slice(0, 60)}`; row.append(t);
      if (/input|textarea/i.test(e.tag || "") && !/password/i.test(e.type || "")) {
        const i = document.createElement("input"); i.placeholder = "اكتب"; const b = document.createElement("button"); b.textContent = "كتابة";
        b.onclick = () => run(() => tool("browser_type", { ref: e.ref, text: i.value })); row.append(i, b);
      } else { const b = document.createElement("button"); b.textContent = "اضغط"; b.onclick = () => run(() => tool("browser_click", { ref: e.ref })); row.append(b); }
      els.append(row);
    }
  }
  async function run(f) { st.textContent = "… ينفّذ (قد يطلب موافقتك)"; try { show(await f()); } catch (e) { st.textContent = "✗ " + e.message; } }
  $("#wb-go").onclick = () => { const u = $("#wb-url").value.trim(); if (u) run(() => tool("browser_open", { url: /^https?:\/\//.test(u) ? u : "https://" + u })); };
  $("#wb-read").onclick = () => run(() => tool("browser_read"));
  $("#wb-back").onclick = () => run(() => tool("browser_back"));
  $("#wb-close").onclick = async () => { try { await tool("browser_close"); st.textContent = "أُغلق المتصفح"; els.replaceChildren(); } catch (e) { st.textContent = "✗ " + e.message; } };
})();

/* ---------------- memory tab: System 1 interface + System 6 background activity panel ---------------- */
const MEM_LABEL = {
  user_profile: "الملف الشخصي", communication_preferences: "تفضيلات التواصل", technical_knowledge: "معرفة تقنية",
  project_memory: "ذاكرة المشروع", long_term_goals: "أهداف طويلة المدى", tool_skill_preferences: "أدوات ومهارات",
  previous_solutions: "حلول سابقة", temporary_working_context: "سياق عمل مؤقت",
};
const JOB_TYPE_AR = { idle_conversation_analysis: "تحليل المحادثة الخاملة" };
const JOB_STATUS_AR = { queued: "بالانتظار", running: "يعمل الآن", done: "اكتمل", failed: "تعذّر", cancelled: "أُلغي" };
async function loadMemory() {
  const r = await api("GET", "/api/memory/items");
  if (r.ok) {
    $("#mem-toggle").checked = !!r.auto_collect;
    renderMemItems(r.items || []);
  }
  const act = await api("GET", "/api/memory/activity");
  if (act.ok) renderMemActivity(act.activity || []);
}
function renderMemItems(items) {
  const ul = $("#mem-list"); ul.replaceChildren();
  if (!items.length) { ul.append(el("li", "muted", "لا شيء محفوظ بعد.")); return; }
  for (const it of items) {
    const li = el("li");
    const head = el("div", "small");
    head.textContent = `${it.pinned ? "📌 " : ""}[${MEM_LABEL[it.category] || it.category}]` +
      (it.project ? ` · ${it.project}` : "") + ` · ${it.status === "confirmed" ? "مؤكد" : "استنتاج"}` +
      ` · ${it.persistence === "temporary" ? "مؤقت" : "طويل المدى"} · ${fmtTime(it.last_updated)}`;
    const body = el("div", null, it.content); body.dir = "auto";
    const row = el("div", "toolbar");
    const pin = el("button", null, it.pinned ? "إلغاء التثبيت" : "تثبيت");
    pin.onclick = async () => { await api("POST", `/api/memory/items/${it.id}/pin`, { pinned: !it.pinned }); loadMemory(); };
    const del = el("button", null, "حذف");
    del.onclick = async () => { if (confirm("حذف هذه الذكرى نهائياً؟")) { await api("POST", `/api/memory/items/${it.id}/delete`, {}); loadMemory(); } };
    row.append(pin, del);
    li.append(head, body, row);
    ul.append(li);
  }
}
function renderMemActivity(rows) {
  const ul = $("#mem-activity"); ul.replaceChildren();
  if (!rows.length) { ul.append(el("li", "muted", "لا نشاط حديث.")); return; }
  for (const r of rows) {
    const line = r.kind === "job" ? `${fmtTime(r.finished || r.created)} — ${JOB_TYPE_AR[r.type] || r.type} (${JOB_STATUS_AR[r.status] || r.status})${r.error ? " — " + r.error : ""}` : JSON.stringify(r);
    ul.append(el("li", "small", line));
  }
}
if ($("#mem-toggle")) $("#mem-toggle").onchange = async (e) => { await api("POST", "/api/memory/toggle", { enabled: e.target.checked }); };
if ($("#mem-refresh")) $("#mem-refresh").onclick = loadMemory;
