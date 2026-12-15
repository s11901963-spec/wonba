{
const $ = s => document.querySelector(s);
const el = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
const S = { desk: null, sample: null, full: false, win: false, home: "", ws: "", cwd: "", procs: new Set(), ptys: new Set(), workers: new Set(),
abort: null, hist: [], undo: [], log: [], last: "0".repeat(64), approvals: new Map(), busy: false, vfs: {}, vdirs: new Set(["."]) };
/* ---------------- language (ar/en) & theme ---------------- */
const I18N = {
tabChat: ["المحادثة", "Chat"], tabTerm: ["الطرفية", "Terminal"], tabFiles: ["الملفات", "Files"], tabPrev: ["المعاينة", "Preview"],
tabModels: ["النماذج", "Models"], tabSkills: ["المهارات", "Skills"], tabLog: ["السجل", "Log"], stop: ["إيقاف طارئ", "Emergency stop"],
q1: ["أنشئ موقعاً", "Build a website"], q1p: ["أنشئ موقع مطعم بسيط وجميل باسم restaurant", "create a simple, beautiful restaurant website named restaurant"],
q2: ["اعرض الملفات", "Show files"], q2p: ["اعرض الملفات", "show files"],
q3: ["أنشئ ملفاً", "Create a file"], q3p: ["أنشئ ملف notes.txt فيه مرحبا من WONBA", "create file notes.txt with Hello from WONBA"],
q4: ["معلومات الجهاز", "System info"], q4p: ["معلومات الجهاز", "system info"], q5: ["الأوامر", "Commands"],
inpPh: ["اكتب المهمة، مثل: أنشئ ملف todo.txt فيه قائمة مهامي", "Write the task, like: create file todo.txt with my tasks"], send: ["تنفيذ", "Run"],
tCmds: ["أوامر WONBA", "WONBA commands"], tShell: ["طرفية تفاعلية", "Interactive shell"], killAll: ["إيقاف كل العمليات", "Stop all processes"],
procsNone: ["لا توجد عمليات تعمل", "No running processes"], procsN: ["عمليات تعمل الآن: {0}", "Running processes: {0}"],
up: ["أعلى", "Up"], refresh: ["تحديث", "Refresh"], undo: ["تراجع عن آخر تغيير", "Undo last change"], save: ["حفظ", "Save"], del: ["حذف", "Delete"],
pv: ["معاينة", "Preview"], openOs: ["فتح في الجهاز", "Open on computer"], emptyDir: ["المجلد فارغ. اطلب من WONBA إنشاء ملف أو موقع", "Empty folder. Ask WONBA to create a file or a site"],
pinfo: ["اختر ملف HTML أو أنشئ موقعاً لمعاينته هنا", "Pick an HTML file or create a site to preview it here"],
mDefault: ["النموذج الافتراضي:", "Default model:"], mAdd: ["إضافة نموذج", "Add a model"], mKind: ["النوع", "Type"], mBase: ["رابط الخدمة", "Service URL"],
mIntro: ["أنت تختار النموذج. لا يُستخدم أي مزود آخر ولا يُنتقل لنموذج مدفوع من تلقاء نفسه. المفاتيح تُحفظ على جهازك فقط داخل مجلد WONBA_Workspace/.wonba وليس في الكود.",
"You choose the model. No other provider is used and nothing switches to a paid model by itself. Keys are stored only on your computer in WONBA_Workspace/.wonba, never in code."],
mModel: ["اسم النموذج", "Model name"], mKey: ["مفتاح API (يُحفظ على جهازك فقط)", "API key (stored on your computer only)"], mLimit: ["حد يومي للتوكنز (0 = بلا حد)", "Daily token limit (0 = none)"],
mFetch: ["جلب النماذج المتاحة", "Fetch available models"], mSave: ["حفظ واجعله الافتراضي", "Save as default"], mNone: ["بدون نموذج (أوامر مباشرة وفهم أساسي)", "No model (direct commands + basic understanding)"],
mTest: ["اختبار الاتصال", "Test connection"], mDefMark: ["الافتراضي", "default"], mNoName: ["بدون اسم نموذج", "no model name"],
mUsage: ["استهلاك اليوم: {0} توكن", "Today's usage: {0} tokens"], mLimitOf: [" / الحد {0}", " / limit {0}"],
skNew: ["مهارة جديدة", "New skill"], skSave: ["حفظ المهارة", "Save skill"], skCancel: ["إلغاء", "Cancel"],
skHint: ["عندما تطلب مهمة من مجال معروف (Word، PDF، قواعد بيانات، Python، React، تحليل بيانات، المتصفح، API، تطبيقات سطح المكتب والجوال، العروض، المواقع، Excel) يضيف WONBA المهارة المناسبة تلقائياً ويستخدم تعليماتها. يستطيع النموذج أيضاً حفظ مهارة جديدة بنفسه. المهارات هنا تعليمات فقط، ولا تشغّل كوداً من تلقاء نفسها.",
"When you ask for a task from a known domain (Word, PDF, databases, Python, React, data analysis, browser, API, desktop and mobile apps, presentations, websites, Excel) WONBA adds the matching skill automatically and follows it. The model can also save new skills itself. Skills here are instructions only; they never run code on their own."],
skNameL: ["الاسم (حروف وأرقام و-)", "Name (letters, digits, -)"], skTitleL: ["العنوان", "Title"], skTrigL2: ["كلمات التفعيل (افصل بفاصلة)", "Trigger words (comma separated)"],
skDescL: ["الوصف", "Description"], skInstrL: ["التعليمات", "Instructions"], skEmpty: ["لا توجد مهارات بعد. ستُضاف تلقائياً عند طلب مهمة من مجال معروف، أو أنشئ واحدة.", "No skills yet. They are added automatically for known kinds of tasks, or create one."],
skCount: ["{0} مهارة · المفعّلة {1}", "{0} skills · {1} enabled"], bAuto: ["تلقائية", "auto"], bModel: ["من النموذج", "by model"], bUser: ["يدوية", "manual"],
bOn: ["مفعّلة", "enabled"], bOff: ["معطّلة", "disabled"], skDisable: ["تعطيل", "Disable"], skEnable: ["تفعيل", "Enable"], skEdit: ["عرض وتعديل", "View & edit"],
skConfirm: ["تأكيد الحذف", "Confirm delete"], skTrigL: ["التفعيل: ", "Triggers: "],
verify: ["تحقق من سلامة السجل", "Verify log integrity"], thTime: ["الوقت", "Time"], thType: ["النوع", "Type"], thDetail: ["التفاصيل", "Details"],
approve: ["موافقة", "Approve"], deny: ["رفض", "Deny"], approved: ["تمت الموافقة", "Approved"], denied: ["رُفض", "Denied"],
greet: ["أهلاً، أنا WONBA. اكتب ما تريد وسأنفذه فعلياً وأعرض كل خطوة.\nمثال: «أنشئ موقع مطعم باسم restaurant» أو «أنشئ ملف notes.txt فيه مرحبا».",
"Hi, I'm WONBA. Tell me what to do and I'll really do it and show every step.\nExample: “create a website named shop” or “create file notes.txt with hello”."],
notUnderstood: ["لم أفهم الأمر.", "I didn't understand that command."],
noModel: ["لم تختر نموذجاً بعد: افتح تبويب «النماذج» واختر نموذجك (محلي أو بمفتاحك). الآن أفهم الأوامر الأساسية فقط.\n", "No model selected: open the Models tab and pick yours (local or with your key). For now I understand basic commands only.\n"],
modeEng: ["محرك WONBA على جهازك", "WONBA engine on your PC"], modeDesk: ["متصل بجهازك", "Connected to your computer"], modeBrowser: ["مساحة عمل في المتصفح", "Browser workspace"],
brainEng: ["محرك WONBA على جهازك", "WONBA engine on your PC"], brainNone: ["بدون نموذج (أوامر مباشرة)", "No model (direct commands)"],
permBtn: ["منح صلاحية التحكم بالجهاز", "Allow computer control"], permLead: ["للتحكم بالملفات والأوامر يحتاج WONBA صلاحية الوصول الكامل:", "To work with files and commands WONBA needs full access:"],
installBtn: ["تثبيت WONBA كتطبيق على جهازك", "Install WONBA as an app"], openApp: ["فتح تطبيق WONBA", "Open the WONBA app"],
installLead: ["للتحكم الكامل بجهازك (ملفات، أوامر، طرفية حقيقية):", "For full control of your computer (files, commands, real terminal):"],
bannerBrowser: ["أنت الآن في مساحة عمل داخل المتصفح. للتحكم بجهازك افتح الرابط نفسه من تطبيق سطح المكتب على الكمبيوتر واضغط «تثبيت كتطبيق».",
"You are in a browser workspace. To control your computer, open this same link in the desktop app on your computer and choose “Install as app”."],
connectLead: ["شغّل المحرك على جهازك (python -m wonba serve) ثم الصق الرابط الذي يظهر:", "Start the engine on your PC (python -m wonba serve) and paste the link it prints:"], connect: ["اتصال", "Connect"],
};
const HELP_EN = "Commands that work with no model and no internet:\n/run <command> — run a real command\n/ls [folder] · /cat <file> · /write <file> <text> · /mkdir <folder> · /rm <file>\n/open <file or URL> · /site <name> · /check <folder> · /info · /undo · /stop\nOr in plain words: “create file a.txt with hello”, “create a website named shop”, “show files”, “run dir”.";
let LANG = "ar"; try { LANG = localStorage.getItem("wonba-lang") === "en" ? "en" : "ar"; } catch {}
const tr = (k, ...a) => { const v = I18N[k]; let t = v ? v[LANG === "en" ? 1 : 0] : k; a.forEach((x, i) => { t = t.replace("{" + i + "}", x); }); return t; };
const help = () => LANG === "en" ? HELP_EN : HELP_AR;
const PL_EN = { ollama: "Ollama (local)", lmstudio: "LM Studio (local)", llamacpp: "llama.cpp (local)", openai: "OpenAI", deepseek: "DeepSeek", gemini: "Gemini", custom: "Custom (OpenAI-compatible)" };
const plabel = k => LANG === "en" ? (PL_EN[k] || k) : (PRESETS[k]?.label || k);
function applyLang() {
const h = document.documentElement; h.lang = LANG; h.dir = LANG === "en" ? "ltr" : "rtl";
document.querySelectorAll("[data-i18n]").forEach(e => { e.textContent = tr(e.dataset.i18n); });
document.querySelectorAll("[data-i18n-ph]").forEach(e => { e.placeholder = tr(e.dataset.i18nPh); });
document.querySelectorAll("[data-qk]").forEach(e => { e.dataset.q = tr(e.dataset.qk); });
$("#langBtn").textContent = LANG === "en" ? "العربية" : "English";
try { buildKinds(); renderProv(); renderSkills(); modeChip(); brain(); procsUI(); } catch {}
}
let THEME = "dark"; try { THEME = localStorage.getItem("wonba-theme") || "dark"; } catch {}
const applyTheme = () => { document.documentElement.dataset.theme = THEME; const b = $("#themeBtn"); if (b) b.textContent = THEME === "dark" ? "التبديل إلى الفاتح" : "التبديل إلى الداكن"; };
applyTheme();
$("#themeBtn").onclick = () => { THEME = THEME === "dark" ? "light" : "dark"; try { localStorage.setItem("wonba-theme", THEME); } catch {} applyTheme(); };
$("#langBtn").onclick = () => { LANG = LANG === "en" ? "ar" : "en"; try { localStorage.setItem("wonba-lang", LANG); } catch {} applyLang(); };
/* ---------------- tabs ---------------- */
const wide = () => false;
const show = t => { if (t === "chat" && wide()) { $("#inp")?.focus(); return; } document.querySelectorAll("nav button").forEach(b => b.classList.toggle("sel", b.dataset.t === t));
document.querySelectorAll("main>section").forEach(s => s.classList.toggle("sel", s.id === t)); if (t === "term") fitAll(); if (t === "files") listDir(); if (t === "skills") renderSkills(); if (t === "chats") chRender(); if (t === "mind") nbOpen(); if (t === "tpls") tpRender(); if (t === "agents") caLoad(); };
$("#tabs").onclick = e => { const t = e.target.closest("button")?.dataset.t; if (t) { show(t); document.body.classList.remove("menu"); } };
document.addEventListener("click", e => { if (!e.target.closest("nav")) document.body.classList.remove("menu"); });
document.querySelectorAll("main>section:not(#chat)").forEach(sec => { const b = el("button", "back", "رجوع إلى المحادثة"); b.onclick = () => show("chat"); sec.prepend(b); });
/* ---------------- audit log (SHA-256 hash chain) ---------------- */
const sha = async s => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map(x => x.toString(16).padStart(2, "0")).join("");
async function audit(type, detail) {
const rec = { seq: S.log.length + 1, ts: new Date().toLocaleString("ar"), type, detail: String(detail).slice(0, 2000), prev: S.last };
rec.hash = await sha(JSON.stringify(rec)); S.last = rec.hash; S.log.push(rec);
if (type === "tool") { const nm = String(detail).split(" ")[0]; try { nbFire(nm, !/ ✗/.test(String(detail))); } catch {} }
const tr = el("tr"); tr.append(el("td", "", rec.ts), el("td", "", type), el("td", "mono", rec.detail.slice(0, 400))); $("#lrows").prepend(tr);
if (S.full) S.desk.fs.appendFile(S.ws + "/.wonba/audit.jsonl", JSON.stringify(rec) + "\n").catch(() => {});
}
$("#verify").onclick = async () => { let prev = "0".repeat(64), ok = true;
for (const r of S.log) { const { hash, ...rest } = r; if (rest.prev !== prev || await sha(JSON.stringify(rest)) !== hash) { ok = false; break; } prev = hash; }
$("#vres").textContent = ok ? `السجل سليم (${S.log.length} عملية)` : "تغيّر السجل بعد كتابته، فهو غير سليم"; };
/* ---------------- terminal views ---------------- */
let TA = null, TB = null, fitA = null, fitB = null;
function mkTerm(host) { if (!window.Terminal) return null; host.innerHTML = ""; const t = new Terminal({ convertEol: true, fontFamily: "Geist Mono, monospace", fontSize: 13, theme: { background: "#0b0c0e" }, scrollback: 5000 });
const f = window.FitAddon ? new FitAddon.FitAddon() : null; if (f) t.loadAddon(f); t.open(host); return [t, f]; }
function fitAll() { requestAnimationFrame(() => { try { fitA?.fit(); fitB?.fit(); } catch {} }); }
const strip = s => s.replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "");
function tw(text) { if (S.livePre) { S.livePre.textContent = (S.livePre.textContent + strip(text)).slice(-4000); S.livePre.scrollTop = 1e9; }
if (TA) TA.write(text); else { const p = $("#termAFallback"); p.textContent += strip(text); p.parentElement.scrollTop = 1e9; } }
function procsUI() { $("#procs").textContent = S.procs.size ? tr("procsN", S.procs.size) : tr("procsNone"); }
/* ---------------- approvals ---------------- */
function ask(title, detail, why) {
return new Promise((res, rej) => {
const id = Math.random().toString(36).slice(2), card = el("div", "m ap");
card.append(el("strong", "", title), el("pre", "mono", detail), el("div", "", why || ""));
const row = el("div", "row"), y = el("button", "yes", tr("approve")), n = el("button", "no", tr("deny")); row.append(y, n); card.append(row);
const done = ok => { S.approvals.delete(id); row.replaceWith(el("div", "", ok ? tr("approved") : tr("denied"))); audit(ok ? "approved" : "denied", title + ": " + detail); ok ? res(true) : rej(new Error("رفض المستخدم هذا الإجراء")); };
y.onclick = () => done(true); n.onclick = () => done(false);
S.approvals.set(id, () => { row.replaceWith(el("div", "", "أُلغي بالإيقاف الطارئ")); rej(new Error("أُلغي بالإيقاف الطارئ")); });
addMsg(card); show("chat");
});
}
/* ---------------- risk classification ---------------- */
const RISK = [
[/(cmdkey\s+\/list|mimikatz|sekurlsa|lsass|reg(\.exe)?\s+(save|export)\s+hklm\\(sam|security|system)|get-credential|convertfrom-securestring|netsh\s+wlan\s+show\s+profile.*key\s*=\s*clear|login data|logins\.json|key4\.db|\.ssh[\\/]+id_|\.aws[\\/]+credentials|\.git-credentials)/i, "credential", "يلمس كلمات مرور أو بيانات اعتماد — محظور"],
[/(format(\.com)?\s+[a-z]:|format-volume|clear-disk|diskpart|remove-partition|bcdedit|vssadmin\s+delete|cipher\s+\/w|rm\s+-rf\s+(\/|~)(\s|$)|(iwr|irm|curl|wget|invoke-webrequest|invoke-restmethod)[^|]*\|\s*(iex|sh|bash|invoke-expression)|set-mppreference[^\n]*-disable|advfirewall\s+set\s+\w+\s+state\s+off)/i, "destructive", "أمر مدمّر أو يعطّل الحماية"],
[/(\bremove-item\b|\bdel\b|\berase\b|\brd\b|\brmdir\b|\brm\b|clear-content|git\s+clean|git\s+reset\s+--hard)/i, "delete", "يحذف ملفات"],
[/(winget|choco|scoop|msiexec|install-module|install-package|npm\s+(i|install)\s+(-g|--global)|pip3?\s+install(?!\s+-r)|apt(-get)?\s+install|brew\s+install|\.msi\b|setup\.exe)/i, "install", "يثبّت برامج على الجهاز"],
[/(git\s+push|npm\s+publish|\bscp\b|\bsftp\b|\bftp\b|curl[^\n]*(\s-d\b|--data|\s-F\b|--form|\s-T\b|--upload-file)|-method\s+(post|put)|send-mailmessage)/i, "send", "يرسل بيانات أو ينشر"],
[/(shutdown|restart-computer|stop-computer|reg(\.exe)?\s+(add|delete)|set-itemproperty|\bsetx\b|set-executionpolicy|stop-service|sc(\.exe)?\s+(stop|config|delete)|schtasks|taskkill|stop-process|\bkill\b|runas|-verb\s+runas|\bsudo\b|\bnetsh\b)/i, "system", "يغيّر النظام أو يوقف عمليات"],
];
const READ = /^\s*(dir|ls|get-childitem|gci|get-content|cat|type|echo|pwd|get-location|whoami|hostname|ipconfig|systeminfo|tasklist|get-process|get-service|get-date|ver|where|which|(node|python3?|npm|git|winget)\s+(-v|--version|-V)|git\s+(status|log|diff|branch)|npm\s+(ls|list)|winget\s+list|get-computerinfo|get-ciminstance|test-path)\b/i;
function classify(cmd) { const cats = [], why = [];
for (const [rx, c, w] of RISK) if (rx.test(cmd)) { cats.push(c); why.push(w); }
if (!cats.length && READ.test(cmd) && !/[;&>]|\|\s*(?!select|sort|where|format|findstr|measure|out-string)/i.test(cmd)) return { cats: ["read"], why };
if (!cats.length) { cats.push("execute"); why.push("يشغّل برنامجاً على الجهاز"); }
return { cats, why, blocked: cats.includes("credential") }; }
/* ---------------- paths & backends ---------------- */
const isAbs = p => /^([A-Za-z]:[\\/]|\/|~)/.test(p);
const norm = p => { const parts = []; for (const x of p.replace(/\\/g, "/").split("/")) { if (!x || x === ".") continue; if (x === "..") parts.pop(); else parts.push(x); } return parts.join("/") || "."; };
const R = p => { p = (p || ".").trim().replace(/^["']|["']$/g, ""); if (S.full) return isAbs(p) ? p : (S.ws + "/" + p).replace(/\/\.$/, ""); return norm(p.replace(/^~\/?/, "")); };
const engP = p => { p = (p || ".").trim(); return isAbs(p) ? p : (S.eng.ws + "/" + p).replace(/\/\.$/, ""); };
const saveVfs = () => { try { localStorage.setItem("wonba-vfs", JSON.stringify({ f: S.vfs, d: [...S.vdirs] })); } catch {} };
const FS = {
async ls(p) { if (S.eng) return (await eng("/api/files?path=" + encodeURIComponent(engP(p)))).entries.map(e => ({ name: e.name, dir: e.dir }));
p = R(p); if (S.full) return (await S.desk.fs.readdir(p)).map(e => ({ name: e.name, dir: e.isDirectory }));
const pre = p === "." ? "" : p + "/", out = new Map();
for (const k of [...Object.keys(S.vfs), ...S.vdirs]) if (k !== p && k.startsWith(pre)) { const rest = k.slice(pre.length), n = rest.split("/")[0]; if (n) out.set(n, rest.includes("/") || S.vdirs.has(pre + n)); }
return [...out].map(([name, dir]) => ({ name, dir })); },
async read(p) { if (S.eng && !(R(p) in S.vfs)) { const j = await eng("/api/files/read?path=" + encodeURIComponent(engP(p))); return j.text ?? "(ملف ثنائي)"; }
p = R(p); if (S.full) return S.desk.fs.readFile(p, "utf8"); if (!(p in S.vfs)) throw new Error("ENOENT: الملف غير موجود " + p); return S.vfs[p]; },
async exists(p) { p = R(p); return S.full ? S.desk.fs.exists(p) : (p in S.vfs || S.vdirs.has(p)); },
async write(p, c) { const full = R(p), prev = await FS.exists(p) ? await FS.read(p).catch(() => null) : null; S.undo.push({ p, prev });
if (S.full) { const dir = full.replace(/[\\/][^\\/]+$/, ""); if (dir && dir !== full) await S.desk.fs.mkdir(dir, { recursive: true }); await S.desk.fs.writeFile(full, c, "utf8"); }
else { S.vfs[full] = c; let d = full; while (d.includes("/")) { d = d.replace(/\/[^/]+$/, ""); S.vdirs.add(d); } saveVfs(); }
if (S.made) S.made.add(full);
return { path: full, bytes: new TextEncoder().encode(c).length, action: prev === null ? "created" : "modified" }; },
async mkdir(p) { const full = R(p); if (S.full) await S.desk.fs.mkdir(full, { recursive: true }); else { let d = full; S.vdirs.add(d); while (d.includes("/")) { d = d.replace(/\/[^/]+$/, ""); S.vdirs.add(d); } saveVfs(); } return { path: full }; },
async trash(p) { const full = R(p); if (S.full) { await S.desk.shell.trashItem(full); return { path: full, where: "سلة المحذوفات" }; }
for (const k of Object.keys(S.vfs)) if (k === full || k.startsWith(full + "/")) delete S.vfs[k]; for (const d of [...S.vdirs]) if (d === full || d.startsWith(full + "/")) S.vdirs.delete(d); saveVfs(); return { path: full }; },
};
/* ---------------- real execution ---------------- */
function run(command, { shell, cwd, bg = false } = {}) {
if (!S.full) return runBrowser(command);
return new Promise(resolve => {
let file, args; shell = shell || (S.win ? "powershell" : "sh");
if (shell === "cmd") { file = "cmd.exe"; args = ["/d", "/s", "/c", "chcp 65001>nul & " + command]; }
else if (shell === "powershell") { file = S.win ? "powershell.exe" : "pwsh"; args = ["-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + command]; }
else { file = "/bin/sh"; args = ["-c", command]; }
const dir = cwd ? R(cwd) : S.ws, t0 = Date.now(); let out = "", done = false;
tw(`\r\n\x1b[38;5;208m▶ WONBA · ${shell} · ${dir}\r\n$ ${command}\x1b[0m\r\n`);
const p = S.desk.childProcess.spawn(file, args, { cwd: dir }); p.cmd = command; S.procs.add(p); procsUI();
const add = c => { out += c; if (out.length > 200000) out = out.slice(-100000); tw(c); };
p.stdout.on("data", add); p.stderr.on("data", add);
const fin = code => { if (done) return; done = true; S.procs.delete(p); procsUI();
tw(`\x1b[${code === 0 ? "32" : "31"}m■ انتهى · كود الخروج ${code} · ${((Date.now() - t0) / 1000).toFixed(1)}s\x1b[0m\r\n`);
audit("command_exit", `${command} → ${code}`); resolve({ exit_code: code, output: strip(out).slice(-6000), seconds: (Date.now() - t0) / 1000 }); };
p.on("error", e => { add("\r\n" + e.message + "\r\n"); fin(null); }); p.on("exit", c => fin(c));
audit("command_start", `[${shell}] ${dir}> ${command}`);
if (bg) { p.pid.then(pid => resolve({ started: true, pid, note: "يعمل في الخلفية؛ أوقفه بـ stop_processes أو زر الإيقاف" })); }
});
}
function runBrowser(command) {
const m = command.match(/^\s*(?:node|js)\s+([\s\S]+)$/);
if (!m) return Promise.resolve({ exit_code: 127, output: "هذا الأمر يحتاج تطبيق سطح المكتب. في المتصفح يمكن فقط تشغيل JavaScript: node file.js أو js <code>" });
return (async () => { const arg = m[1].trim(); const code = /^[\w./-]+\.m?js$/.test(arg) ? await FS.read(arg) : arg;
tw(`\r\n\x1b[38;5;208m▶ WONBA · JavaScript (المتصفح)\r\n$ ${command}\x1b[0m\r\n`); audit("command_start", "[browser-js] " + command);
return new Promise(resolve => {
const src = `const S=(...a)=>a.map(x=>typeof x==="object"?JSON.stringify(x):String(x)).join(" ");console.log=(...a)=>postMessage({o:S(...a)+"\\n"});console.error=(...a)=>postMessage({o:S(...a)+"\\n"});\n(async()=>{\n${code}\n})().then(()=>postMessage({x:0}),e=>{postMessage({o:String(e&&e.stack||e)+"\\n"});postMessage({x:1})});`;
const w = new Worker(URL.createObjectURL(new Blob([src], { type: "text/javascript" }))); S.workers.add(w); let out = "";
const fin = c => { w.terminate(); S.workers.delete(w); tw(`\x1b[${c === 0 ? 32 : 31}m■ انتهى · كود الخروج ${c}\x1b[0m\r\n`); audit("command_exit", command + " → " + c); resolve({ exit_code: c, output: out.slice(-6000) }); };
w.onmessage = e => { if ("o" in e.data) { out += e.data.o; tw(e.data.o); } else fin(e.data.x); };
w.onerror = e => { out += e.message + "\n"; tw(e.message + "\r\n"); fin(1); };
setTimeout(() => S.workers.has(w) && (tw("مهلة انتهت\r\n"), fin(124)), 20000);
}); })();
}
async function guardRun(command, opts = {}, explicit = false) {
const c = classify(command);
if (c.blocked) throw new Error("محظور: " + c.why.join("، "));
const mustAsk = c.cats.some(x => ["destructive", "delete", "install", "send", "system"].includes(x)) || (!explicit && !c.cats.includes("read"));
if (mustAsk) await ask("تشغيل أمر على " + (S.full ? "جهازك" : "المتصفح"), command, c.why.join("، "));
return run(command, opts);
}
/* ---------------- website helpers ---------------- */
function siteFiles(name, desc) {
const title = (desc || name).trim().slice(0, 60) || name;
const pitch = desc && desc.trim() && desc.trim() !== title ? desc.trim().slice(0, 140) : "اكتب هنا جملة واحدة تشرح وش تسويه أو تقدمه.";
const year = new Date().getFullYear();
const html = `<!DOCTYPE html>
<html lang="ar" dir="rtl">
<he` + `ad>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title}</title>
<link rel="stylesheet" href="style.css">
</he` + `ad>
<body>
<svg class="sprite" aria-hidden="true" width="0" height="0">
<symbol id="i-mail" viewBox="0 0 24 24"><path d="M3 6h18v12H3z" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M3 7l9 6 9-6" fill="none" stroke="currentColor" stroke-width="1.6"/></symbol>
<symbol id="i-arrow" viewBox="0 0 24 24"><path d="M5 12h13M12 5l7 7-7 7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></symbol>
<symbol id="i-link" viewBox="0 0 24 24"><path d="M10 14l4-4M9 17H6a4 4 0 0 1 0-8h2M15 7h2a4 4 0 0 1 0 8h-2" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></symbol>
<symbol id="i-spark" viewBox="0 0 24 24"><path d="M12 3l2 5 5 2-5 2-2 5-2-5-5-2 5-2z" fill="currentColor"/></symbol>
<symbol id="i-globe" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18" fill="none" stroke="currentColor" stroke-width="1.6"/></symbol>
</svg>
<header class="nav">
<div class="wrap nav-row">
<a class="brand" href="#top">${title}</a>
<nav class="nav-links"><a href="#work">أعمالي</a><a href="#about">نبذة</a><a href="#contact">تواصل</a></nav>
</div>
</header>
<main id="top">
<section class="hero wrap">
<p class="eyebrow"><svg class="ic" width="14" height="14"><use href="#i-spark"/></svg> موقع شخصي</p>
<h1>${title}</h1>
<p class="lead">${pitch}</p>
<div class="cta-row">
<a class="btn btn-primary" href="#work">شاهد أعمالي <svg class="ic" width="16" height="16"><use href="#i-arrow"/></svg></a>
<a class="btn btn-ghost" href="#contact">تواصل معي <svg class="ic" width="16" height="16"><use href="#i-mail"/></svg></a>
</div>
</section>

<section class="about wrap" id="about">
<h2>نبذة عني</h2>
<p>اكتب هنا فقرة قصيرة عن خبرتك ومجالك - من أنت، وش تسوي، وليش يثق بك الزائر.</p>
<ul class="skills">
<li>[مهارة أو تقنية ١]</li>
<li>[مهارة أو تقنية ٢]</li>
<li>[مهارة أو تقنية ٣]</li>
<li>[مهارة أو تقنية ٤]</li>
</ul>
</section>

<section class="work wrap" id="work">
<h2>أعمالي</h2>
<div class="grid">
<article class="card">
<div class="thumb" aria-hidden="true"></div>
<h3>[اسم المشروع الأول]</h3>
<p>وصف قصير لهذا المشروع ووش الهدف منه.</p>
<a class="card-link" href="#"><svg class="ic" width="14" height="14"><use href="#i-link"/></svg> رابط المشروع</a>
</article>
<article class="card">
<div class="thumb" aria-hidden="true"></div>
<h3>[اسم المشروع الثاني]</h3>
<p>وصف قصير لهذا المشروع ووش الهدف منه.</p>
<a class="card-link" href="#"><svg class="ic" width="14" height="14"><use href="#i-link"/></svg> رابط المشروع</a>
</article>
<article class="card">
<div class="thumb" aria-hidden="true"></div>
<h3>[اسم المشروع الثالث]</h3>
<p>وصف قصير لهذا المشروع ووش الهدف منه.</p>
<a class="card-link" href="#"><svg class="ic" width="14" height="14"><use href="#i-link"/></svg> رابط المشروع</a>
</article>
</div>
</section>

<section class="contact wrap" id="contact">
<h2>تواصل معي</h2>
<p>عندك فكرة أو تعاون؟ اترك بريدك وبنتواصل.</p>
<form id="f" class="contact-form">
<label for="email" class="vh">بريدك الإلكتروني</label>
<input id="email" type="email" placeholder="بريدك الإلكتروني" required>
<button type="submit">إرسال <svg class="ic" width="16" height="16"><use href="#i-mail"/></svg></button>
</form>
<p id="msg" role="status"></p>
<div class="social-row">
<a href="#" aria-label="موقعي"><svg class="ic" width="18" height="18"><use href="#i-globe"/></svg></a>
</div>
</section>
</main>
<footer class="wrap">
<p>© ${year} ${title} - موقع أنشأه WONBA، عدّله من تبويب الملفات.</p>
</footer>
<script src="script.js"><\/script>
</body>
</html>
`;
const css = `:root{
--ink:#14161b;--ink-soft:#4b505c;--paper:#faf8f5;--panel:#ffffff;--line:#e7e2d9;--accent:#e8862b;--accent-ink:#1b1206;
--fs-1:clamp(15px,1.4vw,17px);--fs-2:clamp(17px,1.6vw,19px);--fs-3:clamp(20px,2.4vw,26px);
--fs-4:clamp(26px,3.4vw,34px);--fs-5:clamp(34px,5.5vw,54px);
--sp-1:4px;--sp-2:8px;--sp-3:12px;--sp-4:16px;--sp-5:24px;--sp-6:32px;--sp-7:48px;--sp-8:64px;--sp-9:96px;
--radius:16px;--shadow:0 1px 2px rgba(20,22,27,.06),0 10px 30px rgba(20,22,27,.08);
}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);
font-family:"Segoe UI","Tahoma","Geneva","Verdana",system-ui,sans-serif;font-size:var(--fs-1);line-height:1.65}
.wrap{max-width:1040px;margin:0 auto;padding-inline:6vw}
a{color:inherit}
h1,h2,h3{font-weight:700;letter-spacing:-0.02em;line-height:1.15;margin:0 0 var(--sp-3)}
h1{font-size:var(--fs-5)}
h2{font-size:var(--fs-4);margin-bottom:var(--sp-5)}
h3{font-size:var(--fs-3);margin-bottom:var(--sp-2)}
p{margin:0 0 var(--sp-3);color:var(--ink-soft)}
.vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
.ic{vertical-align:-3px}
.nav{position:sticky;top:0;background:rgba(250,248,245,.9);backdrop-filter:blur(6px);border-bottom:1px solid var(--line);z-index:10}
.nav-row{display:flex;align-items:center;justify-content:space-between;padding-block:var(--sp-3)}
.brand{font-weight:700;font-size:var(--fs-2);text-decoration:none}
.nav-links{display:flex;gap:var(--sp-5);font-size:var(--fs-1)}
.nav-links a{text-decoration:none;color:var(--ink-soft)}
.nav-links a:hover{color:var(--ink)}
.hero{padding-block:var(--sp-9) var(--sp-8)}
.eyebrow{display:inline-flex;align-items:center;gap:var(--sp-2);color:var(--accent);font-weight:600;font-size:var(--fs-1);margin-bottom:var(--sp-4)}
.lead{font-size:var(--fs-2);max-width:46ch;margin-bottom:var(--sp-6)}
.cta-row{display:flex;flex-wrap:wrap;gap:var(--sp-4)}
.btn{display:inline-flex;align-items:center;gap:var(--sp-2);padding:var(--sp-3) var(--sp-5);border-radius:999px;
font:inherit;font-weight:600;font-size:var(--fs-1);text-decoration:none;border:1px solid transparent;cursor:pointer;transition:transform .15s ease}
.btn:hover{transform:translateY(-1px)}
.btn-primary{background:var(--ink);color:#fff}
.btn-ghost{background:transparent;color:var(--ink);border-color:var(--line)}
section{padding-block:var(--sp-8)}
.about{border-top:1px solid var(--line)}
.skills{list-style:none;display:flex;flex-wrap:wrap;gap:var(--sp-3);padding:0;margin:0}
.skills li{background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:var(--sp-2) var(--sp-4);font-size:var(--fs-1)}
.work{border-top:1px solid var(--line)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:var(--sp-5)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:var(--sp-5);box-shadow:var(--shadow)}
.thumb{aspect-ratio:16/10;border-radius:calc(var(--radius) - 6px);margin-bottom:var(--sp-4);
background:linear-gradient(135deg,var(--accent) 0%,var(--ink) 100%);opacity:.15}
.card-link{display:inline-flex;align-items:center;gap:var(--sp-2);font-weight:600;font-size:var(--fs-1);text-decoration:none;color:var(--accent-ink)}
.contact{border-top:1px solid var(--line)}
.contact-form{display:flex;flex-wrap:wrap;gap:var(--sp-3);max-width:520px;margin-top:var(--sp-4)}
input{flex:1 1 240px;font:inherit;padding:var(--sp-3) var(--sp-4);border-radius:10px;border:1px solid var(--line);background:var(--panel)}
input:focus{outline:2px solid var(--accent);outline-offset:1px}
button{font:inherit;display:inline-flex;align-items:center;gap:var(--sp-2);padding:var(--sp-3) var(--sp-5);
border-radius:10px;border:0;background:var(--accent);color:var(--accent-ink);font-weight:700;cursor:pointer}
#msg{font-size:var(--fs-1);min-height:1.5em}
.social-row{display:flex;gap:var(--sp-4);margin-top:var(--sp-5)}
.social-row a{display:inline-flex;padding:var(--sp-2);border-radius:999px;border:1px solid var(--line);text-decoration:none}
footer{border-top:1px solid var(--line);padding-block:var(--sp-6);color:var(--ink-soft);font-size:var(--fs-1)}
@media (max-width:960px){.hero{padding-block:var(--sp-8) var(--sp-7)}}
@media (max-width:600px){
.nav-links{gap:var(--sp-3);font-size:13px}
.hero{padding-block:var(--sp-7) var(--sp-6)}
.cta-row{flex-direction:column;align-items:stretch}
.btn{justify-content:center}
.grid{grid-template-columns:1fr}
}
`;
const js = `document.getElementById("f").onsubmit=e=>{e.preventDefault();const v=document.getElementById("email").value;document.getElementById("msg").textContent=/^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$/.test(v)?"شكراً، وصلتنا رسالتك":"البريد غير صحيح";};\n`;
return { [name + "/index.html"]: html, [name + "/style.css"]: css, [name + "/script.js"]: js };
}
async function checkSite(folder) {
const html = await FS.read(folder + "/index.html"); const d = new DOMParser().parseFromString(html, "text/html"), problems = [], assets = [];
if (!d.title) problems.push("لا يوجد عنوان <title>");
for (const n of d.querySelectorAll("link[href],script[src],img[src]")) { const ref = n.getAttribute("href") || n.getAttribute("src"); if (/^(https?:|data:|#|mailto:)/.test(ref)) continue;
const ok = await FS.exists(folder + "/" + ref); assets.push({ ref, exists: ok }); if (!ok) problems.push("ملف مفقود: " + ref); }
return { ok: problems.length === 0, title: d.title, assets, problems, checked: "تحليل HTML حقيقي + وجود الملفات" };
}
async function preview(path, panel = false) {
let html = await FS.read(path); const base = path.replace(/[\\/]?[^\\/]+$/, "") || ".";
html = await rep(html, /<link[^>]+href="([^"]+\.css)"[^>]*>/g, async (m, f) => /^https?:/.test(f) ? m : `<style>${await FS.read(base + "/" + f).catch(() => "")}</style>`);
html = await rep(html, /<script[^>]+src="([^"]+\.js)"[^>]*><\/script>/g, async (m, f) => /^https?:/.test(f) ? m : `<script>${(await FS.read(base + "/" + f).catch(() => "")).replace(/<\/script/gi, "<\\/script")}<\/script>`);
$("#pframe").srcdoc = html; $("#pinfo").textContent = "معاينة: " + R(path); audit("preview", R(path));
if (panel) { show("prev"); return { shown: R(path) }; }
const card = el("div", "m pv"), bar = el("div", "row"), fr = document.createElement("iframe");
fr.setAttribute("sandbox", "allow-scripts allow-forms"); fr.title = R(path); fr.srcdoc = html;
const full = el("button", "", "ملء الشاشة"), again = el("button", "", "إعادة التشغيل");
full.onclick = () => show("prev"); again.onclick = () => { fr.srcdoc = html; };
bar.append(el("strong", "mono", R(path)), full, again); card.append(bar, fr); addMsg(card);
return { shown: R(path), inline: true };
}
async function rep(s, rx, fn) { const ps = []; s.replace(rx, (...a) => { ps.push(fn(...a)); return a[0]; }); const r = await Promise.all(ps); let i = 0; return s.replace(rx, () => r[i++]); }
/* ---------------- tools (used by the models and by the offline commands) ---------------- */
async function act(name, fn) { const card = addMsg(el("div", "m t", name));
if (/^تشغيل/.test(name)) { const d = el("details"), pr = el("pre"); d.open = true; d.append(el("summary", "", "المخرجات المباشرة"), pr); card.append(d); S.livePre = pr; }
try { const r = await fn(); S.livePre = null; const bad = r && r.exit_code != null && r.exit_code !== 0;
card.classList.add(bad ? "bad" : "ok"); card.textContent = name + (r && r.exit_code !== undefined ? ` — كود الخروج ${r.exit_code}` : "");
if (r && typeof r.output === "string" && r.output.trim()) { const d = el("details"), sm = el("summary", "", "المخرجات"), pr = el("pre", "", r.output.slice(-4000)); d.append(sm, pr); card.append(d); } audit("tool", name + (bad ? " ✗" : " ✓")); return r; }
catch (e) { card.classList.add("bad"); card.textContent = name + ": " + e.message; audit("tool", name + " ✗ " + e.message); throw e; } }
const T = {
list_files: ({ path = "." }) => act(`عرض ${path}`, () => FS.ls(path)),
read_file: ({ path }) => act(`قراءة ${path}`, async () => (await FS.read(path)).slice(0, 20000)),
write_file: async ({ path, content }) => { const full = R(path); if (S.full && !full.startsWith(S.ws) && !full.startsWith("~/WONBA")) await ask("كتابة ملف خارج مساحة العمل", full, "خارج مجلد WONBA");
return act(`كتابة ${path}`, async () => { const r = await FS.write(path, content); r.verified_read_back = (await FS.read(path)) === content; refreshFilesSoon(); return r; }); },
make_folder: ({ path }) => act(`إنشاء مجلد ${path}`, () => FS.mkdir(path)),
delete_path: async ({ path }) => { await ask("حذف", R(path), S.full ? "سيُنقل إلى سلة المحذوفات" : "سيُحذف من مساحة المتصفح"); return act(`حذف ${path}`, async () => { const r = await FS.trash(path); refreshFilesSoon(); return r; }); },
run_command: ({ command, shell, cwd }) => act("تشغيل: " + command, () => guardRun(command, { shell, cwd })),
start_process: async ({ command, shell, cwd }) => { if (!S.full) throw new Error("يحتاج تطبيق سطح المكتب"); return guardRun(command, { shell, cwd, bg: true }); },
stop_processes: () => act("إيقاف العمليات", async () => { const n = S.procs.size; for (const p of S.procs) p.kill("SIGKILL").catch(() => {}); return { stopped: n }; }),
open_path: async ({ path }) => act(`فتح ${path}`, async () => { if (!S.full) { if (/\.html?$/i.test(path)) return preview(path); throw new Error("يحتاج تطبيق سطح المكتب"); }
if (/^https?:\/\//i.test(path)) { await run(S.win ? `Start-Process '${path.replace(/'/g, "")}'` : `open '${path}' || xdg-open '${path}'`); return { opened: path }; }
await S.desk.shell.openPath(R(path)); return { opened: R(path) }; }),
system_info: () => act("معلومات الجهاز", async () => S.full ? await S.desk.os.info() : { mode: "browser", userAgent: navigator.userAgent, cores: navigator.hardwareConcurrency, online: navigator.onLine }),
create_website: async ({ name = "my-site", description = "" }) => { name = name.replace(/[^\w\u0600-\u06FF-]/g, "-");
for (const [p, c] of Object.entries(siteFiles(name, description))) await T.write_file({ path: p, content: c }); return { folder: R(name), files: ["index.html", "style.css", "script.js"] }; },
check_website: ({ folder }) => act(`فحص الموقع ${folder}`, () => checkSite(folder)),
preview_html: ({ path }) => act(`معاينة ${path}`, () => preview(path)),
skill_create: ({ name, title = "", description = "", instructions = "", triggers = [] }) => act(`حفظ مهارة ${name || ""}`, async () => {
const n = String(name || "").toLowerCase().trim().replace(/[^a-z0-9\u0600-\u06FF-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
if (!n) throw new Error("اسم المهارة مطلوب"); if (!String(instructions).trim()) throw new Error("تعليمات المهارة مطلوبة");
const trig = (Array.isArray(triggers) ? triggers : String(triggers).split(/[,،]/)).map(x => String(x).trim()).filter(Boolean).slice(0, 20);
S.skills[n] = { title: title || n, description, instructions: String(instructions).slice(0, 8000), triggers: trig.length ? trig : [n], enabled: true, by: "model", created: new Date().toLocaleString("ar") };
await saveSkills(); audit("skill_create", n + " (model)");
const md = `---\nname: ${n}\ndescription: ${String(description || title || n).replace(/\n/g, " ")}\ntriggers: ${S.skills[n].triggers.join(", ")}\n---\n${S.skills[n].instructions}\n`;
let file = ""; try { file = (await FS.write(`skills/${n}/SKILL.md`, md)).path; refreshFilesSoon(); } catch {}
try { if ($("#mind").classList.contains("sel")) nbLayout(); } catch {}
return { created: n, enabled: true, file, in_brain: true, note: "saved as a skill file; it loads automatically when its triggers appear" }; }),
skill_list: () => act("عرض المهارات", async () => Object.entries(S.skills).map(([n, k]) => ({ name: n, title: k.title, enabled: k.enabled, triggers: k.triggers }))),
};
const SCHEMA = {
list_files: ["List files/folders (relative to the WONBA workspace or absolute)", { path: "string" }, []],
read_file: ["Read a text file", { path: "string" }, ["path"]],
write_file: ["Create or overwrite a text file (previous version kept for undo)", { path: "string", content: "string" }, ["path", "content"]],
make_folder: ["Create a folder", { path: "string" }, ["path"]],
delete_path: ["Move a file/folder to the recycle bin (asks the user)", { path: "string" }, ["path"]],
run_command: ["Run a real command and wait for it (Windows: PowerShell by default). Dangerous commands ask the user.", { command: "string", shell: "string", cwd: "string" }, ["command"]],
start_process: ["Start a long-running command (dev server) in the background", { command: "string", shell: "string", cwd: "string" }, ["command"]],
stop_processes: ["Stop all processes WONBA started", {}, []],
open_path: ["Open a file/folder in its app, or an http(s) URL in the default browser", { path: "string" }, ["path"]],
system_info: ["Computer information", {}, []],
create_website: ["Create a starter website folder (index.html, style.css, script.js) you can then customize", { name: "string", description: "string" }, ["name"]],
check_website: ["Verify a website folder: parse index.html and check every referenced file exists", { folder: "string" }, ["folder"]],
preview_html: ["Show an HTML file in WONBA's preview tab", { path: "string" }, ["path"]],
skill_create: ["Save a reusable skill (instructions only - code skills are not supported in this app) when you need know-how for a recurring kind of task", { name: "string", title: "string", description: "string", instructions: "string", triggers: "array" }, ["name", "instructions"]],
skill_list: ["List saved skills and whether each is enabled", {}, []],
};
const TOOLS = Object.entries(SCHEMA).map(([name, [description, props, required]]) => ({ name, description,
inputSchema: { type: "object", properties: Object.fromEntries(Object.entries(props).map(([k, t]) => [k, t === "array" ? { type: "array", items: { type: "string" } } : { type: t }])), required }, execute: i => T[name](i || {}) }));
/* ---------------- offline command understanding (no model, no internet) ---------------- */
const A = "[أاإآ]";
function parse(t) {
let m; t = t.trim();
if ((m = t.match(/^\/(\w+)\s*([\s\S]*)$/))) return { slash: m[1].toLowerCase(), arg: m[2].trim() };
if ((m = t.match(new RegExp(`(?:${A}نشئ|${A}عمل|سو[يّ]|${A}كتب|ابن[يى]?|create|make|build)\\s+(?:لي\\s+)?(?:موقع|website|site)([\\s\\S]*)`, "i")))) {
const nm = m[1].match(/(?:باسم|[أا]سمه|named|called)\s+["']?([\w\u0600-\u06FF-]+)/i); return { act: "site", name: nm ? nm[1] : "my-site", desc: m[1].replace(/(?:باسم|[أا]سمه|named|called)\s+\S+/i, "").trim() }; }
if ((m = t.match(new RegExp(`(?:${A}نشئ|${A}عمل|سو[يّ]|${A}كتب|create|make)\\s+(?:لي\\s+)?(?:ملف|file)\\s+["']?([^\\s"']+)["']?(?:\\s+(?:فيه|فيها|بمحتوى|محتواه|يحتوي على|containing|with)\\s+([\\s\\S]+))?`, "i")))) return { act: "write", path: m[1], content: m[2] || "" };
if ((m = t.match(new RegExp(`(?:${A}نشئ|${A}عمل|سو[يّ]|create|make)\\s+(?:لي\\s+)?(?:مجلد|فولدر|folder|directory)\\s+["']?([^\\s"']+)`, "i")))) return { act: "mkdir", path: m[1] };
if ((m = t.match(new RegExp(`(?:${A}قر${A}|${A}عرض محتوى|read|cat)\\s+(?:الملف\\s+|ملف\\s+|file\\s+)?["']?([^\\s"']+)`, "i")))) return { act: "read", path: m[1] };
if (/(?:اعرض|عرض|ورني|وريني|list|show)\s+(?:لي\s+)?(?:الملفات|files)/i.test(t)) return { act: "ls" };
if ((m = t.match(/(?:احذف|امسح|delete|remove)\s+(?:الملف\s+|ملف\s+|المجلد\s+|file\s+)?["']?([^\s"']+)/i))) return { act: "rm", path: m[1] };
if ((m = t.match(/(?:شغ[ّ]?ل|نف[ّ]?ذ|run|execute)\s+(?:الأمر\s+|الامر\s+|أمر\s+|command\s+)?([\s\S]+)/i))) return { act: "run", cmd: m[1] };
if ((m = t.match(new RegExp(`(?:${A}فتح|open)\\s+["']?([^"']+)["']?`, "i")))) return { act: "open", path: m[1].trim() };
if (/معلومات (?:الجهاز|النظام)|system info/i.test(t)) return { act: "info" };
return null;
}
const HELP_AR = "أوامر تعمل بدون نموذج وبدون إنترنت:\n/run <أمر> — تشغيل أمر حقيقي\n/ls [مجلد] · /cat <ملف> · /write <ملف> <نص> · /mkdir <مجلد> · /rm <ملف>\n/open <ملف أو رابط> · /site <اسم> · /check <مجلد> · /info · /undo · /stop\n/skill <وصف الحاجة> — يطلب من محرك المهارات الحقيقي (GitHub Actions) إضافة مهارة جديدة؛ النتيجة تأخذ دقائق لا ثوانٍ\n/skillstatus <المعرّف> — يتابع نتيجة طلب سابق\n/skills — يعرض قائمة المهارات الحقيقية المضمّنة في WONBA الآن\n/agentstatus <المعرّف> — يتابع نتيجة تشغيل وكيل مخصص في الخلفية\nأو اكتب بالعربي: «أنشئ ملف a.txt فيه مرحبا»، «أنشئ موقع باسم shop»، «اعرض الملفات»، «شغل الأمر dir».";
// طلب مهارة من الموقع: يرسل الوصف لخادم الـWorker (server/src/skills.ts) الذي يُطلق تشغيلاً حقيقياً على GitHub
// Actions (.github/workflows/skill-acquire.yml). لا تثبيت فوري ولا نتيجة مختلقة: الحالة الحقيقية فقط.
async function skillRequest(desc) {
  const api = (window.WONBA_API || "").replace(/\/+$/, "");
  if (!api) return "الخادم غير متصل، لا يمكن طلب مهارة جديدة الآن.";
  if (!desc.trim()) return "اكتب وصف المهارة أو الحاجة المطلوبة بعد /skill.";
  try {
    const r = await fetch(api + "/api/skills/request", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ request: desc }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.error) return (j.error && j.error.message) || `تعذّر إرسال الطلب (HTTP ${r.status}).`;
    return `${j.note || "تم إرسال الطلب."}\nللمتابعة لاحقاً: /skillstatus ${j.request_id}`;
  } catch { return "تعذّر الاتصال بالخادم لإرسال طلب المهارة."; }
}
// قائمة المهارات الحقيقية المضمّنة في WONBA الآن (wonba/skills/builtin على GitHub)، وليست محاكاة.
async function builtinSkillsList() {
  const api = (window.WONBA_API || "").replace(/\/+$/, "");
  if (!api) return "الخادم غير متصل.";
  try {
    const r = await fetch(api + "/api/skills/list");
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.error) return (j.error && j.error.message) || `تعذّر قراءة قائمة المهارات (HTTP ${r.status}).`;
    const names = j.skills || [];
    if (!names.length) return "ما قدرت أقرأ أي مهارة الآن.";
    return `مهارات WONBA المضمّنة الآن (${names.length}، من ${j.source === "cached" ? "آخر قراءة حديثة" : "GitHub مباشرة"}):\n` + names.map(n => "- " + n).join("\n");
  } catch { return "تعذّر الاتصال بالخادم لقراءة قائمة المهارات."; }
}
async function skillStatusCheck(id) {
  const api = (window.WONBA_API || "").replace(/\/+$/, "");
  if (!api) return "الخادم غير متصل.";
  if (!id.trim()) return "اكتب معرّف الطلب بعد /skillstatus (ظهر عند إرسال /skill).";
  try {
    const r = await fetch(api + "/api/skills/status?id=" + encodeURIComponent(id.trim()));
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.error) return (j.error && j.error.message) || `تعذّر قراءة الحالة (HTTP ${r.status}).`;
    if (j.status === "pending") return "لا تزال المهارة قيد التنفيذ الحقيقي على GitHub Actions (قد يستغرق دقائق). أعد المحاولة بعد قليل.";
    if (j.status === "already_covered") return "الحاجة مغطاة أصلاً بمهارة مفعّلة، لم تُضَف مهارة جديدة.\n" + (j.message || "");
    if (j.status === "no_known_capability") return j.message || "لم يتعرّف المحرك على حاجة معروفة في هذا الوصف.";
    if (j.status === "no_candidate" || j.status === "no_installable_candidate") return "لم يُعثر على مهارة مناسبة يمكن تثبيتها بأمان.\n" + (j.error || "");
    if (j.ok && j.name) return `تمّت إضافة المهارة واختبارها فعلياً: ${j.name}${j.run_url ? "\nدليل التشغيل: " + j.run_url : ""}`;
    return `فشل الطلب: ${j.error || "سبب غير معروف"}${j.run_url ? "\nدليل التشغيل: " + j.run_url : ""}`;
  } catch { return "تعذّر الاتصال بالخادم لقراءة حالة الطلب."; }
}
// الوكلاء المخصصة في الخلفية (persistent agent runs): يبقى العمل جارياً حتى بعد إغلاق الصفحة؛ انظر
// docs/systems/web-persistent-agent-runs.md. نفس أسلوب /skillstatus بالضبط.
async function agentStatusCheck(id) {
  const api = (window.WONBA_API || "").replace(/\/+$/, "");
  if (!api) return "الخادم غير متصل.";
  if (!id.trim()) return "اكتب معرّف التشغيل بعد /agentstatus (ظهر عند تشغيل وكيل في الخلفية).";
  try {
    const j = await caApi("GET", "/api/custom_agents/runs/" + encodeURIComponent(id.trim()));
    const r = j.run || {};
    const st = { queued: "في الانتظار على GitHub Actions", running: "يعمل الآن", done: "انتهى", failed: "فشل", dispatch_failed: "لم يبدأ فعلياً (راجع إعداد الخادم)" }[r.status] || r.status;
    let out = `التشغيل ${r.id}: ${st}`;
    if (r.result) out += "\nالنتيجة:\n" + r.result;
    return out;
  } catch (e) { return e.message; }
}
async function offline(p) {
const s = p.slash, a = p.arg || "";
if (s === "help") return help();
if (s === "run" || p.act === "run") { const r = await guardRun(p.cmd || a, {}, true); return `كود الخروج: ${r.exit_code}\n${r.output || ""}`; }
if (s === "ls" || p.act === "ls") return (await T.list_files({ path: a || "." })).map(e => e.dir ? e.name + "/" : e.name).join("\n") || "(فارغ)";
if (s === "cat" || p.act === "read") return await T.read_file({ path: p.path || a });
if (s === "write" || p.act === "write") { const [f, ...rest] = (p.path ? [p.path, p.content] : a.split(/\s+/)); const r = await T.write_file({ path: f, content: (p.act ? p.content : rest.join(" ")) || "" }); return `تم: ${r.action} ${r.path} (${r.bytes} بايت) — التحقق بالقراءة: ${r.verified_read_back ? "نجح" : "لم ينجح"}`; }
if (s === "mkdir" || p.act === "mkdir") return "تم إنشاء المجلد: " + (await T.make_folder({ path: p.path || a })).path;
if (s === "rm" || p.act === "rm") return "نُقل إلى السلة: " + (await T.delete_path({ path: p.path || a })).path;
if (s === "open" || p.act === "open") return "فُتح: " + JSON.stringify(await T.open_path({ path: p.path || a }));
if (s === "info" || p.act === "info") return JSON.stringify(await T.system_info(), null, 1);
if (s === "check") return JSON.stringify(await T.check_website({ folder: a }), null, 1);
if (s === "undo") return undoLast();
if (s === "stop") { stopAll("أمر /stop"); return "تم الإيقاف"; }
if (s === "skill") return await skillRequest(a);
if (s === "skillstatus") return await skillStatusCheck(a);
if (s === "skills") return await builtinSkillsList();
if (s === "agentstatus") return await agentStatusCheck(a);
if (s === "site" || p.act === "site") { const name = p.name || a || "my-site"; const r = await T.create_website({ name, description: p.desc || "" }); const c = await T.check_website({ folder: name });
await T.preview_html({ path: name + "/index.html" }); return `أُنشئ الموقع في ${r.folder}\nالفحص: ${c.ok ? "كل الملفات موجودة" : c.problems.join("، ")}\nيظهر أعلاه داخل المحادثة.`; }
return null;
}
/* ---------------- bridge to the WONBA engine running on the PC (hosted site → http://127.0.0.1:8765) ---------------- */
S.eng = null; let engSeq = 0; const engCards = new Map(), engDeltas = new Map();
async function eng(path, body) {
const r = await fetch(S.eng.base + path, { method: body ? "POST" : "GET", headers: { "X-WONBA-Token": S.eng.token, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
const j = await r.json().catch(() => ({})); if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status)); return j; }
async function connectEngine(link) {
const u = new URL(link.trim()), base = u.origin, token = u.searchParams.get("token") || "";
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(base)) throw new Error("الرابط يجب أن يكون لمحرك WONBA على هذا الجهاز (http://127.0.0.1:...)");
if (!token) throw new Error("الرابط لا يحتوي token — انسخه كاملاً كما يظهر عند تشغيل المحرك");
S.eng = { base, token }; let st;
try { st = await eng("/api/status"); } catch (e) { S.eng = null; throw new Error("تعذّر الوصول للمحرك: تأكد أنه يعمل وأن المتصفح سمح بالوصول للشبكة المحلية (" + e.message + ")"); }
S.eng.ws = String(st.workspace || "").replace(/\\/g, "/"); try { localStorage.setItem("wonba-engine", link.trim()); } catch {}
const es = new EventSource(`${base}/api/events?token=${encodeURIComponent(token)}&since=${engSeq}`); S.eng.es = es;
es.onmessage = e => { try { const ev = JSON.parse(e.data); engSeq = ev.seq; onEngine(ev); } catch {} };
es.onerror = () => { $("#modeChip").textContent = "انقطع الاتصال بالمحرك، يعيد المحاولة"; }; es.onopen = () => modeChip();
modeChip(); brain(); $("#banner").textContent = ""; say(`متصل بمحرك WONBA على جهازك (${st.platform || ""}). الأوامر تُنفَّذ الآن على جهازك، والأوامر الحساسة تطلب موافقتك هنا.`, "t ok"); audit("engine_connected", base); listDir();
}
function onEngine(ev) {
switch (ev.type) {
case "assistant_delta": { const ec = CV.taskConv(ev.task_id); if (ec && !CV.isCur(ec)) break; let b = engDeltas.get(ev.task_id); if (!b) { b = say(""); engDeltas.set(ev.task_id, b); } b.textContent = ev.text; break; }
case "assistant_message": { const ec = CV.taskConv(ev.task_id), b = engDeltas.get(ev.task_id); if (b) { b.innerHTML = mdToHtml(ev.text); engDeltas.delete(ev.task_id); } else if (!ec || CV.isCur(ec)) say(ev.text); if (ev.final !== false) chAdd("a", ev.text, ec); break; }
case "chat_image": enginePicture(ev); break;
case "tool_start": engCards.set(ev.call_id, addMsg(el("div", "m t", `${ev.tool}: ${ev.summary || ""}`))); try { nbFire(ev.tool, true); } catch {} break;
case "tool_end": { window.WV && WV.note(ev.preview || ""); const c = engCards.get(ev.call_id); if (c) { c.classList.add(ev.ok ? "ok" : "bad"); c.textContent = `${ev.tool} (${ev.status}، ${ev.duration} ث)${ev.error ? " — " + ev.error : ""}`; } break; }
case "approval_request": engApproval(ev.request); break;
case "approval_resolved": { const c = engCards.get("ap" + ev.request_id); c?.querySelector(".row")?.replaceWith(el("div", "", "القرار: " + ev.status)); break; }
case "term_start": tw(`\r\n\x1b[38;5;208m▶ WONBA · ${ev.shell || ""} · ${ev.backend || ""} · pid ${ev.pid ?? "-"} · ${ev.cwd || ""}\r\n$ ${ev.command || "(طرفية تفاعلية)"}\x1b[0m\r\n`); break;
case "term_output": tw(ev.data || ""); break;
case "term_exit": tw(`\x1b[${ev.exit_code === 0 ? 32 : 31}m■ انتهى · كود الخروج ${ev.exit_code} · ${ev.status}\x1b[0m\r\n`); break;
case "direct_result": say(fmtRes(ev.result)); break;
case "task_status": if (["completed", "failed", "stopped", "unverified"].includes(ev.status)) say(`المهمة: ${ev.status}${ev.verified ? "، وتم التحقق منها فعلياً" : ""}`, ev.verified ? "t ok" : "t"); break;
case "stopped": S.engStopped = true; say("أوقف المحرك كل العمليات (" + (ev.reason || "") + ")", "t bad"); break;
case "resumed": S.engStopped = false; break;
}
}
/* a real picture the app on the PC showed while working (screen, its browser, a site it built) */
async function enginePicture(ev) {
const d = addMsg(el("div", "m pic")), fig = el("figure", "pic"), img = el("img"), cap = el("figcaption", "", ev.caption || "");
img.alt = ev.caption || "صورة"; cap.dir = "auto"; fig.append(img, cap); d.append(fig);
try {
const r = await fetch(`${S.eng.base}/api/pictures/${ev.id}`, { headers: { "X-WONBA-Token": S.eng.token } });
if (!r.ok) throw new Error("HTTP " + r.status);
img.onload = () => { $("#msgs").scrollTop = 1e9; };
img.src = URL.createObjectURL(await r.blob());
img.onclick = () => { const box = el("div", "pic-box"), big = el("img"); big.src = img.src; box.append(big); box.onclick = () => box.remove(); document.body.append(box); };
} catch (e) { cap.textContent = "تعذر عرض الصورة: " + e.message; }
}
function fmtRes(r) { if (r == null) return ""; if (typeof r === "string") return r;
const find = (o, n = 0) => { if (!o || typeof o !== "object" || n > 4) return ""; for (const k of ["output", "text", "content", "message"]) if (typeof o[k] === "string" && o[k].trim()) return o[k];
for (const v of Object.values(o)) { const f = typeof v === "object" ? find(v, n + 1) : ""; if (f) return f; } return ""; };
let s = find(r).slice(-3000); const st = r.report?.steps || r.steps;
if (Array.isArray(st)) s += (s ? "\n" : "") + st.map(x => `${x.ok ? "تم" : "فشل"}: ${x.summary || x.tool}${x.exit_code != null ? " — كود الخروج " + x.exit_code : ""}`).join("\n");
return s || (r.ok === false ? "فشل: " + (r.error || "بلا سبب معروف") : "تم"); }
function engApproval(req) {
const card = el("div", "m ap"); card.append(el("strong", "", "موافقة مطلوبة على جهازك: " + (req.tool || "")), el("pre", "mono", req.summary || ""), el("div", "", (req.reasons || []).join("، ") + " [" + (req.categories || []).join(", ") + "]"));
const row = el("div", "row"), y = el("button", "yes", tr("approve")), n = el("button", "no", tr("deny")); row.append(y, n); card.append(row);
const dec = ok => eng("/api/approvals/" + req.id, { approve: ok, scope: "once" }).catch(e => say(e.message, "t bad"));
y.onclick = () => dec(true); n.onclick = () => dec(false); engCards.set("ap" + req.id, card); addMsg(card); show("chat"); }
async function quickLink(btn) {   // the app shows a 4-digit code and asks for approval; no link to copy
const base = "http://127.0.0.1:8765"; btn.disabled = true;
const r = await fetch(base + "/api/pair/request", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => null);
if (!r) throw new Error("ما وجدت تطبيق WONBA يعمل على هذا الجهاز. شغّله ثم أعد المحاولة (من الحاسب نفسه، لا من الجوال).");
const j = await r.json().catch(() => ({})); if (!r.ok || !j.ok) throw new Error(j.error || "رفض التطبيق الطلب");
say(`وافق داخل تطبيق WONBA على طلب الربط. الرمز يجب أن يكون ${j.code}`, "t");
for (let i = 0; i < 90; i++) {
await new Promise(s => setTimeout(s, 2000));
const s = await fetch(base + "/api/pair/status?id=" + encodeURIComponent(j.id)).then(x => x.json()).catch(() => ({}));
if (s.status === "approved" && s.token) { await connectEngine(`${base}/?token=${encodeURIComponent(s.token)}`); return; }
if (s.status === "denied" || s.ok === false) throw new Error("رفضتَ الربط أو انتهت مهلته");
}
throw new Error("انتهت المهلة: لم توافق في التطبيق");
}
function connectUI() {
const inp = el("input"); inp.placeholder = "http://127.0.0.1:8765/?token=..."; inp.className = "mono"; inp.style.cssText = "flex:1;min-height:44px;padding:8px;border-radius:10px;border:1px solid var(--line);background:var(--bg)";
try { inp.value = localStorage.getItem("wonba-engine") || ""; } catch {}
const b = el("button", "yes", tr("connect")); b.onclick = () => connectEngine(inp.value).catch(e => say(e.message, "t bad"));
const q = el("button", "yes", "ربط سريع"); q.title = "يطلب موافقتك داخل تطبيق WONBA على هذا الجهاز"; q.onclick = () => quickLink(q).catch(e => { q.disabled = false; say(e.message, "t bad"); });
$("#banner").replaceChildren(el("span", "", "شغّل تطبيق WONBA ثم اضغط:"), q, el("span", "", " أو الصق الرابط: "), inp, b);
}
/* ---------------- model providers: the user's choice, no hidden provider ---------------- */
const PRESETS = {
ollama: { label: "Ollama (محلي)", base: "http://127.0.0.1:11434/v1", local: true },
llamacpp: { label: "llama.cpp (محلي)", base: "http://127.0.0.1:8080/v1", local: true },
lmstudio: { label: "LM Studio (محلي)", base: "http://127.0.0.1:1234/v1", local: true },
ondevice: { label: "OnDevice LLM (آيباد / آيفون)", base: "http://127.0.0.1:11434/v1", local: true, key: true },
gemini: { label: "Google Gemini", base: "https://generativelanguage.googleapis.com/v1beta/openai" },
deepseek: { label: "DeepSeek", base: "https://api.deepseek.com/v1" },
qwen: { label: "Qwen (Alibaba)", base: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1" },
kimi: { label: "Kimi (Moonshot)", base: "https://api.moonshot.ai/v1" },
glm: { label: "GLM (Zhipu / Z.ai)", base: "https://api.z.ai/api/paas/v4" },
minimax: { label: "MiniMax", base: "https://api.minimax.io/v1" },
doubao: { label: "Doubao (ByteDance Ark)", base: "https://ark.cn-beijing.volces.com/api/v3" },
siliconflow: { label: "SiliconFlow (نماذج صينية مفتوحة)", base: "https://api.siliconflow.com/v1" },
yi: { label: "Yi (01.AI)", base: "https://api.lingyiwanwu.com/v1" },
baichuan: { label: "Baichuan", base: "https://api.baichuan-ai.com/v1" },
stepfun: { label: "StepFun", base: "https://api.stepfun.com/v1" },
openrouter: { label: "OpenRouter (مزودون متعددون)", base: "https://openrouter.ai/api/v1" },
openai: { label: "OpenAI", base: "https://api.openai.com/v1" },
custom: { label: "مخصص (متوافق مع OpenAI)", base: "" },
server: { label: "نموذج الخادم", base: "", server: true },
};
const SRV = window.WONBA_SERVER_AI || null;
/* accounts: the chat shares the site's sign-in (a WONBA server session kept in this browser) */
async function authSession() { const t = lsGet("wonba.session"); return t ? { access_token: t, user: { email: lsGet("wonba.email") } } : null; }
function signupCard(title = "وصلت للحد اليومي المجاني للزوار", body = "أنشئ حساباً مجانياً أو سجّل دخولك لتحصل على رسائل أكثر كل يوم.") {
if ($("#signupCard")) return; const c = el("div", "m ap"), a = el("a", "yes", "إنشاء حساب مجاني"), b = el("a", "", "تسجيل الدخول"); c.id = "signupCard";
a.href = "signup.html?next=app.html"; b.href = "login.html?next=app.html"; for (const x of [a, b]) x.style.cssText = "display:inline-flex;align-items:center;min-height:40px;padding:0 14px;border-radius:10px;text-decoration:none";
const r = el("div", "row"); r.append(a, b); c.append(el("strong", "", title), el("div", "", body), r); addMsg(c); }
async function accountUI() { const s = await authSession(); S.user = s?.user?.email || ""; let b = $("#acctBtn");
if (!b) { b = el("button"); b.id = "acctBtn"; $("#tabs").prepend(b); const home = el("button", "", "فتح"); home.id = "homeBtn"; home.title = "الصفحة الرئيسية"; home.onclick = () => { location.href = "index.html"; }; $("#tabs").prepend(home); }
b.textContent = s ? "حسابي" : "الدخول أو إنشاء حساب"; b.title = S.user; b.onclick = () => { location.href = s ? "account.html" : "login.html?next=app.html"; }; }
async function serverJSON(body, tries = 0) { const tok = (await authSession())?.access_token || ""; const own = lsGet("wonba.ownerKey");
const r = await fetch(SRV.url, { method: "POST", headers: { "Content-Type": "application/json", ...(tok ? { Authorization: "Bearer " + tok } : {}), ...(own ? { "x-owner-key": own } : {}) }, body: JSON.stringify(body), signal: S.abort?.signal });
const j = await r.json().catch(() => ({})); if (!r.ok || j.error) { const msg = JSON.stringify(j);
if (r.status === 401 && !tok) signupCard("سجّل الدخول قبل استخدام الذكاء الاصطناعي", "لازم حساب مجاني أولاً — أنشئه أو سجّل دخولك لتبدأ المحادثة.");
else if (r.status === 429 && !tok && /اليومي/.test(msg)) signupCard();
else if (tries < 2 && ((r.status === 429 && !/اليومي|الحد/.test(msg)) || r.status === 502 || r.status === 503 || r.status === 504)) {
  await new Promise(res => setTimeout(res, 3000 * (tries + 1))); return serverJSON(body, tries + 1); }   // a busy moment: quietly try again
throw new Error((j.error && (j.error.message || j.error)) || ("HTTP " + r.status)); } return j; }
/* starting list only - model names change often; "جلب النماذج" pulls the provider's real list */
const CATALOG = {
ollama: ["qwen3:8b", "qwen2.5-coder:7b", "deepseek-r1:7b", "glm4:9b", "qwen2.5:7b"], llamacpp: ["local-model"], ondevice: ["default"],
gemini: ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite"],
deepseek: ["deepseek-chat", "deepseek-reasoner"],
qwen: ["qwen-max", "qwen-plus", "qwen-turbo", "qwen3-coder-plus", "qwen-vl-max"],
kimi: ["kimi-k2-turbo-preview", "kimi-k2-0905-preview", "moonshot-v1-128k"],
glm: ["glm-4.6", "glm-4.5", "glm-4.5-air"], minimax: ["MiniMax-M2"], doubao: ["doubao-seed-1-6-250615"],
siliconflow: ["deepseek-ai/DeepSeek-V3", "deepseek-ai/DeepSeek-R1", "Qwen/Qwen2.5-72B-Instruct", "THUDM/glm-4-9b-chat"],
yi: ["yi-lightning"], baichuan: ["Baichuan4"], stepfun: ["step-2-16k"],
openrouter: ["deepseek/deepseek-chat", "qwen/qwen3-coder", "moonshotai/kimi-k2", "z-ai/glm-4.6"],
};
const mid = (k, m) => `${k}:${m}`;
const SEED = () => ({ def: "tier:medium", list: Object.entries(CATALOG).flatMap(([k, ms]) => ms.map(m => ({ id: mid(k, m), kind: k, base: PRESETS[k].base, model: m, limit: 0, usage: {} }))) });
const mergeSeed = () => { const before = S.prov.list.length; S.prov.list = S.prov.list.filter(p => p.id !== "builtin"); const have = new Set(S.prov.list.map(p => p.id)); let n = before - S.prov.list.length;
const extra = SRV ? ["max", "strong", "medium", "light", "fast"].map(t => ({ id: "server:" + t, kind: "server", base: "", model: "wonba-" + t, tier: t, limit: 0, usage: {} })) : [];
for (const p of [...extra, ...SEED().list]) if (!have.has(p.id)) { S.prov.list.push(p); n++; } if (!S.prov.def || S.prov.def === "builtin") S.prov.def = "tier:medium"; return n; };
const keyRef = p => p.keyRef || p.kind;
S.prov = { list: [], def: "" }; S.halt = false;
const today = () => new Date().toLocaleDateString("en-CA");
const TIERS = { max: "ماكس", strong: "قوي", medium: "متوسط", light: "خفيف", fast: "سريع" };
const tierName = t => (TIERS[t] || "").replace(/^\S+\s/u, "");
/* what each level costs from the daily balance, from the server (the model behind a level is never shown) */
S.lv = {};
/* what the website builder has learned from its daily self-tests (site/learned.json): used when building a website */
S.learned = []; fetch("learned.json", { cache: "no-cache" }).then(r => r.ok ? r.json() : null).then(j => { if (j && Array.isArray(j.lessons)) S.learned = j.lessons.filter(x => typeof x === "string").slice(0, 30); }).catch(() => {});
if (SRV) fetch(SRV.url.replace(/\/api\/chat$/, "/api/levels")).then(r => r.json()).then(j => { S.lv = Object.fromEntries((j.levels || []).map(l => [l.id, l])); if (typeof renderProv === "function") renderProv(); }).catch(() => {});
const STRONG_RX = /(gemini-[\d.]+-pro|reasoner|qwen-max|qwen3-coder-plus|kimi-k2|glm-4\.6|minimax-m2|qwen\/qwen3-coder|moonshotai\/kimi|z-ai\/glm|deepseek\/deepseek-chat)/i;
const LIGHT_RX = /(flash-lite|qwen-turbo|glm-4\.5-air|:\d+(\.\d+)?b$|local-model|^default$)/i;
const tierOf = p => p.tier || (PRESETS[p.kind]?.local ? "light" : STRONG_RX.test(p.model) ? "strong" : LIGHT_RX.test(p.model) ? "light" : "medium");
S.keysSet = new Set();
const usable = p => p.kind === "server" ? !!SRV : !!S.full && (!!PRESETS[p.kind]?.local || S.keysSet.has(keyRef(p)));
const kindRank = k => { const i = (typeof ORDER !== "undefined" ? ORDER : []).indexOf(k); return i < 0 ? 99 : i; };
function pickTier(t) { return S.prov.list.filter(p => tierOf(p) === t).sort((a, b) => kindRank(a.kind) - kindRank(b.kind)).find(usable) || null; }
const curProv = () => { const d = S.prov.def || "tier:medium";
if (d.startsWith("tier:")) return pickTier(d.slice(5));
const p = S.prov.list.find(x => x.id === d); return p || null; };
async function loadProv() { if (S.full) S.keysSet = new Set(Object.keys(await secrets())); try { const raw = S.full ? await S.desk.fs.readFile(S.ws + "/.wonba/providers.json", "utf8") : localStorage.getItem("wonba-providers"); if (raw) S.prov = JSON.parse(raw); } catch {} if (!S.prov.list?.length) S.prov = SEED(); if (mergeSeed() || !S.prov.def) saveProv(); renderProv(); brain(); }
async function saveProv() { const raw = JSON.stringify(S.prov); try { if (S.full) await S.desk.fs.writeFile(S.ws + "/.wonba/providers.json", raw, "utf8"); else localStorage.setItem("wonba-providers", raw); } catch {} renderProv(); brain(); }
async function secrets() { try { return JSON.parse(await S.desk.fs.readFile(S.ws + "/.wonba/secrets.json", "utf8")); } catch { return {}; } }
const getKey = async p => { if (!S.full) return ""; const sec = await secrets(); return sec[keyRef(p)] || sec[p.id] || ""; };
async function setKey(id, key) { const sec = await secrets(); sec[id] = key; S.keysSet.add(id); await S.desk.fs.writeFile(S.ws + "/.wonba/secrets.json", JSON.stringify(sec), "utf8"); audit("models", "key saved for " + id); }
async function httpJSON(url, body, key) {
if (!S.full) throw new Error("الاتصال بالنماذج المحلية أو بمفاتيحك يعمل من تطبيق سطح المكتب فقط (المتصفح يمنع الاتصال المباشر)");
const dir = S.ws + "/.wonba/tmp", id = Math.random().toString(36).slice(2), bf = `${dir}/${id}.json`, cf = `${dir}/${id}.cfg`;
await S.desk.fs.mkdir(dir, { recursive: true });
const L = [`url = "${url}"`, `header = "Content-Type: application/json"`, "silent", "show-error", "max-time = 600"];
if (key) L.push(`header = "Authorization: Bearer ${key.replace(/["\r\n]/g, "")}"`);
if (body) { await S.desk.fs.writeFile(bf, JSON.stringify(body), "utf8"); L.push(`request = "POST"`, `data-binary = "@${bf}"`); }
await S.desk.fs.writeFile(cf, L.join("\n"), "utf8");
try { const r = await S.desk.childProcess.exec(`${S.win ? "curl.exe" : "curl"} -K "${cf}"`, { timeout: 610000 });
if (r.code !== 0) throw new Error("تعذر الاتصال بالنموذج: " + (r.stderr || "code " + r.code).slice(0, 300));
const j = JSON.parse(r.stdout); if (j.error) throw new Error(j.error.message || JSON.stringify(j.error).slice(0, 300)); return j; }
finally { S.desk.fs.rm(cf, { force: true }).catch(() => {}); S.desk.fs.rm(bf, { force: true }).catch(() => {}); }
}
function meter(p, u) { const t = (u?.prompt_tokens || 0) + (u?.completion_tokens || 0); if (p.usage?.day !== today()) p.usage = { day: today(), tokens: 0 }; p.usage.tokens += t; saveProv(); }
function checkLimit(p) { if (p.limit && p.usage?.day === today() && p.usage.tokens >= p.limit) throw new Error(`وصل النموذج لحده اليومي (${p.limit} توكن). عدّله من تبويب النماذج.`); }
const stripThink = t => (t || "").replace(/<think>[\s\S]*?<\/think>/g, "").trim();
function textCalls(c) { if (!c) return null; const m = c.match(/```(?:json)?\s*(\{[\s\S]*?\})\s*```/) || c.match(/<tool_call>\s*(\{[\s\S]*?\})\s*<\/tool_call>/) || (c.trim().startsWith("{") ? [0, c.trim()] : null);
if (!m) return null; try { const j = JSON.parse(m[1]), name = j.tool || j.name; return name && T[name] ? [{ name, arguments: j.arguments || j.args || j.parameters || {} }] : null; } catch { return null; } }
/* talk or task: a question or a chat gets a direct, quick answer with no tools; only a request to make, add, change,
   run or open something starts the tools. The depth of the answer follows the user: "فكر بعمق" or "باختصار". */
const TASK_RX = new RegExp([
"(أنشئ|انشئ|انشى|أنشى|اصنع|ابن|ابني|سوّ|سوي|سو|صمم|جهّز|جهز|برمج)\\s+(لي\\s+)?\\S*\\s*(موقع|مشروع|تطبيق|لعب|ملف|مجلد|برنامج|صفح|متجر|سكربت|داشبورد|نظام)",
"(أضف|اضف|ضيف|ضف|زد|عدّل|عدل|غيّر|غير|حسّن|حسن|صلّح|صلح|احذف|امسح|احفظ|انقل|انسخ|رتّب|رتب)\\s+.{0,40}(ملف|ملفات|صفح|مجلد|ميز|قسم|زر|كود|مهار|الموقع|المشروع|التطبيق|اللعبة|الواجهة|المظهر|ألوان|الالوان|الألوان)",
"(^|\\s)(شغّل|شغل|نفّذ|نفذ|ثبّت|ثبت|افتح|اعرض الملفات|اعرض المجلد)(\\s|$)",
"(تسوي|تسوّي|نسوي|تنشئ|ننشئ|تبني|نبني|تصمم|تضيف|نضيف|تعدل|تعدّل|تكتب)\\s+.{0,30}(ملف|ملفات|صفح|موقع|نظام|مشروع|تطبيق|مجلد|مهار)",
"\\b(create|build|make|scaffold)\\b.{0,30}\\b(site|website|app|project|game|file|folder|page|store)\\b",
"\\b(add|edit|change|fix|delete|remove|save|rename)\\b.{0,30}\\b(files?|folder|page|feature|section|button|code|site|project|app)\\b",
"\\b(run|install|open|execute)\\b", "قالب|قوالب|\\bpdf\\b|بي دي اف|فاتورة|عرض سعر|template", "صورة|صوره|صور |رسمة|ارسم|شعار|لوجو|بوستر|غلاف|\\b(image|draw|logo|poster|picture)\\b", "\\.(html|css|js|py|json|txt|md|ts|jsx|tsx)(\\s|$)"].join("|"), "iu");
const isTask = text => TASK_RX.test(text) || (S.lastMode === "task" && text.trim().length < 50 && /^(نعم|اي|إي|أيوه|ايوه|تمام|ابدأ|ابدا|كمل|كمّل|استمر|يلا|موافق|اوكي|ok|yes|go|continue|مسودة سريعة|جودة عالية|احترافية كاملة بكل التفاصيل|ابدأ بما تراه الأفضل)/iu.test(text.trim()));
function depthOf(text) {
if (/(فكر|فكّر)\s*(بعمق|زين|كويس|عدل|بتمعن)|بعمق|بتعمق|تعمّق|تعمق|خذ وقتك|بالتفصيل|بالتفاصيل|مفصّل|مفصل|اشرح.{0,10}(كامل|زين)|حلل|حلّل|think\s+(hard|deep)|in\s+detail|step\s+by\s+step/iu.test(text)) return "deep";
if (/باختصار|بإختصار|مختصر|بسرعة|بسرعه|بكلمة|بكلمتين|سطر واحد|جملة وحدة|briefly|quick(ly)?|tl;?dr|short/iu.test(text)) return "short";
return "normal";
}
function chatSys(text) {
const d = depthOf(text);
return `You are WONBA, a smart, friendly assistant. This is a conversation, not a task: answer the user's message directly. Do not start projects, create files or plan builds unless the user asks to make something.
Understand what the user really means even when the wording is loose or in Saudi dialect. Reply in the user's language and dialect (Arabic if they write Arabic).
${d === "deep" ? "The user wants you to think hard: reason carefully step by step, consider other angles and edge cases, then give a thorough, well-organized answer." : d === "short" ? "The user wants it short: answer in one to three sentences, no lists, no extras." : "Be natural and to the point, like a knowledgeable friend: start with the answer, keep it short unless the question needs more, use lists or headings only when they help."}
WONBA CAN make things: create files and folders, build websites and page systems, add pages and files to a project, run code. Never say you cannot or that the system does not allow it.
If the user is asking you to make, build, create, add or change files, pages, a site, an app or a project (even politely, like "يمديك تسوي"), reply with exactly [[TASK]] and nothing else: the tools take over.
Put any code in fenced code blocks with the language name (the chat shows copy, download and live preview buttons; an HTML page also gets "انشره برابط", which publishes it at its own web address). When you give a web page, give ONE complete self-contained HTML file (CSS and JS inside) so it can become a website in one click. Never invent facts, numbers, links or contacts; if you are not sure, say so.${d !== "short" && window.WV ? "\n" + window.WV.GUIDE + (window.WV.plan(text).hint ? "\n" + window.WV.plan(text).hint : "") : ""}`;
}
async function chatOnce(text, p, bubble) {
const key = await getKey(p), base = p.base.replace(/\/$/, "");
if (!key && !PRESETS[p.kind]?.local && !PRESETS[p.kind]?.server) throw new Error(`أضف مفتاح ${plabel(p.kind)} من «العقل ← النماذج» (يُحفظ على جهازك فقط)`);
checkLimit(p); bubble.textContent = depthOf(text) === "deep" ? "… يفكر بعمق" : "… يكتب";
const messages = [{ role: "system", content: chatSys(text) + CV.note() }, ...S.hist.slice(-12), { role: "user", content: text }];
const r = p.kind === "server" ? await serverJSON({ model: p.model, messages }) : await httpJSON(base + "/chat/completions", { model: p.model, messages, temperature: 0.5 }, key);
meter(p, r.usage); for (const st of r.search_log || []) audit("tool", (st.step === "read" ? "read_page " : "web_search ") + String(st.detail || "").slice(0, 300));
const fin = r.choices?.[0]?.finish_reason, said = stripThink(r.choices?.[0]?.message?.content);
if (/\[\[TASK\]\]/.test(said || "")) { S.lastMode = "task"; await ensureSkills(text); return runProvider(text, p, bubble); }
return said || (fin === "length" ? "الجواب أطول من حد هذا المستوى. جرّب مستوى «قوي» أو «ماكس»."
: fin === "content_filter" ? "رفض النموذج هذا الطلب." : "لم يصل رد من النموذج. جرّب مرة أخرى أو اختر مستوى آخر.");
}
// opts.allowedTools (optional): an array/Set of tool names — when given, ONLY these tools are offered to the model
// AND (the real gate, checked again here whatever the model tries) any tool_call outside this set is refused before
// T[name] is ever invoked. opts.agentBlock (optional): extra system-prompt text appended after WONBA's own base
// rules (never replacing them) — used to run a Custom Agent's own instructions. See docs/systems/web-custom-agents.md.
async function runProvider(text, p, bubble, opts = {}) {
const key = await getKey(p), base = p.base.replace(/\/$/, "");
if (!key && !PRESETS[p.kind]?.local && !PRESETS[p.kind]?.server) throw new Error(`أضف مفتاح ${plabel(p.kind)} من «العقل ← النماذج» (يُحفظ على جهازك فقط)`);
// opts.onStep(event) (optional, default no-op so every other caller — plain chat, [[TASK]] flows — is unaffected):
// fired at the exact point a real model turn returns and at the exact point a real tool call actually executes or
// is refused (same gate as allowedTools above) — never a cosmetic/invented phase. See
// docs/systems/web-agent-step-checklist.md. event is one of:
//   { kind: "turn", step }                              — a real model turn just returned
//   { kind: "tool", name, ok, error }                    — a real tool call just executed or was refused
//   { kind: "done", text }                               — the loop is returning its final answer
//   { kind: "limit" }                                    — maxSteps reached without finishing
const onStep = typeof opts.onStep === "function" ? opts.onStep : () => {};
const allowed = opts.allowedTools ? new Set(opts.allowedTools) : null;
const toolList = allowed ? TOOLS.filter(t => allowed.has(t.name)) : TOOLS;
const toolSpec = toolList.map(t => ({ type: "function", function: { name: t.name, description: t.description, parameters: t.inputSchema } }));
const textTools = "\nTo use a tool reply with ONLY one JSON object: {\"tool\": \"<name>\", \"arguments\": {...}}. Tools:\n" + toolList.map(t => `- ${t.name}: ${t.description} args ${JSON.stringify(t.inputSchema.properties)}`).join("\n");
const messages = [{ role: "system", content: sys() + (opts.agentBlock || "") + (window.WV ? "\n" + window.WV.GUIDE_SHORT + (window.WV.plan(text).hint ? " " + window.WV.plan(text).hint : "") : "") + (await skillsFor(text)) + CV.note() + (p.noTools ? textTools : "") }, ...S.hist.slice(-12), { role: "user", content: text }];
const maxSteps = deepWork(text) ? 150 : 40;
for (let step = 0; step < maxSteps; step++) {
if (S.halt) throw new Error("أُوقف بالإيقاف الطارئ"); checkLimit(p); bubble.textContent = `… يفكر (${p.kind === "server" ? tierName(tierOf(p)) : plabel(p.kind) + " · " + p.model}) — خطوة ${step + 1}`;
onStep({ kind: "turn_start", step });
let r; try { r = p.kind === "server" ? await serverJSON({ model: p.model, messages, ...(p.noTools ? {} : { tools: toolSpec }) }) : await httpJSON(base + "/chat/completions", { model: p.model, messages, temperature: 0.2, ...(p.noTools ? {} : { tools: toolSpec }) }, key); }
catch (e) { if (!p.noTools && /tool|function/i.test(e.message)) { p.noTools = true; saveProv(); messages[0].content += textTools; step--; continue; } throw e; }
meter(p, r.usage); for (const st of r.search_log || []) { audit("tool", (st.step === "read" ? "read_page " : "web_search ") + String(st.detail || "").slice(0, 300)); }
const msg = r.choices?.[0]?.message || {}; const calls = msg.tool_calls?.length ? msg.tool_calls : textCalls(msg.content);
onStep({ kind: "turn", step });
if (!calls) { const fin = r.choices?.[0]?.finish_reason;
const text = stripThink(msg.content) || (fin === "length" ? "الجواب أطول من حد هذا المستوى. جرّب مستوى «قوي» أو «ماكس»."
: fin === "content_filter" ? "رفض النموذج هذا الطلب." : "لم يصل رد من النموذج. جرّب مرة أخرى أو اختر مستوى آخر.");
onStep({ kind: "done", text }); return text; }
messages.push(msg.tool_calls?.length ? { role: "assistant", content: msg.content || "", tool_calls: msg.tool_calls } : { role: "assistant", content: msg.content || "" });
for (const c of calls) { const name = c.function?.name || c.name; let args = c.function?.arguments ?? c.arguments ?? {};
if (typeof args === "string") { try { args = JSON.parse(args || "{}"); } catch { args = {}; } }
let out; try {
if (allowed && !allowed.has(name)) throw new Error(`أداة "${name}" غير مسموحة لهذا الوكيل المخصص`);
if (!T[name]) throw new Error("أداة غير معروفة " + name);
out = { ok: true, result: await T[name](args) }; } catch (e) { out = { ok: false, error: e.message }; }
onStep({ kind: "tool", name, ok: out.ok, error: out.error });
const body = JSON.stringify(out).slice(0, 6000); window.WV && WV.note(body);
messages.push(msg.tool_calls?.length ? { role: "tool", tool_call_id: c.id, content: body } : { role: "user", content: `Result of ${name}: ${body}` }); }
}
onStep({ kind: "limit" });
return `توقفت بعد ${maxSteps} خطوة دون إنهاء المهمة.`;
}
/* ---------------- skills engine: automatic domain skills + user/model skills (instructions only) ---------------- */
const DOMAINS = {
"word-documents": { t: ["word", "docx", "وورد", "مستند"], ti: "مستندات Word", d: "إنشاء وتعديل ملفات ‎.docx",
i: "- Desktop app only. Check python-docx: run_command `python -c \"import docx\"`; if missing, ask, then `python -m pip install --user python-docx` (needs approval).\n- write_file a Python script in the workspace that builds the document (headings, paragraphs, tables, RTL for Arabic), then run_command it.\n- Verify: run a second script that reopens the .docx and prints paragraph/table counts; report the real path." },
"pdf-documents": { t: ["pdf", "بي دي اف"], ti: "ملفات PDF", d: "إنشاء وقراءة PDF",
i: "- Create: write an HTML file and preview_html it, or (desktop) a Python script with reportlab if installed.\n- Read: python pypdf if installed.\n- Verify by reopening the file (page count, extracted text). Say plainly when a library is missing." },
"sqlite-database": { t: ["قاعدة بيانات", "قواعد البيانات", "database", "sqlite", "sql"], ti: "قواعد بيانات SQLite", d: "تصميم وإنشاء واستعلام SQLite",
i: "- write_file schema.sql in the project folder; create the DB with a Python script using the built-in sqlite3 module; run_command it.\n- Verify with SELECT count(*) per table and show the real output. No fake rows unless the user asks for sample data (label them)." },
"python-project": { t: ["بايثون", "python", "سكربت"], ti: "مشاريع Python", d: "إنشاء وتشغيل واختبار برامج Python",
i: "- make_folder <project>, write_file main.py and tests/test_main.py (unittest).\n- run_command `python main.py` and `python -m unittest` in the project cwd; fix failures and rerun until exit code 0.\n- Only install packages after approval, preferably into a .venv in the project." },
"react-vite-app": { t: ["react", "vite", "next.js", "nextjs", "تطبيق ويب", "web app"], ti: "تطبيقات React / Vite", d: "تطبيقات ويب حديثة",
i: "- Check node/npm with run_command `node -v` and `npm -v`.\n- Scaffold with `npm create vite@latest <name> -- --template react` (downloads code: approval) or write files yourself; `npm install` in the folder.\n- `npm run build` must exit 0; start the dev server with start_process `npm run dev`, open_path the http://localhost URL, then fix errors and rebuild." },
"data-analysis": { t: ["تحليل", "حلل", "بيانات", "data analysis", "csv", "احصائ", "رسم بياني", "chart"], ti: "تحليل البيانات", d: "تحليل CSV/Excel وإنتاج ملخصات ورسوم",
i: "- Read the data with read_file or a Python script (csv, openpyxl; pandas only if installed). Compute real numbers - never estimate.\n- Charts: matplotlib PNG if installed, otherwise an HTML chart file shown with preview_html.\n- Report the key figures and the files created." },
"browser-automation": { t: ["المتصفح", "متصفح", "browser", "playwright", "scrape", "تعبئة نموذج"], ti: "أتمتة المتصفح", d: "التحكم بمتصفح حقيقي",
i: "- Desktop app: use Playwright for Python with the installed Edge/Chrome (channel msedge/chrome) - install only after approval.\n- Show each step, save screenshots in the workspace. Stop and ask the user for CAPTCHA, MFA, payments or legal steps; never bypass protections." },
"api-integration": { t: ["api", "rest", "webhook", "تكامل", "ربط نظام"], ti: "ربط واجهات API", d: "استدعاء وتكامل الخدمات عبر HTTP",
i: "- Keys come from environment variables or the user's local settings; never write keys into project files or logs.\n- GET requests: run_command curl -s. Sending data (POST/PUT) needs the user's approval. Show the real HTTP status and a short response." },
"windows-desktop-app": { t: ["تطبيق سطح المكتب", "تطبيق ويندوز", "برنامج ويندوز", "desktop app", "windows app", "wpf", "winforms"], ti: "تطبيقات سطح المكتب", d: "برامج Windows بـ Python أو ‎.NET",
i: "- Check `python --version` / `dotnet --version`. Python: tkinter app (built-in); .NET: `dotnet new winforms -o <name>` then `dotnet build`.\n- Run it with start_process, verify the build exit code and that the process starts; stop it with stop_processes." },
"mobile-app": { t: ["تطبيق جوال", "تطبيق هاتف", "تطبيق موبايل", "mobile app", "android", "flutter", "react native", "expo"], ti: "تطبيقات الجوال", d: "مشاريع Expo/React Native أو Flutter",
i: "- Check node or flutter. Scaffold with `npx create-expo-app <name>` (approval: downloads code) or `flutter create <name>`.\n- Run the web preview or tests; say plainly that device builds need Android Studio / Xcode." },
"presentations": { t: ["عرض تقديمي", "بوربوينت", "powerpoint", "pptx", "شرائح", "slides"], ti: "العروض التقديمية", d: "ملفات ‎.pptx",
i: "- Desktop app: python-pptx (install after approval). Build slides with titles and bullets, save, then reopen and count slides to verify." },
"websites": { t: ["موقع", "website", "صفحة هبوط", "landing page", "html"], ti: "المواقع", d: "مواقع HTML/CSS/JS",
i: "- create_website <name> then customise index.html/style.css/script.js with write_file to match the request (real content, RTL for Arabic).\n- Always check_website and preview_html after changes; fix missing files and re-check. In the desktop app also open_path index.html." },
"excel": { t: ["excel", "اكسل", "إكسل", "xlsx", "جدول بيانات", "spreadsheet"], ti: "ملفات Excel", d: "إنشاء جداول Excel بمعادلات وتنسيق",
i: "- Desktop app: Python + openpyxl (install after approval). Write real formulas (=SUM...), multiple sheets, header styles, column widths.\n- Verify by reopening with openpyxl and printing sheet names and a few cells. Browser workspace: write a .csv instead and say so." },
};
S.skills = {};
const foldAr = s => String(s || "").toLowerCase().replace(/[أإآٱ]/g, "ا").replace(/ى/g, "ي").replace(/ة/g, "ه").replace(/[ً-ْـ]/g, "");
async function loadSkills() { try { const raw = S.full ? await S.desk.fs.readFile(S.ws + "/.wonba/skills.json", "utf8") : localStorage.getItem("wonba-skills"); if (raw) S.skills = JSON.parse(raw) || {}; } catch {} renderSkills(); }
async function saveSkills() { const raw = JSON.stringify(S.skills); let err = null;
try { if (S.full) await S.desk.fs.writeFile(S.ws + "/.wonba/skills.json", raw, "utf8"); else localStorage.setItem("wonba-skills", raw); } catch (e) { err = e; }
renderSkills(); if (err) throw new Error("ما انحفظت المهارات: مساحة التخزين في المتصفح امتلأت (" + Math.round(raw.length / 1024) + " KB). احذف مهارات قديمة أو استخدم التطبيق على الجهاز."); }
const skillHits = goal => { const g = foldAr(goal); return Object.keys(S.skills).filter(n => S.skills[n].enabled && (S.skills[n].triggers || []).some(t => t && g.includes(foldAr(t)))); };
async function ensureSkills(goal) {
const g = foldAr(goal), made = [];
for (const [n, d] of Object.entries(DOMAINS)) {
if (!d.t.some(t => g.includes(foldAr(t)))) continue;
const k = S.skills[n]; if (k && k.enabled) continue;
if (k) k.enabled = true; else S.skills[n] = { title: d.ti, description: d.d, instructions: d.i, triggers: d.t, enabled: true, by: "auto", created: new Date().toLocaleString("ar") };
made.push(d.ti); audit("skill_auto", n);
}
if (made.length) { await saveSkills(); say("أضفت مهارات لهذه المهمة تلقائياً: " + made.join("، "), "t ok"); }
return made;
}
async function skillsFor(text) { const n = skillHits(text); let out = "";
if (n.length) out += "\n\nActive skills (follow when relevant):\n" + n.map(x => `## ${S.skills[x].title}\n${S.skills[x].instructions}`).join("\n\n").slice(0, 6000);
const idx = []; let room = 7000;
for (const [k, v] of Object.entries(S.skills)) { if (!v.enabled || n.includes(k)) continue; const line = `- ${k}: ${String(v.description || v.title || "").slice(0, 70)}`; if (line.length > room) break; room -= line.length + 1; idx.push(line); }
if (idx.length) out += `\n\nInstalled skills (${idx.length} of ${Object.keys(S.skills).length}; call skill_read with the name to load one when the task matches):\n` + idx.join("\n");
return out; }
let skEditing = "";
function renderSkills() {
const ul = $("#skList"); if (!ul) return; ul.replaceChildren(); const names = Object.keys(S.skills).sort();
$("#skInfo").textContent = names.length ? tr("skCount", names.length, names.filter(n => S.skills[n].enabled).length) : "";
if (!names.length) ul.append(el("li", "", tr("skEmpty")));
for (const n of names) { const k = S.skills[n], li = el("li"), head = el("div");
head.append(el("strong", "", k.title || n), el("span", "badge", tr({ auto: "bAuto", model: "bModel" }[k.by] || "bUser")), el("span", "badge", tr(k.enabled ? "bOn" : "bOff")));
li.append(head, el("div", "mono", n), el("div", "", k.description || ""), el("div", "", tr("skTrigL") + (k.triggers || []).join("، ")));
const row = el("div", "row"), tg = el("button", "", tr(k.enabled ? "skDisable" : "skEnable")), ed = el("button", "", tr("skEdit")), dl = el("button", "no", tr("del"));
tg.onclick = async () => { k.enabled = !k.enabled; await saveSkills(); audit("skill_toggle", n + " " + k.enabled); };
ed.onclick = () => skForm(n);
dl.onclick = async () => { if (dl.dataset.c !== "1") { dl.dataset.c = "1"; dl.textContent = tr("skConfirm"); return; } delete S.skills[n]; await saveSkills(); audit("skill_delete", n); };
row.append(tg, ed, dl); li.append(row); ul.append(li); }
}
function skForm(n = "") { skEditing = n; const k = S.skills[n] || {}; $("#skForm").hidden = false; $("#skName").value = n; $("#skName").readOnly = !!n;
$("#skTitle").value = k.title || ""; $("#skTrig").value = (k.triggers || []).join(", "); $("#skDesc").value = k.description || ""; $("#skInstr").value = k.instructions || ""; $("#skName").focus(); }
$("#skNew").onclick = () => skForm(""); $("#skCancel").onclick = () => { $("#skForm").hidden = true; };
$("#skForm").onsubmit = async e => { e.preventDefault();
const n = skEditing || $("#skName").value.toLowerCase().trim().replace(/[^a-z0-9؀-ۿ-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
if (!n) return; if (!skEditing && S.skills[n]) return void say("توجد مهارة بهذا الاسم", "t bad");
const old = S.skills[n] || {};
S.skills[n] = { ...old, title: $("#skTitle").value.trim() || n, triggers: $("#skTrig").value.split(/[,،]/).map(x => x.trim()).filter(Boolean), description: $("#skDesc").value.trim(),
instructions: $("#skInstr").value, enabled: old.enabled ?? true, by: old.by || "user", created: old.created || new Date().toLocaleString("ar") };
await saveSkills(); audit(skEditing ? "skill_edit" : "skill_create", n); $("#skForm").hidden = true; };
const ORDER = ["server", "gemini", "deepseek", "qwen", "kimi", "glm", "minimax", "doubao", "siliconflow", "yi", "baichuan", "stepfun", "openrouter", "openai", "ollama", "llamacpp", "lmstudio", "ondevice", "custom"];
function renderProv() {
const pick = $("#mPick"), sel = $("#defProv"), groups = {};
for (const k of ORDER) for (const p of S.prov.list) if (p.kind === k) (groups[k] ||= []).push(p);
for (const p of S.prov.list) if (!ORDER.includes(p.kind)) (groups[p.kind] ||= []).push(p);
const fill = target => { target.replaceChildren(); for (const [k, ps] of Object.entries(groups)) { const g = document.createElement("optgroup"); g.label = plabel(k);
for (const p of ps) { const o = el("option", "", p.model || "—"); o.value = p.id; g.append(o); } target.append(g); }
target.value = S.prov.def || ""; };
fill(sel);
pick.replaceChildren(...Object.entries(TIERS).map(([t, label]) => { const w = S.lv[t]?.weight; const o = el("option", "", label + (w > 1 ? ` (×${w})` : "")); o.value = "tier:" + t; if (S.lv[t] && !S.lv[t].available) { o.disabled = true; o.textContent += " — غير متاح"; } return o; }));
if (!String(S.prov.def || "tier:medium").startsWith("tier:")) { const o = el("option", "", "نموذج محدد من الإعدادات"); o.value = S.prov.def; pick.append(o); }
const more = el("option", "", "اختيار نموذج محدد…"); more.value = "__pick"; pick.append(more);
pick.value = S.prov.def || "tier:medium";
const box = $("#provList"); box.replaceChildren();
for (const [k, ps] of Object.entries(groups)) {
const pre = PRESETS[k] || {}, card = el("div", "m"), res = el("div", "mono");
card.append(el("strong", "", plabel(k)), el("div", "mono", pre.builtin ? "يعمل مباشرة بلا مفتاح" : ps[0].base));
const chips = el("div", "row");
for (const p of ps) { const c = el("button", p.id === S.prov.def ? "yes" : "", (p.model || "—") + " · " + tierName(tierOf(p))); c.title = "اجعله الافتراضي";
c.onclick = () => { S.prov.def = p.id; saveProv(); }; chips.append(c);
{ const x = el("button", "", "×"); x.title = "حذف"; x.onclick = () => { S.prov.list = S.prov.list.filter(y => y !== p); if (S.prov.def === p.id) S.prov.def = "tier:medium"; saveProv(); }; chips.append(x); } }
card.append(chips);
if (!pre.builtin) {
const row = el("div", "row");
if ((!pre.local && !pre.server) || pre.key) { const ki = el("input"); ki.type = "password"; ki.placeholder = "مفتاح API (يُحفظ على جهازك فقط)"; ki.className = "mono"; ki.dir = "ltr";
ki.style.cssText = "flex:1;min-height:40px;padding:6px;border-radius:10px;border:1px solid var(--line);background:var(--bg)";
const sv = el("button", "yes", "حفظ المفتاح"); sv.onclick = async () => { if (!ki.value.trim()) return; if (!S.full) { res.textContent = "المفاتيح تُحفظ فقط داخل تطبيق سطح المكتب على جهازك"; return; }
await setKey(k, ki.value.trim()); ki.value = ""; res.textContent = "حُفظ المفتاح على جهازك"; }; row.append(ki, sv); }
const fb = el("button", "", "جلب النماذج"); fb.onclick = async () => { res.textContent = "…"; try { const r = await httpJSON(ps[0].base + "/models", null, await getKey(ps[0]));
const ids = (r.data || r.models || []).map(m => m.id || m.name).filter(Boolean); let n = 0;
for (const m of ids) if (!S.prov.list.some(x => x.id === mid(k, m))) { S.prov.list.push({ id: mid(k, m), kind: k, base: ps[0].base, model: m, limit: 0, usage: {} }); n++; }
await saveProv(); res.textContent = `متصل · ${ids.length} نموذج (${n} جديد)`; } catch (e) { res.textContent = e.message; } };
if (!pre.server) row.append(fb); card.append(row); }
const used = ps.reduce((a, p) => a + (p.usage?.day === today() ? p.usage.tokens : 0), 0); if (used) card.append(el("div", "", `استهلاك اليوم: ${used} توكن`));
card.append(res); box.append(card); }
}
$("#mPick").onchange = e => { if (e.target.value === "__pick") { e.target.value = S.prov.def || "tier:medium"; show("models"); return; }
S.prov.def = e.target.value; saveProv(); const p = curProv(); audit("models", "default → " + e.target.value + (p ? ` (${p.kind}:${p.model || "builtin"})` : "")); };
const buildKinds = () => { const cur = $("#pKind").value; $("#pKind").replaceChildren(...Object.keys(PRESETS).map(k => { const o = el("option", "", plabel(k)); o.value = k; return o; })); if (cur) $("#pKind").value = cur; }; buildKinds();
const kindUI = () => { const k = PRESETS[$("#pKind").value]; $("#pBase").value = k.base; $("#pBase").disabled = !!k.builtin; $("#pKeyRow").hidden = !!((k.local && !k.key) || k.builtin); };
$("#pKind").onchange = kindUI; kindUI();
$("#defProv").onchange = e => { S.prov.def = e.target.value; saveProv(); audit("models", "default → " + (e.target.value || "none")); };
$("#pFetch").onclick = async () => { $("#pMsg").textContent = "…"; try { const r = await httpJSON($("#pBase").value.trim().replace(/\/$/, "") + "/models", null, $("#pKey").value.trim());
const ids = (r.data || r.models || []).map(m => m.id || m.name); $("#pModels").replaceChildren(...ids.map(i => { const o = el("option"); o.value = i; return o; }));
$("#pMsg").textContent = ids.length ? "النماذج المتاحة: " + ids.slice(0, 10).join("، ") : "لا توجد نماذج مثبتة"; } catch (e) { $("#pMsg").textContent = e.message; } };
$("#provForm").onsubmit = async e => { e.preventDefault(); const k = $("#pKind").value, pre = PRESETS[k], id = k + "-" + Date.now().toString(36);
const p = { id, kind: k, base: pre.builtin ? "" : $("#pBase").value.trim().replace(/\/$/, ""), model: $("#pModel").value.trim(), limit: +$("#pLimit").value || 0, usage: {} };
if (!pre.builtin && !/^https?:\/\//.test(p.base)) return void ($("#pMsg").textContent = "الرابط يجب أن يبدأ بـ http:// أو https://");
if (!pre.builtin && !p.model) return void ($("#pMsg").textContent = "اكتب اسم النموذج أو اضغط «جلب النماذج المتاحة»");
const key = $("#pKey").value.trim();
if (key) { if (!S.full) return void ($("#pMsg").textContent = "المفاتيح تُحفظ فقط داخل تطبيق سطح المكتب على جهازك"); await setKey(id, key); $("#pKey").value = ""; }
S.prov.list.push(p); S.prov.def = id; await saveProv(); audit("models", "added " + k + " " + p.model); $("#pMsg").textContent = "حُفظ وأصبح النموذج الافتراضي"; };
/* ---------------- upload a skill package (SKILL.md with frontmatter, or a .zip/.skill folder) ---------------- */
const loadScript = src => new Promise((ok, no) => { const sc = document.createElement("script"); sc.src = src; sc.onload = ok; sc.onerror = () => no(new Error("تعذر تحميل " + src)); document.head.append(sc); });
function parseSkillMd(md) {
const m = md.match(/^﻿?---\s*\n([\s\S]*?)\n---\s*\n?([\s\S]*)$/); const meta = {}; let body = md;
if (m) { body = m[2]; let key = null;
for (const line of m[1].split("\n")) { const kv = line.match(/^([A-Za-z_][\w-]*):\s*(.*)$/);
if (kv) { key = kv[1]; meta[key] = kv[2].replace(/^["'>|]\s*|["']$/g, "").trim(); }
else if (key && /^\s+\S/.test(line)) meta[key] = (meta[key] + " " + line.trim()).trim(); } }
return { meta, body: body.trim() };
}
async function installSkillPackage(file) {
const files = {}; let md = "";
if (/\.(zip|skill)$/i.test(file.name)) {
if (!window.JSZip) await loadScript("https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js");
const zip = await JSZip.loadAsync(file), names = Object.keys(zip.files).filter(n => !zip.files[n].dir);
const skillPath = names.filter(n => /(^|\/)SKILL\.md$/i.test(n)).sort((a, b) => a.length - b.length)[0];
if (!skillPath) throw new Error("الحزمة لا تحتوي SKILL.md");
const root = skillPath.replace(/SKILL\.md$/i, "");
for (const n of names) { if (!n.startsWith(root) || n.includes("..")) continue; const rel = n.slice(root.length);
if (rel.toLowerCase() === "skill.md") { md = await zip.files[n].async("string"); continue; }
files[rel] = await zip.files[n].async("uint8array"); }
} else md = await file.text();
const { meta, body } = parseSkillMd(md);
const name = (meta.name || file.name.replace(/\.(md|zip|skill)$/i, "")).toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
if (!name || !body) throw new Error("ملف المهارة فارغ أو بلا اسم");
const fileList = Object.keys(files), scripts = fileList.filter(f => /\.(py|js|ps1|sh|bat|cmd|exe)$/i.test(f));
await ask("تثبيت مهارة مرفوعة: " + name, `${meta.description || ""}\n\nالملفات: ${fileList.length ? fileList.slice(0, 20).join("، ") : "لا يوجد"}`,
scripts.length ? `تحتوي ${scripts.length} سكربت. لن تُشغَّل إلا بطلب صريح وموافقتك على كل أمر.` : "تعليمات فقط بلا سكربتات");
const rec = { title: meta.title || meta.name || name, description: meta.description || "", instructions: body.slice(0, 20000),
triggers: [name, name.replace(/-/g, " "), ...String(meta.triggers || "").split(",").map(x => x.trim()).filter(Boolean)], enabled: true, by: "upload", created: new Date().toLocaleString("ar") };
if (S.full) { const dir = `${S.ws}/.wonba/skills/${name}`; await S.desk.fs.mkdir(dir, { recursive: true }); await S.desk.fs.writeFile(dir + "/SKILL.md", md, "utf8");
for (const [rel, data] of Object.entries(files)) { const fp = `${dir}/${rel}`; await S.desk.fs.mkdir(fp.replace(/\/[^/]+$/, ""), { recursive: true }); await S.desk.fs.writeFile(fp, data); }
rec.dir = dir; }
else { rec.files = {}; let total = 0; const dec = new TextDecoder();
for (const [rel, data] of Object.entries(files)) { if (total + data.length > 400000) break; total += data.length; rec.files[rel] = dec.decode(data); } }
S.skills[name] = rec; await saveSkills(); renderSkills(); audit("skill_upload", name + " · " + fileList.length + " files");
return { name, files: fileList.length, scripts: scripts.length, where: rec.dir || "المتصفح" };
}
const skName = s => String(s || "").toLowerCase().trim().replace(/[^a-z0-9؀-ۿ-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
function skRecord(x, by) { const name = skName(x.name || x.title); const instr = String(x.instructions || x.body || "").trim();
if (!name || !instr) return null; const trig = (Array.isArray(x.triggers) ? x.triggers : String(x.triggers || "").split(/[,،]/)).map(t => String(t).trim()).filter(Boolean).slice(0, 20);
return [name, { title: x.title || x.name || name, description: String(x.description || "").slice(0, 300), instructions: instr.slice(0, 20000),
triggers: trig.length ? trig : [name, name.replace(/-/g, " ")], enabled: true, by, created: new Date().toLocaleString("ar") }]; }
async function readSkillFiles(files) {          // every SKILL.md in every file or zip, and JSON lists of skills
const out = [], bad = [];
for (const f of files) { try {
if (/\.json$/i.test(f.name)) { const j = JSON.parse(await f.text()); for (const x of (Array.isArray(j) ? j : j.skills || [])) { const r = skRecord(x, "upload"); r ? out.push(r) : bad.push(f.name); } continue; }
if (/\.(zip|skill)$/i.test(f.name)) { if (!window.JSZip) await loadScript("https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js");
const zip = await JSZip.loadAsync(f), mds = Object.keys(zip.files).filter(n => !zip.files[n].dir && /(^|\/)SKILL\.md$/i.test(n));
if (!mds.length) { bad.push(f.name); continue; }
for (const p of mds) { const { meta, body } = parseSkillMd(await zip.files[p].async("string")); const folder = p.split("/").slice(-2, -1)[0] || f.name.replace(/\.(zip|skill)$/i, "");
const r = skRecord({ ...meta, name: meta.name || folder, instructions: body }, "upload"); r ? out.push(r) : bad.push(p); } continue; }
const { meta, body } = parseSkillMd(await f.text()); const r = skRecord({ ...meta, name: meta.name || f.name.replace(/\.md$/i, ""), instructions: body }, "upload"); r ? out.push(r) : bad.push(f.name);
} catch (e) { bad.push(f.name + " (" + e.message + ")"); } }
return { out, bad };
}
async function installSkillBatch(list, how) {
const names = list.map(([n]) => n), fresh = names.filter(n => !S.skills[n]).length;
await ask(`تثبيت ${list.length} مهارة دفعة واحدة`, names.slice(0, 40).join("، ") + (names.length > 40 ? ` … و${names.length - 40} غيرها` : ""), `${fresh} جديدة و${list.length - fresh} تحديث لمهارات موجودة · تعليمات فقط، بلا سكربتات تعمل`);
const before = { ...S.skills }; for (const [n, rec] of list) S.skills[n] = rec;
try { await saveSkills(); } catch (e) { S.skills = before; await saveSkills().catch(() => {}); throw e; }
audit("skill_batch", `${list.length} skills · ${how}`); return { installed: list.length, fresh, total: Object.keys(S.skills).length };
}
T.skills_add_many = ({ skills = [] }) => act(`إضافة ${Array.isArray(skills) ? skills.length : 0} مهارة دفعة واحدة`, async () => {
const list = (Array.isArray(skills) ? skills : []).slice(0, 1000).map(x => skRecord(x || {}, "model")).filter(Boolean);
if (!list.length) throw new Error("لا توجد مهارات صالحة (كل مهارة تحتاج name و instructions)"); return installSkillBatch(list, "model"); });
SCHEMA.skills_add_many = ["Add many instruction skills in one step (up to 1000): skills = [{name, title, description, instructions, triggers[]}]. One approval for all.", { skills: "array" }, ["skills"]];
TOOLS.push({ name: "skills_add_many", description: SCHEMA.skills_add_many[0], inputSchema: { type: "object", properties: { skills: { type: "array", items: { type: "object" } } }, required: ["skills"] }, execute: i => T.skills_add_many(i || {}) });
$("#skUp").onclick = () => $("#skFile").click();
$("#skFile").onchange = async e => { const all = [...e.target.files]; e.target.value = ""; if (!all.length) return;
let many = all.length > 1 || /\.json$/i.test(all[0].name);
if (!many && /\.(zip|skill)$/i.test(all[0].name)) { try { many = (await readSkillFiles(all)).out.length > 1; } catch {} }   // one zip holding many skills
if (many) { try { const { out, bad } = await readSkillFiles(all); if (!out.length) throw new Error("لم أجد مهارات صالحة في الملفات");
const r = await installSkillBatch(out, all.length + " files"); say(`ثُبّتت ${r.installed} مهارة دفعة واحدة (${r.fresh} جديدة)، وصار لديك ${r.total} مهارة.${bad.length ? `\nتعذّرت قراءة: ${bad.slice(0, 10).join("، ")}` : ""}`, "t ok"); }
catch (err) { say(err.message, "t bad"); } return; }
const f = all[0];
try { const r = await installSkillPackage(f); say(`ثُبّتت المهارة «${r.name}» (${r.files} ملف${r.scripts ? "، " + r.scripts + " سكربت" : ""}) وأصبحت مفعّلة.`, "t ok"); }
catch (err) { say(err.message, "t bad"); } };
T.skill_read = ({ name, file }) => act(`قراءة المهارة ${name}${file ? "/" + file : ""}`, async () => { const k = S.skills[name]; if (!k) throw new Error("مهارة غير موجودة: " + name);
if (!file) return { name, description: k.description, instructions: k.instructions, files: k.dir ? "on disk: " + k.dir : Object.keys(k.files || {}) };
if (k.dir) return (await S.desk.fs.readFile(`${k.dir}/${file}`, "utf8")).slice(0, 20000);
if (k.files && file in k.files) return k.files[file].slice(0, 20000); throw new Error("ملف غير موجود في المهارة"); });
SCHEMA.skill_read = ["Load an installed skill's full instructions (or one of its files) before using it", { name: "string", file: "string" }, ["name"]];
TOOLS.push({ name: "skill_read", description: SCHEMA.skill_read[0], inputSchema: { type: "object", properties: { name: { type: "string" }, file: { type: "string" } }, required: ["name"] }, execute: i => T.skill_read(i || {}) });
/* ---------------- site look: WONBA restyles itself when asked (owner: for every visitor, versioned on the server; others: this browser only) ---------------- */
const LOOK_URL = (window.WONBA_API || "") + "/api/look", LOGO0 = document.querySelector("header svg.logo")?.outerHTML || "";
const lsGet = k => { try { return localStorage.getItem(k) || ""; } catch { return ""; } };
const lsSet = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} };
S.look = {}; S.siteLook = {}; S.lookVer = 0; S.ownerOk = false;
const isOwner = () => !!S.ownerOk;
I18N.heroT = ["اكتب المهمة، وWONBA ينفّذها أمامك", "Write the task, WONBA does it in front of you"];
I18N.heroS = ["موقع أو ملف أو برنامج. تظهر كل خطوة هنا وهي تحدث، ولا يحدث شيء حساس دون موافقتك", "A website, a file or a program. Every step shows here as it happens, and nothing sensitive happens without your approval"];
const LOOK_VARS = ["--bg", "--panel", "--panel2", "--ink", "--mute", "--line", "--pri", "--blu", "--acc", "--ok", "--bad", "--warn", "--glow"];
function cleanSvg(svg) {
const s = String(svg || "").trim(); if (!s) return "";
if (s.length > 20000) throw new Error("الشعار أكبر من 20 ألف حرف");
const doc = new DOMParser().parseFromString(s, "image/svg+xml"), root = doc.documentElement;
if (doc.querySelector("parsererror") || root.nodeName.toLowerCase() !== "svg") throw new Error("الشعار يجب أن يكون SVG صالحاً");
root.querySelectorAll("script,foreignObject,iframe,object,embed,image,a,style").forEach(n => n.remove());
const ids = new Map([...root.querySelectorAll("[id]")].map(n => [n.id, "lg_" + n.id.replace(/[^\w-]/g, "")]));
for (const n of [root, ...root.querySelectorAll("*")]) for (const a of [...n.attributes]) {
if (/^on/i.test(a.name) || /javascript:|data:|url\(\s*['"]?(?!#)/i.test(a.value) || (/href$/i.test(a.name) && !a.value.trim().startsWith("#"))) { n.removeAttribute(a.name); continue; }
const v = a.name === "id" ? ids.get(a.value) || a.value : a.value.replace(/url\(\s*(['"]?)#([^)'"]+)\1\s*\)/g, (m, q, id) => ids.has(id) ? `url(#${ids.get(id)})` : m).replace(/^#(.+)$/, (m, id) => ids.has(id) ? "#" + ids.get(id) : m);
if (v !== a.value) a.value = v; }
root.setAttribute("class", "logo"); root.setAttribute("aria-hidden", "true"); root.removeAttribute("width"); root.removeAttribute("height");
if (!root.getAttribute("viewBox")) root.setAttribute("viewBox", "0 0 48 48");
return new XMLSerializer().serializeToString(root);
}
const cleanVal = v => { v = String(v ?? "").trim(); return v && v.length <= 200 && !/[;{}<>\\]|url\(|expression|javascript:|@import/i.test(v) ? v : ""; };
function parseVars(s) {
const out = {}; if (s && typeof s === "object") s = Object.entries(s).map(([k, v]) => `${k}:${v}`).join(";");
for (const part of String(s || "").split(/;|\n/)) { const i = part.indexOf(":"); if (i < 1) continue;
let k = part.slice(0, i).trim(); const v = cleanVal(part.slice(i + 1)); if (!k.startsWith("--")) k = "--" + k;
if (/^--[a-z0-9-]{1,30}$/i.test(k) && v) out[k] = v; }
return out;
}
function cleanCss(css) { css = String(css || ""); if (css.length > 20000) throw new Error("CSS أكبر من 20 ألف حرف");
if (/@import|url\(\s*['"]?(?!#)|expression\s*\(|javascript:|<\/?\s*style|behavior\s*:|-moz-binding|@font-face/i.test(css)) throw new Error("CSS يحتوي مراجع خارجية أو أوامر غير مسموحة (url/@import/@font-face)");
return css; }
function normLook(l = {}) {
return { brand: String(l.brand || "").trim().slice(0, 40), tagline: String(l.tagline || "").trim().slice(0, 160), welcome: String(l.welcome || "").trim().slice(0, 400),
vars: parseVars(l.vars), light_vars: parseVars(l.light_vars), css: cleanCss(l.css), logo_svg: cleanSvg(l.logo_svg) };
}
function hero() {
if ($("#hero")) return; const h = el("div"); h.id = "hero"; const t = document.createElement("template"); t.innerHTML = LOGO0;
const ht = el("h2"), hs = el("p"); ht.id = "heroT"; hs.id = "heroS"; h.append(t.content.firstElementChild || el("span"), ht, hs); $("#msgs").prepend(h);
const st = el("style"); st.textContent = "#hero{display:flex;flex-direction:column;align-items:center;text-align:center;gap:10px;padding:min(11vh,84px) 16px 16px;margin:0 auto;max-width:640px}#hero svg.logo{width:68px;height:68px;filter:drop-shadow(0 10px 28px var(--glow))}#hero h2{margin:8px 0 0;font-size:clamp(22px,4.6vw,32px);line-height:1.3;color:var(--ink)}#hero p{margin:0;color:var(--mute);font-size:15.5px;line-height:1.8;max-width:520px}body.started #hero{display:none}#ownerChip{border-color:var(--warn);color:var(--warn)}";
document.head.prepend(st);
}
function applyLook(l = {}) {
let st = $("#lookCss"); if (!st) { st = el("style"); st.id = "lookCss"; document.head.append(st); }
const decl = o => Object.entries(o || {}).map(([k, v]) => `${k}:${v}`).join(";");
st.textContent = `:root{${decl(l.vars)}}:root[data-theme=light]{${decl(l.light_vars)}}\n${l.css || ""}`;
const svg = l.logo_svg || LOGO0;
document.querySelectorAll("svg.logo").forEach(n => { const t = document.createElement("template"); t.innerHTML = svg; const x = t.content.firstElementChild; if (x) n.replaceWith(x); });
const brand = l.brand || "WONBA"; const h1 = $("header h1"); if (h1) h1.textContent = brand; document.title = brand;
for (const [id, k, v] of [["#heroT", "heroT", l.welcome], ["#heroS", "heroS", l.tagline]]) { const e = $(id); if (!e) continue;
if (v) { e.removeAttribute("data-i18n"); e.textContent = v; } else { e.dataset.i18n = k; e.textContent = tr(k); } }
S.look = l;
}
async function lookApi(body, method = "POST", q = "") {
const r = await fetch(LOOK_URL + q, { method, cache: "no-store", headers: { "Content-Type": "application/json", "x-owner-key": lsGet("wonba.ownerKey") }, body: method === "POST" ? JSON.stringify(body || {}) : undefined });
const j = await r.json().catch(() => ({}));
if (!r.ok) throw new Error(j.error?.message || (typeof j.error === "string" ? j.error : "") || `خطأ من خادم المظهر (${r.status})`);
return j;
}
async function loadLook() {
try { const r = await fetch(LOOK_URL, { cache: "no-store" }); if (r.ok) { const j = await r.json(); S.lookVer = j.version || 0; try { S.siteLook = j.data ? normLook(j.data) : {}; } catch { S.siteLook = {}; } } } catch {}
let mine = null; try { mine = JSON.parse(lsGet("wonba.myLook") || "null"); } catch {}
try { applyLook(mine ? normLook(mine) : S.siteLook); } catch { applyLook(S.siteLook); }
}
function ownerChip() { let c = $("#ownerChip"); if (!c) { c = el("span", "chip", "المالك"); c.id = "ownerChip"; c.title = "وضع المالك مفعّل"; $("header h1").after(c); } c.style.display = isOwner() ? "" : "none"; }
function ownerUI() {
const card = el("div", "m ap"), inp = el("input"); inp.type = "password"; inp.placeholder = "مفتاح المالك"; inp.autocomplete = "off"; inp.style.cssText = "width:100%;margin:8px 0;min-height:44px";
const row = el("div", "row"), y = el("button", "yes", "تفعيل"), n = el("button", "no", isOwner() ? "إيقاف وضع المالك" : "إلغاء"); row.append(y, n);
card.append(el("strong", "", "وضع المالك"), el("div", "", "في هذا الوضع تُنشر تعديلات المظهر التي تطلبها في المحادثة لكل الزوار بعد موافقتك، مع سجل نسخ وإمكانية الرجوع لأي نسخة."), inp, row);
y.onclick = async () => { lsSet("wonba.ownerKey", inp.value.trim()); y.disabled = true;
try { await lookApi({ action: "check" }); S.ownerOk = true; card.replaceWith(el("div", "m t ok", "فُعّل وضع المالك. اطلب مثلاً: «اجعل خط المحادثة أكبر وألوانها أهدأ»")); audit("owner", "on"); }
catch (e) { S.ownerOk = false; lsSet("wonba.ownerKey", ""); y.disabled = false; row.after(el("div", "", e.message)); } ownerChip(); };
n.onclick = () => { if (isOwner()) { S.ownerOk = false; lsSet("wonba.ownerKey", ""); audit("owner", "off"); say("تم إيقاف وضع المالك.", "t"); } card.remove(); ownerChip(); };
addMsg(card); show("chat"); inp.focus();
}
T.look_get = () => act("قراءة إعدادات المظهر", async () => {
const cs = getComputedStyle(document.documentElement);
return { applies_to: isOwner() ? "the whole site, for every visitor (owner mode, after approval)" : "this browser only (owner mode is off)",
rules: "vars = 'name:value; ...' for the dark (default) theme, light_vars for the light theme; css = extra CSS (max 20k chars; no url(), @import or @font-face: system fonts only); logo_svg = one complete <svg viewBox=...> (no scripts, images or links). Keep contrast >= 4.5:1, keep RTL working, change only what was asked, make it elegant and consistent.",
structure: "header (svg.logo, h1 = brand name, #ownerChip, #mPick = model picker, #linkBtn = connect to the computer, #stop = emergency stop) · #hero (svg.logo, h2#heroT = welcome title, p#heroS = tagline; shown before the first message) · #msgs .m = message bubbles (.m.u user, .m.t tool step, .m.ap approval card) · #quick button = suggestions · #composer (textarea#inp, button#send) · .rail = the side bar with every part (a bar at the bottom of a phone) · main>section (#chat #files #prev #models #skills #log) · buttons: button, .yes, .no, .chip",
theme_now: document.documentElement.dataset.theme || "dark", version: S.lookVer,
variables: Object.fromEntries(LOOK_VARS.map(v => [v, cs.getPropertyValue(v).trim()])),
current: { brand: S.look.brand || "WONBA", welcome: S.look.welcome || "", tagline: S.look.tagline || "", vars: S.look.vars || {}, light_vars: S.look.light_vars || {}, logo_svg: S.look.logo_svg || LOGO0, css: S.look.css || "" } };
});
T.look_update = a => act("تعديل مظهر WONBA", async () => {
const site = isOwner() && a.scope !== "me", prev = S.look, base = /^(yes|true|نعم)$/i.test(String(a.reset || "")) ? {} : (site ? S.siteLook : S.look);
const pick = k => a[k] != null && String(a[k]).trim() !== "" ? a[k] : base[k];
const look = normLook({ brand: pick("brand"), tagline: pick("tagline"), welcome: pick("welcome"), logo_svg: pick("logo_svg"), css: pick("css"),
vars: { ...(base.vars || {}), ...parseVars(a.vars) }, light_vars: { ...(base.light_vars || {}), ...parseVars(a.light_vars) } });
applyLook(look); document.body.classList.remove("started");
try { await ask(site ? "اعتماد المظهر الجديد للموقع (لكل الزوار)؟" : "اعتماد المظهر الجديد (لك فقط)؟", String(a.note || "تعديل المظهر").slice(0, 300), "المعاينة ظاهرة الآن على الصفحة. اعتمد للحفظ أو ارفض للتراجع."); }
catch (e) { applyLook(prev); throw e; }
if (!site) { lsSet("wonba.myLook", JSON.stringify(look)); audit("look", "personal"); return { saved: "this browser only", hint: isOwner() ? "" : "only the site owner can publish a look for everyone" }; }
try { const r = await lookApi({ action: "save", data: look, note: String(a.note || "").slice(0, 200) }); S.siteLook = look; S.lookVer = r.version; lsSet("wonba.myLook", ""); audit("look", "site v" + r.version); return { saved: "site (all visitors)", version: r.version }; }
catch (e) { applyLook(prev); throw e; }
});
T.look_history = () => act("سجل نسخ المظهر", async () => { if (!isOwner()) throw new Error("متاح لمالك الموقع فقط («حسابي ← الإعدادات ← وضع المالك»)"); return (await lookApi(null, "GET", "?history=1")).versions || []; });
T.look_rollback = ({ version }) => act(`الرجوع لنسخة المظهر ${version}`, async () => { if (!isOwner()) throw new Error("متاح لمالك الموقع فقط");
await ask("الرجوع لنسخة سابقة من مظهر الموقع؟", "النسخة " + version, "تُنشأ نسخة جديدة مطابقة لها ويبقى السجل كاملاً.");
const r = await lookApi({ action: "rollback", version: Number(version) }); lsSet("wonba.myLook", ""); await loadLook(); audit("look", "rollback → v" + r.version); return { version: r.version }; });
T.look_reset = () => act("إعادة مظهري الشخصي للأصل", async () => { lsSet("wonba.myLook", ""); applyLook(S.siteLook); return { ok: true, now: "the site's look" }; });
SCHEMA.look_get = ["Read WONBA's own current appearance (colors, logo, name, welcome text, custom CSS), its page structure and the styling rules. Call before look_update.", {}, []];
SCHEMA.look_update = ["Change WONBA's OWN appearance when the user asks (nicer UI, colors, logo, name, welcome text, layout). Shows a live preview and asks the user to approve. Owner mode: publishes for every visitor (versioned, can roll back); otherwise: this browser only. Omitted fields stay unchanged; reset='yes' starts from the default design.", { brand: "string", welcome: "string", tagline: "string", logo_svg: "string", vars: "string", light_vars: "string", css: "string", note: "string", scope: "string", reset: "string" }, []];
SCHEMA.look_history = ["Owner only: list the saved versions of the site appearance", {}, []];
SCHEMA.look_rollback = ["Owner only: restore an earlier appearance version (creates a new version)", { version: "string" }, ["version"]];
SCHEMA.look_reset = ["Remove this browser's personal appearance and show the site's appearance again", {}, []];
for (const n of ["look_get", "look_update", "look_history", "look_rollback", "look_reset"]) { const [description, props, required] = SCHEMA[n];
TOOLS.push({ name: n, description, inputSchema: { type: "object", properties: Object.fromEntries(Object.keys(props).map(k => [k, { type: "string" }])), required }, execute: i => T[n](i || {}) }); }
const deepWork = text => /احترافي|أفضل نتيجة|أعلى جودة|اعلى جودة|بكل التفاصيل|professional|best result|deep work/i.test([text, ...S.hist.slice(-6).filter(m => m.role === "user").map(m => m.content)].join(" "));
/* ---------------- chat ---------------- */
function addMsg(node) { $("#msgs").append(node); $("#msgs").scrollTop = 1e9; return node; }
/* safe Markdown for answers: everything is escaped first; code blocks get a copy button; only http(s) links */
/* answers are drawn by the visual renderer (assets/visual.js): rich markdown, diagrams, charts, comparisons, steps; the plain one stays as a fallback */
const mdActs = (lang, code) => ((/^(html?|svg)$/i.test(lang || "") || /^\s*(<!doctype html|<html[\s>]|<svg[\s>])/i.test(code)) ? '<button type="button" class="md-studio">كمّله في الاستوديو</button><button type="button" class="md-pub">انشره برابط</button><button type="button" class="md-prev">معاينة</button>' : "") + '<button type="button" class="md-dl">تحميل</button><button type="button" class="md-copy">نسخ</button>';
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
    return `<div class="md-code" data-lang="${esc(b.lang || "")}"><div class="md-bar"><span>${esc(b.lang || "code")}</span><span class="md-acts">${prev ? '<button type="button" class="md-studio">كمّله في الاستوديو</button><button type="button" class="md-pub">انشره برابط</button><button type="button" class="md-prev">معاينة</button>' : ""}<button type="button" class="md-dl">تحميل</button><button type="button" class="md-copy">نسخ</button></span></div><pre dir="ltr"><code>${esc(b.code)}</code></pre></div>`;
  });
}
/* code blocks in answers: copy, download as a file, and a live preview of HTML/SVG in a sealed frame */
const CODE_EXT = { html: "html", htm: "html", css: "css", js: "js", javascript: "js", ts: "ts", typescript: "ts", jsx: "jsx", tsx: "tsx",
  python: "py", py: "py", json: "json", bash: "sh", sh: "sh", shell: "sh", powershell: "ps1", ps1: "ps1", bat: "bat", cmd: "bat",
  sql: "sql", java: "java", c: "c", cpp: "cpp", "c++": "cpp", cs: "cs", csharp: "cs", go: "go", rust: "rs", rs: "rs", php: "php",
  ruby: "rb", rb: "rb", kotlin: "kt", swift: "swift", dart: "dart", yaml: "yml", yml: "yml", xml: "xml", svg: "svg",
  md: "md", markdown: "md", csv: "csv", txt: "txt" };
document.addEventListener("click", (e) => {
  const btn = e.target.closest && e.target.closest(".md-copy, .md-dl, .md-prev, .md-pub, .md-studio"); if (!btn) return;
  const box = btn.closest(".md-code"), code = box.querySelector("code").textContent, lang = (box.dataset.lang || "").toLowerCase();
  if (btn.classList.contains("md-copy")) {
    (navigator.clipboard ? navigator.clipboard.writeText(code) : Promise.reject()).then(() => { btn.textContent = "تم النسخ"; setTimeout(() => { btn.textContent = "نسخ"; }, 1500); })
      .catch(() => { btn.textContent = "انسخ يدوياً"; });
  } else if (btn.classList.contains("md-pub")) {
    const html = /^\s*<svg[\s>]/i.test(code) ? `<!doctype html><meta charset="utf-8"><body style="margin:0;display:grid;place-items:center;min-height:100vh">${code}</body>` : code;
    btn.disabled = true; btn.textContent = "… ينشر";
    publishHtml(html, "").then(url => { box.querySelector(".pub-row")?.remove(); box.append(linkRow(url)); btn.textContent = "انشر نسخة جديدة"; })
      .catch(err => { btn.textContent = "انشره برابط"; say("تعذّر النشر: " + err.message, "t bad"); }).finally(() => { btn.disabled = false; });
  } else if (btn.classList.contains("md-studio")) {        // the studio takes it from here: checks, versions, changes, publishing
    const html = /^\s*<svg[\s>]/i.test(code) ? `<!doctype html><meta charset="utf-8"><body style="margin:0;display:grid;place-items:center;min-height:100vh">${code}</body>` : code;
    try { localStorage.setItem("wonba.studio.import", JSON.stringify({ at: Date.now(), files: { "index.html": html } })); } catch { say("تخزين المتصفح مقفل، فتعذّر نقله إلى الاستوديو", "t bad"); return; }
    if (window.WonbaShell) WonbaShell.go("build/studio"); else location.href = "build.html";
  } else if (btn.classList.contains("md-dl")) {
    const ext = CODE_EXT[lang] || (/^\s*<(!doctype|html)/i.test(code) ? "html" : "txt");
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([code], { type: "text/plain;charset=utf-8" }));
    a.download = "wonba-code." + ext; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } else {
    let f = box.querySelector("iframe.md-frame");
    if (f) { f.remove(); btn.textContent = "معاينة"; return; }
    f = document.createElement("iframe"); f.className = "md-frame"; f.title = "معاينة";
    f.setAttribute("sandbox", "allow-scripts allow-forms");     // no same-origin: the preview cannot reach this page
    f.srcdoc = /^\s*<svg[\s>]/i.test(code) ? `<!doctype html><body style="margin:0;display:grid;place-items:center;min-height:100vh">${code}</body>` : code;
    box.append(f); btn.textContent = "إغلاق المعاينة";
  }
});
const say = (t, c = "") => { const d = el("div", "m " + c); if (/(^|\s)u(\s|$)/.test(c)) d.textContent = t; else d.innerHTML = mdToHtml(t); return addMsg(d); };
function replies(bubble) { const t = bubble.textContent || ""; if (!/[?؟]/.test(t)) return;
const row = el("div", "row qr"); for (const q of ["مسودة سريعة", "جودة عالية", "احترافية كاملة بكل التفاصيل", "ابدأ بما تراه الأفضل"]) { const b = el("button", "", q); b.onclick = () => { row.remove(); handle(q); }; row.append(b); }
bubble.after(row); }
function sys() { return `You are WONBA, an agent that performs real work on the user's ${S.full ? (S.win ? "Windows" : "") + " computer" : "browser workspace (no access to the computer)"} using ONLY the provided tools.
Workspace folder: ${S.full ? S.ws : "browser workspace"}. Shell: ${S.full ? (S.win ? "PowerShell (Windows)" : "sh") : "only JavaScript via run_command 'node file.js'"}.
Rules: act through tools; never claim an action, file or result that no tool returned; if a tool fails say so plainly.
Verify before claiming success (read the file back, run the program/tests, check_website). For websites: create_website or write files, then check_website, then preview_html${S.full ? " and open_path index.html" : ""}.
ADDING FILES: when the user asks to add files or features to something that exists, do not ask: list_files and read_file to understand the project, decide yourself which files are needed, write them, wire them in (links, imports), and verify.
BUILD NOW: for a new build (a game, app or website) never stop to ask questions and never end a turn with only a plan: pick sensible defaults yourself, say them in one short line, and start building in the same turn with tools.
Build carefully in steps (structure, features, polish), keep everything in real files,
test it (check_website, run the code), fix problems, then show it with preview_html. Prefer a complete, polished, working result over speed.
Appearance: when the user asks to change how WONBA itself looks (nicer UI, colors, logo, name, welcome text, layout), call look_get then look_update (it previews live and asks approval); ${isOwner() ? "owner mode is ON: approved looks publish to every visitor" : "owner mode is off: changes apply to this browser only"}. Make it elegant: one consistent palette, good contrast, RTL intact.
${deepWork("") ? "The user chose the professional level: take as many steps as needed (up to 150 tool steps), build in stages, test thoroughly and polish before finishing.\n" : ""}ADDING A FEATURE TO WONBA ITSELF: when the user asks you to add a feature, ability or skill to you (not to their project), save it with skill_create (clear step-by-step instructions and good trigger words in Arabic and English). It is kept as the file skills/<name>/SKILL.md, shows in your brain, and loads automatically whenever its triggers appear; tell the user it is added and use it from now on.
IMAGES: when the user asks for a picture, drawing, logo, poster, cover, card, illustration or diagram (even inside another request, e.g. pictures for a book or a feature), draw each one as a complete, detailed SVG and call make_image; never say you cannot make images.
TEMPLATES AND PDF: the user can upload file templates (PDF, Word, HTML). When asked for a document "on a template" (عرض سعر، فاتورة، عقد، سيرة…): template_list, template_read, then write ONE complete HTML page (dir="rtl" for Arabic, inline CSS, A4 width ~190mm) that follows the template's sections, order, headings, wording and table columns with the user's details filled in, and call make_pdf. For any PDF the user wants, use make_pdf.
WEBSITES: when the user wants a website, write it as real files (index.html with its css/js); the user gets a "انشره برابط" button that publishes it at its own web address.
${S.learned.length ? "WEBSITE LESSONS (learned from WONBA's daily self-tests; follow them whenever you build a website or web app):\n- " + S.learned.join("\n- ") + "\n" : ""}FILES: when asked for files, really write them with write_file (several files are fine); the user gets download buttons for every file you write.
If you lack know-how for a recurring kind of task, save it with skill_create (instructions only). Never touch passwords/credentials. Keep paths inside the workspace unless asked. Reply briefly in the user's language (Arabic if they write Arabic) and list what was actually done.`; }
async function handle(text) {
if (!text.trim()) return; document.body.classList.add("started"); window.WV && WV.note(text);
const SITE_TOOLS = /قالب|قوالب|\bpdf\b|بي دي اف|صورة|صوره|ارسم|رسمة|شعار|لوجو|بوستر|غلاف|حوّله لموقع|انشر/iu;
if (S.eng && curProv() && (!isTask(text) || SITE_TOOLS.test(text))) { S.engLocal = true; } else S.engLocal = false;
if (S.eng && !S.engLocal) { say(text, "u"); const ecid = chAdd("u", text); audit("user", text); if (S.engStopped) await eng("/api/resume", {}).catch(() => {}); eng("/api/chat", { message: text, level: String(S.prov.def || "").startsWith("tier:") ? S.prov.def.slice(5) : "", conversation_id: ecid, history: CV.history(ecid) }).then(r => CV.bindTask(r?.task_id, ecid)).catch(e => say(e.message, "t bad")); return; }
if (S.busy) return; S.busy = true; $("#send").disabled = true; say(text, "u"); const cid = chAdd("u", text); let bubble = null; audit("user", text);
try {
const p = parse(text); let prov = curProv(); S.halt = false;
if (p && (p.slash || !prov)) { const r = await offline(p); if (r != null) { say(r); chAdd("a", String(r), cid); return; } }
if (!prov) { const t = p ? tr("notUnderstood") : tr("noModel") + help(); say(t); chAdd("a", t, cid, { err: true }); return; }
const task = isTask(text); if (task) await ensureSkills(text); S.made = new Set();
bubble = say("…"); S.abort = new AbortController();
const out = task ? await runProvider(text, prov, bubble) : await chatOnce(text, prov, bubble); bubble.innerHTML = mdToHtml(out); if (task) replies(bubble); chAdd("a", out, cid); S.lastMode = task ? "task" : "chat"; if (S.made.size) { filesCard([...S.made]); CV.meta(cid, { files: [...S.made] }); } S.made = null;
audit("assistant", `[${prov.kind}:${prov.model}] ` + out.slice(0, 400));
} catch (e) {
const stopped = S.halt || e?.name === "AbortError", why = stopped ? "أوقفت الرد بطلبك." : (e?.message || e); if (bubble && /^…/.test(bubble.textContent)) bubble.remove(); say(why, "t bad"); chAdd("a", why, cid, { err: true, stopped });
} finally { S.busy = false; $("#send").disabled = false; S.abort = null; persist(); if (!$("#chat").classList.contains("sel")) setTimeout(() => show("chat"), 1200); }
}
$("#composer").onsubmit = e => { e.preventDefault(); const v = $("#inp").value; $("#inp").value = ""; handle(v); };
$("#inp").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } };
$("#quick").onclick = e => { const q = e.target.closest("button")?.dataset.q; if (q) handle(q); };
/* ---------------- websites from code: the page goes to the WONBA server and gets its own address ---------------- */
async function publishHtml(html, title) {
const api = (window.WONBA_API || "").replace(/\/+$/, ""); if (!api) throw new Error("الخادم غير متصل");
const tok = (await authSession().catch(() => null))?.access_token || "";
const r = await fetch(api + "/api/pages", { method: "POST", headers: { "Content-Type": "application/json", ...(tok ? { Authorization: "Bearer " + tok } : {}) }, body: JSON.stringify({ html, title }) });
const j = await r.json().catch(() => ({})); if (!r.ok || !j.url) throw new Error(j.error?.message || ("HTTP " + r.status));
audit("page_published", j.url); return j.url;
}
function linkRow(url) {
const row = el("div", "pub-row"), a = el("a", "", url); a.href = url; a.target = "_blank"; a.rel = "noopener"; a.dir = "ltr";
const cp = el("button", "", "نسخ الرابط"); cp.type = "button"; cp.onclick = () => navigator.clipboard?.writeText(url).then(() => { cp.textContent = "تم النسخ"; });
const op = el("button", "", "فتح"); op.type = "button"; op.onclick = () => window.open(url, "_blank", "noopener");
row.append(el("span", "", "موقعك منشور:"), a, op, cp);
if (!document.getElementById("pubStyle")) document.head.append(Object.assign(el("style"), { id: "pubStyle", textContent: ".pub-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:8px 12px;border-top:1px solid var(--line);background:var(--raised);font-size:14px}.pub-row a{color:var(--accent-text);font-weight:500;word-break:break-all}.pub-row button{min-height:30px;padding:2px 12px;font-size:13px}" }));
return row;
}
async function siteBundle(path) {        // a page with its own css/js files next to it becomes one page
let html = await FS.read(path); const dir = path.includes("/") ? path.replace(/\/[^/]+$/, "/") : "";
const local = href => href && !/^(https?:|data:|\/\/|#)/i.test(href);
for (const m of [...html.matchAll(/<link[^>]+href=["']([^"']+\.css)["'][^>]*>/gi)]) if (local(m[1])) { try { html = html.replace(m[0], `<style>${await FS.read(dir + m[1])}</style>`); } catch {} }
for (const m of [...html.matchAll(/<script([^>]*)src=["']([^"']+\.js)["']([^>]*)><\/script>/gi)]) if (local(m[2])) { try { html = html.replace(m[0], `<script${m[1]}${m[3]}>${await FS.read(dir + m[2])}</script>`); } catch {} }
return html;
}
/* ---------------- file templates: PDF, Word or HTML the AI reads, then fills into a new PDF ---------------- */
const CDN = "https://cdnjs.cloudflare.com/ajax/libs/";
const TP = { list: {} }; try { TP.list = JSON.parse(localStorage.getItem("wonba-templates") || "{}") || {}; } catch {}
function tpSave() { try { localStorage.setItem("wonba-templates", JSON.stringify(TP.list)); } catch { throw new Error("مساحة المتصفح امتلأت: احذف قوالب قديمة"); } }
const tpName = f => f.replace(/\.[^.]+$/, "").trim().slice(0, 60) || "قالب";
async function pdfLib() { if (!window.pdfjsLib) { await loadScript(CDN + "pdf.js/3.11.174/pdf.min.js"); pdfjsLib.GlobalWorkerOptions.workerSrc = CDN + "pdf.js/3.11.174/pdf.worker.min.js"; } return pdfjsLib; }
function pdfLine(line) {
const visual = /[\uFB50-\uFDFF\uFE70-\uFEFF]/.test(line); let t = line.replace(/\s+/g, " ").trim();
if (visual) t = [...t].reverse().join("").replace(/[A-Za-z0-9@._\-:/%$#+,]+(?: [A-Za-z0-9@._\-:/%$#+,]+)*/g, m => [...m].reverse().join(""));
return t.normalize("NFKC");   // after the order is fixed, so a lam-alef stays in its place
}
async function readTemplate(file) {
const kind = (file.name.split(".").pop() || "").toLowerCase(); let text = "", html = "", thumb = "", pages = 1;
if (kind === "pdf") {
const pdf = await (await pdfLib()).getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise; pages = pdf.numPages; const parts = [];
for (let i = 1; i <= Math.min(pages, 30); i++) { const pg = await pdf.getPage(i), tc = await pg.getTextContent(); let line = "", lastY = null, out = [];
let lastX = null;
for (const it of tc.items) { const y = Math.round(it.transform[5]), x = it.transform[4], fs = Math.abs(it.transform[0]) || 10;
if (lastY !== null && Math.abs(y - lastY) > 3) { out.push(pdfLine(line)); line = ""; lastX = null; }
if (lastX !== null && Math.abs(x - lastX) > fs * 0.25) line += " "; line += it.str; lastX = x + (it.width || 0); lastY = y; }
out.push(pdfLine(line)); parts.push(`--- صفحة ${i} ---\n` + out.filter(Boolean).join("\n"));
if (i === 1) { const vp = pg.getViewport({ scale: 0.5 }), cv = document.createElement("canvas"); cv.width = vp.width; cv.height = vp.height;
await pg.render({ canvasContext: cv.getContext("2d"), viewport: vp }).promise; thumb = cv.toDataURL("image/jpeg", 0.7); } }
text = parts.join("\n\n");
} else if (kind === "docx") { if (!window.mammoth) await loadScript(CDN + "mammoth/1.6.0/mammoth.browser.min.js");
const r = await mammoth.convertToHtml({ arrayBuffer: await file.arrayBuffer() }); html = r.value; text = html.replace(/<\/(p|h\d|li|tr)>/g, "\n").replace(/<[^>]+>/g, " ").replace(/[ \t]+/g, " ").trim();
} else { const raw = await file.text(); if (/html?$/.test(kind)) { html = raw; text = raw.replace(/<style[\s\S]*?<\/style>|<script[\s\S]*?<\/script>/gi, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim(); } else text = raw; }
if (!text.trim() && !html) throw new Error(`«${file.name}» لا يحوي نصاً يُقرأ (ربما صورة ممسوحة ضوئياً)`);
return [tpName(file.name), { kind, pages, text: text.slice(0, 40000), html: html.slice(0, 60000), thumb, size: file.size, created: new Date().toLocaleString("ar") }];
}
function tpRender() {
const box = $("#tpList"); if (!box) return; const names = Object.keys(TP.list);
box.replaceChildren(...names.map(n => { const t = TP.list[n], c = el("div", "tp");
if (t.thumb) { const im = el("img"); im.src = t.thumb; im.alt = n; c.append(im); } else { const ph = el("div", "ph"); ph.innerHTML = WI("file"); c.append(ph); }
const b = el("b", "", n); b.dir = "auto"; c.append(b, el("small", "", `${t.kind.toUpperCase()} · ${t.pages} صفحة · ${Math.round(t.size / 1024)} KB`));
const row = el("div", "row"), use = el("button", "yes", "استخدمه"), del = el("button", "", "حذف");
use.onclick = () => { show("chat"); $("#inp").value = `اصنع ملف PDF على قالب «${n}»: `; $("#inp").focus(); };
del.onclick = () => { if (del.dataset.sure) { delete TP.list[n]; tpSave(); tpRender(); } else { del.dataset.sure = "1"; del.textContent = "متأكد؟"; } };
row.append(use, del); c.append(row); return c; }));
if (!names.length) box.append(el("p", "hint", "لا توجد قوالب بعد"));
}
$("#tpUp").onclick = () => $("#tpFile").click();
$("#tpFile").onchange = async e => { const files = [...e.target.files]; e.target.value = ""; let ok = 0; const bad = [];
for (const f of files) { try { const [n, t] = await readTemplate(f); TP.list[n] = t; ok++; } catch (err) { bad.push(err.message); } }
try { tpSave(); } catch (err) { bad.push(err.message); }
tpRender(); audit("templates_upload", ok + " · " + bad.length + " failed");
say(ok ? `أُضيف ${ok} قالب. اطلب مثلاً: «اصنع ملف PDF على قالب ${Object.keys(TP.list).slice(-1)[0]}».${bad.length ? "\nتعذّرت قراءة: " + bad.join("، ") : ""}` : bad.join("، "), ok ? "t ok" : "t bad"); };
async function htmlToPdfData(html) {      // a real PDF, drawn in the browser from the page (Arabic kept as drawn)
const rtl = /dir=["']?rtl/i.test(html) || /[؀-ۿ]/.test(html.replace(/<[^>]+>/g, ""));
// the page is drawn inside a frame of its own, by a drawer loaded there (so no site styles touch it); the page's own scripts are
// removed, and colour functions the drawer cannot read become plain colours
const doc0 = /<html[\s>]/i.test(html) ? html : `<!doctype html><html><head><meta charset="utf-8"></head><body>${html}</body></html>`;
const safe = doc0.replace(/<script[\s\S]*?<\/script>/gi, "").replace(/\b(?:color-mix|oklch|oklab|lab|lch|color)\((?:[^()]|\([^()]*\))*\)/gi, "#333");
const fr = document.createElement("iframe"); fr.setAttribute("sandbox", "allow-same-origin allow-scripts");
fr.style.cssText = "position:fixed;left:-10000px;top:0;width:794px;height:1123px;border:0"; document.body.append(fr);
try {
await new Promise(ok => { fr.onload = ok; fr.srcdoc = safe; });
const d = fr.contentDocument, host = d.body; if (!d.documentElement.getAttribute("dir")) d.documentElement.dir = rtl ? "rtl" : "ltr";
host.style.margin = "0"; host.style.width = "794px"; if (!host.style.background) host.style.background = "#fff";
await new Promise((ok, no) => { const sc = d.createElement("script"); sc.src = CDN + "html2pdf.js/0.10.1/html2pdf.bundle.min.js"; sc.onload = ok; sc.onerror = () => no(new Error("تعذر تحميل أداة PDF")); d.head.append(sc); });
// the PDF drawer loses the spaces between Arabic words: each word becomes its own box with a space after it
const walker = d.createTreeWalker(host, NodeFilter.SHOW_TEXT), nodes = []; while (walker.nextNode()) nodes.push(walker.currentNode);
for (const n of nodes) { if (!/[؀-ۿ]/.test(n.data) || !/\s/.test(n.data.trim()) || n.parentElement?.closest("style,script,pre,code")) continue;
const frag = d.createDocumentFragment();
for (const w of n.data.split(/(\s+)/)) { if (!w) continue; if (/^\s+$/.test(w)) { frag.append(d.createTextNode(" ")); continue; }
const runs = w.match(/[؀-ۿ\w]+|[^؀-ۿ\w]+/g) || [w];      // letters and punctuation in their own boxes, so ":" lands on the right side
runs.forEach((r, i) => { const sp = d.createElement("span"); sp.textContent = r; sp.style.cssText = "display:inline-block" + (i === runs.length - 1 ? ";margin-inline-end:.28em" : ""); frag.append(sp); }); }
n.replaceWith(frag); }
const w = fr.contentWindow, opts = w.JSON.parse(JSON.stringify({ margin: [10, 10, 10, 10], filename: "doc.pdf", image: { type: "jpeg", quality: 0.9 }, html2canvas: { scale: 1.6, useCORS: true, windowWidth: 794 }, jsPDF: { unit: "mm", format: "a4", orientation: "portrait" }, pagebreak: { mode: ["css", "legacy"] } }));   // options made in the frame's own world, as its drawer expects
return await w.html2pdf().set(opts).from(host).outputPdf("datauristring");
} finally { fr.remove(); }
}
T.template_list = () => act("عرض القوالب", async () => Object.entries(TP.list).map(([n, t]) => ({ name: n, kind: t.kind, pages: t.pages, starts_with: t.text.slice(0, 160) })));
T.template_read = ({ name }) => act(`قراءة القالب ${name}`, async () => { const t = TP.list[name] || TP.list[Object.keys(TP.list).find(k => k.includes(name) || name.includes(k))];
if (!t) throw new Error("قالب غير موجود: " + name + " (الموجود: " + Object.keys(TP.list).join("، ") + ")"); return { kind: t.kind, pages: t.pages, text: t.text, html: t.html ? t.html.slice(0, 30000) : "" }; });
T.make_pdf = ({ name, html }) => act(`إنشاء PDF ${name || ""}`, async () => {
if (!String(html || "").trim()) throw new Error("محتوى الملف (html) مطلوب");
const file = (String(name || "document").replace(/[\\/:*?"<>|]+/g, "-").replace(/\.pdf$/i, "") || "document") + ".pdf";
const data = await htmlToPdfData(String(html)); const r = await FS.write("documents/" + file, data); refreshFilesSoon();
return { path: r.path, bytes: Math.round((data.length - data.indexOf(",") - 1) * 3 / 4), note: "the user gets a download button for it" }; });
/* images: the AI draws an SVG; the browser turns it into a real PNG file */
async function svgToPng(svg, width) {
let t = String(svg).trim(); const m = t.match(/<svg[\s\S]*<\/svg>/i); if (!m) throw new Error("الرسم لازم يكون SVG كامل (<svg ...>...</svg>)"); t = m[0];
if (!/xmlns=/.test(t)) t = t.replace(/<svg/i, '<svg xmlns="http://www.w3.org/2000/svg"');
const img = new Image(), url = URL.createObjectURL(new Blob([t], { type: "image/svg+xml;charset=utf-8" }));
try { await new Promise((ok, no) => { img.onload = ok; img.onerror = () => no(new Error("في الرسم خطأ، فتعذّرت قراءته")); img.src = url; });
const vb = (t.match(/viewBox=["']\s*[\d.-]+[\s,]+[\d.-]+[\s,]+([\d.]+)[\s,]+([\d.]+)/i) || []).slice(1).map(Number);
const ratio = vb.length === 2 && vb[0] > 0 ? vb[1] / vb[0] : (img.naturalHeight || 1) / (img.naturalWidth || 1);
const w = Math.max(64, Math.min(2400, Number(width) || 1200)), h = Math.round(w * ratio), cv = document.createElement("canvas"); cv.width = w; cv.height = h;
cv.getContext("2d").drawImage(img, 0, 0, w, h); return cv.toDataURL("image/png"); } finally { URL.revokeObjectURL(url); }
}
T.make_image = ({ name, svg, width }) => act(`رسم صورة ${name || ""}`, async () => {
const data = await svgToPng(svg, width), file = (String(name || "image").replace(/[\\/:*?"<>|]+/g, "-").replace(/\.(png|svg)$/i, "") || "image") + ".png";
const r = await FS.write("images/" + file, data); refreshFilesSoon(); return { path: r.path, note: "the user sees the picture with a download button" }; });
for (const [n, d, props, req] of [["make_image", "Draw a picture as a complete SVG (viewBox, shapes, gradients, Arabic text with font-family Tahoma, direction rtl) and save it as a real PNG: illustrations, logos, posters, covers, cards, diagrams, social posts. Saved as images/<name>.png and shown to the user", { name: "string", svg: "string", width: "string" }, ["name", "svg"]],
["template_list", "List the user's uploaded file templates (PDF/Word/HTML: quotes, invoices, contracts, CVs…)", {}, []],
["template_read", "Read an uploaded template: its text by page (PDF) or its HTML (Word/HTML), to copy its sections, wording and layout", { name: "string" }, ["name"]],
["make_pdf", "Make a real PDF file from a complete HTML page (A4, Arabic RTL works; inline CSS). Saved as documents/<name>.pdf with a download button", { name: "string", html: "string" }, ["name", "html"]]]) {
SCHEMA[n] = [d, props, req]; TOOLS.push({ name: n, description: d, inputSchema: { type: "object", properties: Object.fromEntries(Object.entries(props).map(([k]) => [k, { type: "string" }])), required: req }, execute: i => T[n](i || {}) }); }
/* ---------------- the files a task made: download each one, preview pages, or take them all as a ZIP ---------------- */
const dataBlob = s => { const [h, b] = s.split(","), bin = atob(b), u = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i); return new Blob([u], { type: h.slice(5).split(";")[0] }); };
function dlBlob(name, data) { const a = document.createElement("a"); a.href = URL.createObjectURL(data instanceof Blob ? data : /^data:[^,]+;base64,/.test(data) ? dataBlob(data) : new Blob([data], { type: "text/plain;charset=utf-8" }));
a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
function filesCard(paths) {
const box = el("div", "m fmade"), list = el("div", "fm-list"); box.append(el("b", "", `الملفات التي أنشأتها (${paths.length})`));
for (const p of paths) { const row = el("div", "fm"), name = el("span", "fm-n", p); name.dir = "ltr";
const dl = el("button", "", "تحميل"); dl.onclick = async () => { try { dlBlob(p.split("/").pop(), await FS.read(p)); } catch (e) { say(e.message, "t bad"); } };
row.append(name, dl);
if (/\.png$/i.test(p)) { FS.read(p).then(src => { const im = el("img"); im.src = src; im.alt = p; im.style.cssText = "display:block;max-width:100%;max-height:380px;border-radius:8px;margin:6px 0;cursor:zoom-in"; im.onclick = () => window.open(URL.createObjectURL(dataBlob(src)), "_blank"); row.after(im); }).catch(() => {}); }
if (/\.(pdf|png)$/i.test(p)) { const ov = el("button", "", "فتح"); ov.onclick = async () => { try { window.open(URL.createObjectURL(dataBlob(await FS.read(p))), "_blank"); } catch (e) { say(e.message, "t bad"); } }; row.append(ov); }
if (/\.html?$/i.test(p)) { const pv = el("button", "", "معاينة"); pv.onclick = () => T.preview_html({ path: p }).catch(e => say(e.message, "t bad"));
const pb = el("button", "yes", "انشره برابط"); pb.onclick = async () => { pb.disabled = true; pb.textContent = "… ينشر";
try { const url = await publishHtml(await siteBundle(p), p); row.after(linkRow(url)); pb.textContent = "انشر مرة أخرى"; } catch (e) { pb.textContent = "انشره برابط"; say("ما انتشر: " + e.message, "t bad"); } finally { pb.disabled = false; } };
row.append(pv, pb); }
list.append(row); }
box.append(list);
if (paths.length > 1) { const z = el("button", "yes", "تحميل الكل (ZIP)"); z.onclick = async () => { try {
if (!window.JSZip) await loadScript("https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js");
const zip = new JSZip(); for (const p of paths) { const c = await FS.read(p); const m = /^data:[^,]+;base64,(.*)$/s.exec(c); zip.file(p.replace(/^\/+/, ""), m ? m[1] : c, m ? { base64: true } : {}); } dlBlob("wonba-files.zip", await zip.generateAsync({ type: "blob" }));
} catch (e) { say(e.message, "t bad"); } }; box.append(z); }
const st = document.getElementById("fmStyle") || document.head.appendChild(Object.assign(el("style"), { id: "fmStyle",
textContent: ".fmade .fm-list{display:flex;flex-direction:column;gap:6px;margin:8px 0}.fmade .fm{display:flex;gap:8px;align-items:center}.fmade .fm-n{flex:1;font:13px ui-monospace,Consolas,monospace;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.fmade button{min-height:32px;padding:2px 12px;font-size:13px}" }));
addMsg(box);
}
/* ---------------- stop / undo ---------------- */
function stopAll(why = "زر الإيقاف الطارئ") {
let n = 0; for (const p of S.procs) { p.kill("SIGKILL").catch(() => {}); n++; } for (const t of S.ptys) { t.kill().catch(() => {}); n++; }
for (const w of S.workers) { w.terminate(); n++; } S.workers.clear(); S.abort?.abort(); S.halt = true; for (const c of S.approvals.values()) c(); S.approvals.clear();
say(`إيقاف طارئ: أُنهيت ${n} عملية وأُلغيت الطلبات المعلقة`, "t bad"); audit("emergency_stop", why + " · " + n); procsUI();
}
$("#stop").onclick = () => { if (S.eng) eng("/api/stop", {}).catch(e => say(e.message, "t bad")); stopAll(); }; $("#killAll").onclick = () => stopAll("زر إيقاف كل العمليات");
async function undoLast() { const u = S.undo.pop(); if (!u) return "لا يوجد ما يمكن التراجع عنه.";
if (u.prev === null) { await FS.trash(u.p); } else { const keep = S.undo.length; await FS.write(u.p, u.prev); S.undo.length = keep; }
audit("undo", u.p); refreshFilesSoon(); return "تم التراجع: " + R(u.p) + (u.prev === null ? " (حُذف الملف الجديد)" : " (أُعيدت النسخة السابقة)"); }
$("#undo").onclick = async () => say(await undoLast());
/* ---------------- files tab ---------------- */
let cur = ".", openFile = null, rf = 0;
const refreshFilesSoon = () => { clearTimeout(rf); rf = setTimeout(() => $("#files").classList.contains("sel") && listDir(), 300); };
async function listDir() { $("#crumb").textContent = R(cur); const ul = $("#flist"); ul.innerHTML = "";
try { const items = (await FS.ls(cur)).filter(e => e.name !== ".wonba").sort((a, b) => b.dir - a.dir || a.name.localeCompare(b.name));
if (!items.length) ul.append(el("li", "", tr("emptyDir")));
for (const it of items) { const li = el("li"); li.innerHTML = WI(it.dir ? "folder" : "file"); li.append(it.name); li.onclick = () => it.dir ? (cur = cur === "." ? it.name : cur + "/" + it.name, listDir()) : edit(cur === "." ? it.name : cur + "/" + it.name); ul.append(li); }
} catch (e) { ul.append(el("li", "", e.message)); } }
async function edit(p) { openFile = p; $("#edWrap").hidden = false; $("#edName").textContent = p; $("#editor").value = await FS.read(p).catch(e => e.message); }
$("#up").onclick = () => { cur = cur.includes("/") ? cur.replace(/\/[^/]+$/, "") : "."; listDir(); };
$("#refresh").onclick = listDir;
$("#save").onclick = async () => { if (openFile) { const r = await T.write_file({ path: openFile, content: $("#editor").value }); say(`حُفظ ${r.path} (${r.bytes} بايت)`); } };
$("#del").onclick = async () => { if (openFile) try { await T.delete_path({ path: openFile }); $("#edWrap").hidden = true; listDir(); } catch (e) { say(e.message, "t bad"); } };
$("#pv").onclick = () => openFile && preview(openFile, true).catch(e => say(e.message, "t bad"));
$("#openOs").onclick = () => openFile && T.open_path({ path: openFile }).catch(e => say(e.message, "t bad"));
/* ---------------- interactive shell (desktop) ---------------- */
$("#tCmds").onclick = () => { $("#termA").hidden = false; $("#termB").hidden = true; fitAll(); };
$("#tShell").onclick = async () => { $("#termA").hidden = true; $("#termB").hidden = false;
if (!S.full) { $("#termB").textContent = "الطرفية التفاعلية تعمل فقط داخل تطبيق سطح المكتب (بعد التثبيت ومنح الصلاحية)."; return; }
if (TB) return fitAll(); const r = mkTerm($("#termB")); if (!r) { $("#termB").textContent = "تعذّر تحميل مكتبة الطرفية (تحتاج اتصالاً أول مرة)."; return; }
[TB, fitB] = r; fitAll(); const pt = S.desk.pty.spawn(undefined, [], { cols: TB.cols, rows: TB.rows, cwd: S.ws }); S.ptys.add(pt);
pt.onData(d => TB.write(d)); pt.onExit(x => { TB.write(`\r\n[انتهت الطرفية: ${x.exitCode}]\r\n`); S.ptys.delete(pt); TB = null; }); pt.onError(e => TB?.write("\r\n" + e.message + "\r\n"));
TB.onData(d => pt.write(d)); TB.onResize(({ cols, rows }) => pt.resize(cols, rows).catch(() => {})); audit("shell_open", "pty " + S.ws); };
window.addEventListener("resize", () => { if (wide() && !document.querySelector("main>section.sel:not(#chat)")) show("term"); fitAll(); });
/* ---------------- conversations: kept by assets/conversations.js (own id and context each, projects, rename, edit, regenerate, the account copy) ---------------- */
const CV = window.WonbaConv;
async function convAsk(messages) {        // a summary through the usual path: the server's light level or a model on this computer, never a paid key
const p = curProv(); if (!p) return null;
if (p.kind === "server") { const r = await serverJSON({ model: "wonba-light", messages, max_tokens: 900, search: false }); return stripThink(r.choices?.[0]?.message?.content) || null; }
if (PRESETS[p.kind]?.local && S.full) { const r = await httpJSON(p.base.replace(/\/$/, "") + "/chat/completions", { model: p.model, messages, temperature: 0.2 }, ""); return stripThink(r.choices?.[0]?.message?.content) || null; }
return null; }
CV.attach({ say, show, persist, handle: t => handle(t), busy: () => S.busy, stop: () => { S.abort?.abort(); S.halt = true; }, ask: convAsk, audit,
hist: v => v === undefined ? S.hist : (S.hist = v), desk: () => S.full ? { fs: S.desk.fs, dir: S.ws + "/.wonba" } : null });
const chAdd = (r, t, cid, x) => CV.add(r, t, cid, x), chNew = () => CV.newChat(), chOpen = (id, q) => CV.open(id, q), chLoad = () => CV.load(), chCur = () => CV.cur(), chRender = () => CV.render(), chClear = () => CV.clearView();
/* ---------------- the brain: this site's real tools, skills and levels as a rotating 3D network that lights up when a tool runs ---------------- */
const NB = { nodes: [], byId: new Map(), links: [], rotY: 0, rotX: -0.25, zoom: 1, drag: null, pulses: [], mouse: null, hover: null, built: false };
const NB_GROUP = { files: ["الملفات", "#60a5fa"], exec: ["الأوامر والنظام", "#22d3ee"], web: ["المواقع والمعاينة", "#fbbf24"], skills: ["المهارات", "#f97316"],
look: ["المظهر", "#e879f9"], net: ["الإنترنت (الخادم)", "#34d399"], levels: ["المستويات الخمسة", "#a78bfa"], other: ["أدوات أخرى", "#94a3b8"] };
const NB_TOOL_GROUP = { list_files: "files", read_file: "files", write_file: "files", make_folder: "files", delete_path: "files", run_command: "exec",
start_process: "exec", stop_processes: "exec", open_path: "exec", system_info: "exec", create_website: "web", check_website: "web", preview_html: "web",
skill_create: "skills", skill_list: "skills", skills_add_many: "skills", skill_read: "skills", template_list: "files", template_read: "files", make_pdf: "files", make_image: "files", look_get: "look", look_update: "look" };
const nbUses = () => { try { return JSON.parse(localStorage.getItem("wonba-tool-uses") || "{}") || {}; } catch { return {}; } };
function nbCount(name) { const u = nbUses(); u[name] = (u[name] || 0) + 1; try { localStorage.setItem("wonba-tool-uses", JSON.stringify(u)); } catch {} return u[name]; }
function nbBuild() {
const uses = nbUses(), nodes = [{ id: "core", kind: "core", label: "WONBA", group: "core" }], links = [], groups = new Set();
const add = (n, g) => { groups.add(g); nodes.push({ ...n, group: g }); links.push(["g:" + g, n.id]); };
for (const name of Object.keys(SCHEMA)) add({ id: "t:" + name, kind: "tool", label: name, desc: SCHEMA[name][0], uses: uses[name] || 0 }, NB_TOOL_GROUP[name] || "other");
for (const name of ["web_search", "read_page"]) add({ id: "t:" + name, kind: "tool", label: name, desc: name === "web_search" ? "بحث في الإنترنت عن طريق خادم WONBA" : "قراءة صفحة من الإنترنت عن طريق الخادم", uses: uses[name] || 0 }, "net");
for (const [k, d] of Object.entries(DOMAINS)) add({ id: "s:" + k, kind: "skill", label: d.ti || k, desc: d.d || "", ready: true }, "skills");
for (const [k, d] of Object.entries(S.skills || {})) if (!DOMAINS[k]) add({ id: "s:" + k, kind: "skill", label: d.title || k, desc: d.description || "", ready: !!d.enabled }, "skills");
for (const [t, label] of Object.entries(TIERS)) add({ id: "l:" + t, kind: "level", label, desc: S.lv?.[t] ? `وزنه ${S.lv[t].weight} من الرصيد اليومي` : "" }, "levels");
const order = Object.keys(NB_GROUP).filter(g => groups.has(g));
for (const g of order) { nodes.splice(1 + order.indexOf(g), 0, { id: "g:" + g, kind: "group", label: NB_GROUP[g][0], group: g, tools: nodes.filter(n => n.group === g).length }); links.push(["core", "g:" + g]); }
return { nodes, links, order };
}
function nbLayout() {
const d = nbBuild(), golden = Math.PI * (3 - Math.sqrt(5)); NB.nodes = []; NB.byId = new Map();
const put = (n, x, y, z) => { const o = { ...n, x, y, z, glow: 0 }; NB.nodes.push(o); NB.byId.set(n.id, o); return o; };
put(d.nodes[0], 0, 0, 0);
d.order.forEach((g, i) => { const yv = 1 - (i / Math.max(1, d.order.length - 1)) * 2, r = Math.sqrt(1 - yv * yv), th = golden * i, R = 170;
const gx = Math.cos(th) * r * R, gy = yv * R * 0.8, gz = Math.sin(th) * r * R; put(d.nodes.find(n => n.id === "g:" + g), gx, gy, gz);
d.nodes.filter(n => n.group === g && n.kind !== "group").forEach((k, j) => { const a = golden * (j + 1) * 7.3, s = 34 + 10 * Math.sqrt(j + 1), yy = ((j % 7) - 3) * 9;
put(k, gx * 1.35 + Math.cos(a) * s, gy * 1.25 + yy + Math.sin(a) * s * 0.35, gz * 1.35 + Math.sin(a) * s); }); });
NB.links = d.links.map(([a, b]) => [NB.byId.get(a), NB.byId.get(b)]).filter(l => l[0] && l[1]);
const tools = NB.nodes.filter(n => n.kind === "tool"), acts = tools.reduce((s, n) => s + (n.uses || 0), 0);
$("#nbStats").innerHTML = `<b>${tools.length}</b> أداة حقيقية · <b>${d.order.length}</b> مجموعة · <b>${NB.nodes.filter(n => n.kind === "skill").length}</b> مهارة<br><b>${window.WONBA.conversations.list().length}</b> محادثة محفوظة · <b>${acts}</b> إجراء نُفّذ فعلاً في هذا المتصفح`;
NB.built = true;
}
function nbProject(n, w, h) { const cy = Math.cos(NB.rotY), sy = Math.sin(NB.rotY), cx = Math.cos(NB.rotX), sx = Math.sin(NB.rotX);
const x1 = n.x * cy - n.z * sy, z1 = n.x * sy + n.z * cy, y1 = n.y * cx - z1 * sx, z2 = n.y * sx + z1 * cx, f = 620 / (620 + z2) * NB.zoom * Math.min(w, h) / 620;
return { x: w / 2 + x1 * f, y: h / 2 + y1 * f, s: f, z: z2 }; }
function nbFire(name, ok) {
const t = NB.byId.get("t:" + name); const uses = typeof SCHEMA !== "undefined" && (SCHEMA[name] || name === "web_search" || name === "read_page") ? nbCount(name) : 0;
if (!t) return; t.uses = uses || (t.uses || 0) + 1; t.glow = 1; const g = NB.byId.get("g:" + t.group), c = NB.byId.get("core");
if (g) g.glow = Math.max(g.glow, 0.8); if (c) c.glow = Math.max(c.glow, 0.6); if (g && c) NB.pulses.push({ path: [c, g, t], start: performance.now(), ok });
const li = el("li", "", `${new Date().toLocaleTimeString("ar")} · ${name}${ok === false ? " (فشل)" : ""}`); $("#nbAct").prepend(li); while ($("#nbAct").children.length > 8) $("#nbAct").lastChild.remove();
}
function nbDraw() {
const cv = $("#nbCanvas"); if (!cv || !$("#mind").classList.contains("sel")) { NB.raf = 0; return; }
const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight; if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h); if (!NB.drag) NB.rotY += 0.0022;
const now = performance.now(), P = new Map(NB.nodes.map(n => [n, nbProject(n, w, h)])); ctx.lineWidth = 1;
for (const [a, b] of NB.links) { const p = P.get(a), q = P.get(b), glow = Math.max(a.glow, b.glow);
ctx.strokeStyle = glow > 0.05 ? `rgba(196,181,253,${0.25 + glow * 0.7})` : (a.kind === "core" ? "rgba(167,139,250,0.28)" : "rgba(96,165,250,0.12)"); ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke(); }
NB.pulses = NB.pulses.filter(pl => now - pl.start < 1400);
for (const pl of NB.pulses) { const k = (now - pl.start) / 1400, seg = k < 0.5 ? 0 : 1, u = (k % 0.5) * 2, p = P.get(pl.path[seg]), q = P.get(pl.path[seg + 1]);
const x = p.x + (q.x - p.x) * u, y = p.y + (q.y - p.y) * u, gr = ctx.createRadialGradient(x, y, 0, x, y, 12);
gr.addColorStop(0, pl.ok === false ? "#f87171" : "#fff"); gr.addColorStop(1, "rgba(255,255,255,0)"); ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(x, y, 12, 0, 7); ctx.fill(); }
NB.hover = null;
for (const n of [...NB.nodes].sort((a, b) => P.get(b).z - P.get(a).z)) { const p = P.get(n), col = (NB_GROUP[n.group] || ["", "#c4b5fd"])[1];
const base = n.kind === "core" ? 16 : n.kind === "group" ? 8 + Math.min(6, Math.log2(1 + (n.tools || 0))) : n.kind === "level" ? 4 : 2.2 + Math.min(4, Math.log2(1 + (n.uses || 0)));
const r = base * p.s * (1 + n.glow * 0.9);
if (n.glow > 0.02 || n.kind !== "tool") { const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 3.2); g.addColorStop(0, col + "cc"); g.addColorStop(1, col + "00"); ctx.fillStyle = g; ctx.beginPath(); ctx.arc(p.x, p.y, r * 3.2, 0, 7); ctx.fill(); }
ctx.fillStyle = n.kind === "skill" && !n.ready ? "#64748b" : col; ctx.globalAlpha = Math.max(0.35, Math.min(1, 0.55 + p.s * 0.5)); ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(1.2, r), 0, 7); ctx.fill(); ctx.globalAlpha = 1;
if (n.kind === "core" || n.kind === "group") { ctx.fillStyle = "#e6edf3"; ctx.font = `${n.kind === "core" ? 15 : 12}px system-ui`; ctx.textAlign = "center"; ctx.fillText(n.label, p.x, p.y - r - 6); }
if (NB.mouse && Math.hypot(NB.mouse.x - p.x, NB.mouse.y - p.y) < Math.max(6, r + 3)) NB.hover = n; n.glow *= 0.965; }
const hv = NB.hover; $("#nbHover").textContent = hv ? `${{ tool: "أداة", skill: "مهارة", level: "مستوى" }[hv.kind] || "قسم"}: ${hv.label}${hv.kind === "tool" ? " — نُفّذت " + (hv.uses || 0) + " مرة" : ""}${hv.desc ? "\n" + String(hv.desc).slice(0, 140) : ""}` : "";
NB.raf = requestAnimationFrame(nbDraw);
}
function nbOpen() { nbLayout(); if (!NB.raf) NB.raf = requestAnimationFrame(nbDraw); }
(function nbInput() { const cv = $("#nbCanvas"); if (!cv) return; let pinch = 0;
const at = (x, y) => { const r = cv.getBoundingClientRect(); NB.mouse = { x: x - r.left, y: y - r.top }; };
const drag = (x, y) => { if (NB.drag) { NB.rotY = NB.drag.ry + (x - NB.drag.x) * 0.008; NB.rotX = Math.max(-1.2, Math.min(1.2, NB.drag.rx + (y - NB.drag.y) * 0.006)); } };
cv.addEventListener("mousedown", e => { NB.drag = { x: e.clientX, y: e.clientY, ry: NB.rotY, rx: NB.rotX }; }); window.addEventListener("mouseup", () => { NB.drag = null; });
cv.addEventListener("mousemove", e => { at(e.clientX, e.clientY); drag(e.clientX, e.clientY); });
cv.addEventListener("wheel", e => { e.preventDefault(); NB.zoom = Math.max(0.5, Math.min(2.6, NB.zoom * (e.deltaY < 0 ? 1.1 : 0.9))); }, { passive: false });
cv.addEventListener("touchstart", e => { const t = e.touches; if (t.length === 2) pinch = Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY); else { NB.drag = { x: t[0].clientX, y: t[0].clientY, ry: NB.rotY, rx: NB.rotX }; at(t[0].clientX, t[0].clientY); } }, { passive: true });
cv.addEventListener("touchmove", e => { const t = e.touches; if (t.length === 2 && pinch) { const d = Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY); NB.zoom = Math.max(0.5, Math.min(2.6, NB.zoom * d / pinch)); pinch = d; } else drag(t[0].clientX, t[0].clientY); }, { passive: true });
cv.addEventListener("touchend", () => { NB.drag = null; pinch = 0; });
})();
/* ---------------- startup ---------------- */
function brain() { const c = $("#brainChip"), p = curProv(); c.textContent = S.eng ? tr("brainEng") : p ? `${plabel(p.kind)}${p.model ? " · " + p.model : ""}` : tr("brainNone"); c.classList.toggle("on", !!(p || S.eng)); }
function modeChip() { const c = $("#modeChip"); c.textContent = tr(S.eng ? "modeEng" : S.full ? "modeDesk" : "modeBrowser"); c.classList.toggle("on", !!(S.full || S.eng)); }
async function persist() { if (S.full) S.desk.fs.writeFile(S.ws + "/.wonba/chat.json", JSON.stringify(S.hist.slice(-40)), "utf8").catch(() => {}); else try { localStorage.setItem("wonba-hist", JSON.stringify(S.hist.slice(-40))); } catch {} }
function icon() { const c = document.createElement("canvas"); c.width = c.height = 256; const g = c.getContext("2d"); g.fillStyle = "#141517"; g.fillRect(0, 0, 256, 256);
g.fillStyle = "#ff4f00"; g.beginPath(); g.arc(128, 128, 92, 0, 7); g.fill(); g.fillStyle = "#fff"; g.font = "bold 120px sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("W", 128, 136); return c.toDataURL("image/png"); }
async function enableDesktop() {
const d = S.desk; S.win = (await d.os.platform()) === "win32"; S.home = (await d.os.homedir()).replace(/\\/g, "/"); S.ws = S.home + "/WONBA_Workspace";
await d.fs.mkdir(S.ws + "/.wonba", { recursive: true }); S.full = true; modeChip(); $("#banner").textContent = "";
try { S.hist = JSON.parse(await d.fs.readFile(S.ws + "/.wonba/chat.json", "utf8")); say(`استُعيدت ${S.hist.length / 2 | 0} رسالة من الجلسة السابقة.`, "t"); } catch {}
if (await d.permissions.state("shortcuts").catch(() => "") === "granted") d.globalShortcut.register("CmdOrCtrl+Shift+X", () => stopAll("اختصار Ctrl+Shift+X")).catch(() => {});
say(`متصل بجهازك. مساحة العمل: ${S.ws}`, "t ok"); audit("connected", S.ws); listDir(); await loadProv(); await loadSkills();
}
function composerLayout() { const row = el("div", "crow"); row.append($("#mPick"), el("span", "hsp"), $("#send")); $("#composer").append(row); }
async function boot() {
composerLayout();
const r = mkTerm($("#termA")); if (r) [TA, fitA] = r; applyLang(); if (wide()) show("term");
try { const s = JSON.parse(localStorage.getItem("wonba-vfs") || "null"); if (s) { S.vfs = s.f || {}; S.vdirs = new Set(s.d || ["."]); } S.hist = JSON.parse(localStorage.getItem("wonba-hist") || "[]"); } catch {}
modeChip(); loadProv(); loadSkills();
hero(); chLoad(); if (chCur()?.msgs.length) chOpen(CV.id(), true);
applyLook({}); loadLook(); ownerChip(); accountUI(); notifInit();
if (lsGet("wonba.ownerKey")) lookApi({ action: "check" }).then(() => { S.ownerOk = true; ownerChip(); }).catch(() => {});
for (const [id, t, f] of [["lookBtn", "ابدأ", () => { show("chat"); $("#inp").value = "حسّن مظهر الواجهة: "; $("#inp").focus(); }], ["ownerBtn", "تفعيل", ownerUI]]) { const b = el("button", "", t); b.id = id; b.onclick = f; $("#tabs").append(b); }
let saved = ""; try { saved = localStorage.getItem("wonba-engine") || ""; } catch {}
{ const h = /^#engine=(.+)$/.exec(location.hash); if (h) { saved = decodeURIComponent(h[1]); history.replaceState(null, "", location.pathname); } }   // opened from the app: link at once
const cb = el("button", ""); cb.id = "linkBtn"; cb.innerHTML = (window.WI ? WI("link") : "") + '<span class="lbl">ربط بجهازي</span>'; cb.title = "شغّل تطبيق WONBA على ويندوز أو لينكس ثم اربطه هنا"; cb.onclick = connectUI; $("header").insertBefore(cb, $("#stop"));
if (saved) connectEngine(saved).catch(() => {});
}
/* ---------------- Custom Agents: a stored name + instructions + an allow-list of the real tools above ----------------
   Server (server/src/custom_agents.ts) only stores the definition, per signed-in account. The one real place a tool
   call ever becomes an action is the loop inside runProvider() above: this is where opts.allowedTools is enforced,
   even if the model tries a tool outside the list. See docs/systems/web-custom-agents.md. */
const CA = { agents: [], editing: null, runs: [], pollers: {} };
// Background ("تشغيل في الخلفية") eligibility: ONLY tools whose real effect still means something with no browser
// tab and no visitor's computer involved (a per-run cloud workspace, not the live tab's own S.vfs/S.skills) — see
// docs/systems/web-persistent-agent-runs.md section 2/4. Kept in sync, by comment, with ELIGIBLE_BG_TOOLS in
// server/src/agent_runs.ts, which independently re-checks this (never trust the client-side check alone).
const BG_ELIGIBLE_TOOLS = new Set(["list_files", "read_file", "write_file", "make_folder", "delete_path", "skill_create", "skill_list", "create_website"]);
/* ---------------- real-step checklist (docs/systems/web-agent-step-checklist.md) ----------------
   Every function below is pure (array/object in, array/object out, no DOM/network) so it can be — and was —
   verified in isolation with a plain Node script; only caRenderChecklist touches the DOM. Nothing here invents a
   phase: each item comes from a real event runProvider() fires at the point a model turn actually returns or a
   tool call actually executes/is refused (foreground), or from a run's own persisted log/status (background). */
// one real HTTP round trip to the model just started/returned, or one real tool call just executed/was refused —
// see opts.onStep in runProvider() above. Folds a stream of these events into the checklist shown so far.
function caReduceStep(steps, ev) {
  const next = steps.slice();
  if (ev.kind === "turn_start") { next.push({ label: `خطوة ${ev.step + 1}: بانتظار رد النموذج`, state: "active" }); return next; }
  if (ev.kind === "turn") {
    const last = next[next.length - 1];
    if (last && last.state === "active" && /بانتظار رد النموذج/.test(last.label)) next[next.length - 1] = { label: `خطوة ${ev.step + 1}: ورد رد من النموذج`, state: "done" };
    return next;
  }
  if (ev.kind === "tool") { next.push({ label: "تنفيذ: " + ev.name, state: ev.ok ? "done" : "error" }); return next; }
  if (ev.kind === "done") { next.push({ label: "اكتمل", state: "done" }); return next; }
  if (ev.kind === "limit") { next.push({ label: "توقف بعد الحد الأقصى من الخطوات دون إنهاء المهمة", state: "error" }); return next; }
  return next;
}
// a background run's own persisted status + log (server/src/agent_runs.ts: one real log entry per real tool call,
// plus the run's own real status transitions) — never re-derived, never guessed, only read.
function caBgSteps(run) {
  if (!run) return [];
  if (run.status === "dispatch_failed") return [{ label: "إرسال الطلب", state: "error" }];
  const steps = [{ label: "إرسال الطلب", state: "done" }];
  for (const e of run.log || []) {
    if (e.kind === "tool") steps.push({ label: "تنفيذ: " + e.name, state: e.ok ? "done" : "error" });
  }
  if (run.status === "queued") steps.push({ label: "في الانتظار لبدء التنفيذ", state: "active" });
  else if (run.status === "running") steps.push({ label: "يعمل الآن", state: "active" });
  else if (run.status === "done") steps.push({ label: "اكتمل", state: "done" });
  else if (run.status === "failed") steps.push({ label: "فشل", state: "error" });
  return steps;
}
function caRenderChecklist(container, steps) {
  if (!container) return;
  container.replaceChildren();
  if (!steps.length) return;
  const ol = el("ol", "ca-steps");
  steps.forEach((s) => { const li = el("li", "ca-step ca-step-" + s.state); li.append(el("span", "ca-step-ico"), el("span", "ca-step-label", s.label)); ol.append(li); });
  container.append(ol);
}
async function caApi(method, path, body) {
const api = (window.WONBA_API || "").replace(/\/+$/, ""); if (!api) throw new Error("الخادم غير متصل");
const tok = (await authSession().catch(() => null))?.access_token || "";
if (!tok) throw new Error("سجّل الدخول أولاً (من «حسابي») لإنشاء وكلاء مخصصة واستخدامها");
const r = await fetch(api + path, { method, headers: { "Content-Type": "application/json", Authorization: "Bearer " + tok }, body: body ? JSON.stringify(body) : undefined });
const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error?.message || ("HTTP " + r.status)); return j;
}
function caToolCatalog() { return TOOLS.map(t => ({ name: t.name, description: t.description })); }
function caRenderTools(selected) {
const sel = new Set(selected || []), box = $("#caTools"); box.replaceChildren();
for (const t of caToolCatalog()) {
const l = el("label", "ca-chk"); l.dir = "ltr";
const c = el("input"); c.type = "checkbox"; c.value = t.name; c.checked = sel.has(t.name);
l.append(c, " " + t.name, el("span", "muted", " — " + (t.description || "").slice(0, 90)));
box.append(l);
}
}
function caResetForm() {
CA.editing = null; $("#caName").value = ""; $("#caInstr").value = ""; $("#caSave").textContent = "إنشاء الوكيل";
$("#caCancelEdit").hidden = true; caRenderTools([]);
}
async function caLoad() {
const out = $("#caOut"), list = $("#caList"), signedIn = !!lsGet("wonba.session");
$("#caForm").hidden = !signedIn; $("#caSignin").hidden = signedIn;
if (!signedIn) { list.replaceChildren(); return; }
out.textContent = "";
try { const r = await caApi("GET", "/api/custom_agents"); CA.agents = r.agents || []; if (!CA.editing) caRenderTools([]); }
catch (e) { out.textContent = e.message; return; }
caLoadRuns();
list.replaceChildren();
if (!CA.agents.length) { list.append(el("li", "muted", "ما أنشأت أي وكيل مخصص بعد.")); return; }
for (const a of CA.agents) {
const li = el("li", ""); li.dir = "auto";
li.append(el("div", "", `${a.name} — ${a.tools.length} ${a.tools.length === 1 ? "أداة" : "أدوات"}`));
li.append(el("div", "muted", (a.instructions || "").slice(0, 160)));
const bar = el("div", "row");
const run = el("button", "yes", "تشغيل"); run.type = "button"; run.onclick = () => caOpenRun(a);
const edit = el("button", "", "تعديل"); edit.type = "button"; edit.onclick = () => caEdit(a);
const del = el("button", "no", "حذف"); del.type = "button"; del.onclick = async () => {
if (!confirm(`حذف الوكيل «${a.name}»؟`)) return;
try { await caApi("POST", `/api/custom_agents/${a.id}/delete`, {}); caLoad(); } catch (e) { out.textContent = e.message; }
};
bar.append(run, edit, del); li.append(bar); list.append(li);
}
}
function caEdit(a) {
CA.editing = a.id; $("#caName").value = a.name; $("#caInstr").value = a.instructions;
$("#caSave").textContent = "حفظ التعديل"; $("#caCancelEdit").hidden = false;
caRenderTools(a.tools); $("#caName").scrollIntoView({ behavior: "smooth" });
}
function caOpenRun(a) {
const box = $("#caRunBox"); box.hidden = false; box.dataset.agent = a.id;
$("#caRunTitle").textContent = "تشغيل: " + a.name; $("#caRunMsg").value = "";
const eligible = a.tools.every(t => BG_ELIGIBLE_TOOLS.has(t));
const bg = $("#caRunBg"), note = $("#caRunBgNote");
bg.hidden = !eligible; bg.querySelector("input").checked = false;
if (eligible) { note.hidden = true; note.textContent = ""; }
else {
const bad = a.tools.filter(t => !BG_ELIGIBLE_TOOLS.has(t));
note.hidden = false; note.textContent = `هذا الوكيل يستخدم ${bad.length === 1 ? "أداة" : "أدوات"} (${bad.join("، ")}) لا تعمل إلا وأنت أمام جهازك، فلا يمكن تشغيله في الخلفية — فقط أثناء بقاء الصفحة مفتوحة.`;
}
box.scrollIntoView({ behavior: "smooth" });
}
async function caRunBackground(agent, text) {
const out = $("#caOut");
try {
const r = await caApi("POST", "/api/custom_agents/runs", { agent_id: agent.id, task: text });
out.textContent = (r.note || "تم إرسال التشغيل.") + (r.run_id ? `\nمعرّف التشغيل: ${r.run_id} (تابعه بالأمر /agentstatus ${r.run_id} أو من «الطلبات الجارية» أدناه)` : "");
$("#caRunBox").hidden = true; caLoadRuns();
} catch (e) { out.textContent = e.message; }
}
async function caRun() {
const box = $("#caRunBox"), agent = CA.agents.find(x => x.id === box.dataset.agent); if (!agent) return;
const text = $("#caRunMsg").value.trim(); if (!text) return;
if (!$("#caRunBg").hidden && $("#caRunBg").querySelector("input").checked) return caRunBackground(agent, text);
const prov = curProv(); if (!prov) { say(tr("noModel") + help()); return; }
document.body.classList.add("started"); show("chat");
const u = el("div", "m u", `[${agent.name}] ${text}`); addMsg(u);
const bubble = say("… يفكر"); S.busy = true;
const checklist = el("div", "ca-checklist"); bubble.after(checklist);
let steps = [];
const onStep = (ev) => { steps = caReduceStep(steps, ev); caRenderChecklist(checklist, steps); };
const block = `\n\nYou are now acting ONLY as the custom agent "${agent.name}". Follow these instructions exactly:\n${agent.instructions}\nYou may use ONLY these tools: ${agent.tools.length ? agent.tools.join(", ") : "(none — answer in words only)"}. Any other tool is refused even if you try it.`;
try {
const out = await runProvider(text, prov, bubble, { allowedTools: agent.tools, agentBlock: block, onStep });
bubble.innerHTML = mdToHtml(out); audit("custom_agent_run", agent.name + ": " + text.slice(0, 200));
} catch (e) { bubble.textContent = e.message; bubble.classList.add("bad"); }
finally { S.busy = false; }
}
// the "الطلبات الجارية" panel: each item gets its own real-step checklist (caBgSteps), built from exactly what the
// run's own GET endpoint returns (log + status) — a run still queued/running is polled every 4s while this panel
// is open (stopped the moment the real status leaves queued/running), so the checklist updates with no action
// from the user; see docs/systems/web-agent-step-checklist.md.
async function caLoadRuns() {
const list = $("#caRunsList"); if (!list) return;
try { const r = await caApi("GET", "/api/custom_agents/runs"); CA.runs = r.runs || []; }
catch { return; }
for (const t of Object.values(CA.pollers)) clearInterval(t);
CA.pollers = {};
list.replaceChildren();
if (!CA.runs.length) { list.append(el("li", "muted", "لا توجد تشغيلات في الخلفية بعد.")); return; }
const ST = { queued: "في الانتظار", running: "يعمل الآن", done: "انتهى", failed: "فشل", dispatch_failed: "لم يبدأ (راجع إعداد الخادم)" };
for (const r of CA.runs) {
const agent = CA.agents.find(x => x.id === r.agent_id);
const li = el("li", ""); li.dir = "auto"; li.dataset.runId = r.id;
li.append(el("div", "", `${agent ? agent.name : r.agent_id} — ${r.task.slice(0, 80)}`));
const statusLine = el("div", "muted", "الحالة: " + (ST[r.status] || r.status));
li.append(statusLine);
const checklist = el("div", "ca-checklist"); li.append(checklist);
caRenderChecklist(checklist, caBgSteps(r));
const resultLine = el("div", "muted", r.result ? r.result.slice(0, 300) : ""); if (r.result) li.append(resultLine);
const refresh = el("button", "", "تحديث"); refresh.type = "button";
const poll = async () => {
try {
const j = await caApi("GET", `/api/custom_agents/runs/${r.id}`);
statusLine.textContent = "الحالة: " + (ST[j.run.status] || j.run.status);
caRenderChecklist(checklist, caBgSteps(j.run));
if (j.run.result) { resultLine.textContent = j.run.result.slice(0, 300); if (!resultLine.isConnected) li.append(resultLine); }
if (j.run.status !== "queued" && j.run.status !== "running" && CA.pollers[r.id]) { clearInterval(CA.pollers[r.id]); delete CA.pollers[r.id]; }
} catch (e) { statusLine.textContent = e.message; }
};
refresh.onclick = poll;
li.append(refresh); list.append(li);
if (r.status === "queued" || r.status === "running") CA.pollers[r.id] = setInterval(poll, 4000);
}
}
/* ---------------- a real notification channel (docs/systems/notifications.md) ----------------
   A bell + unread badge in the header, polling GET /api/notifications while signed in (every 15s — slower than
   the 4s "الطلبات الجارية" in-flight poll above, since a background notification waiting a few extra seconds is
   not a regression the way a running step checklist would be). Opening the dropdown marks every currently-unread
   row read. Clicking one for a finished background Custom Agent run switches to "الوكلاء المخصصة" and scrolls to
   that run's own real-step checklist (caBgSteps), the same place it is already tracked. */
const NOTIF = { items: [], unread: 0, timer: 0, open: false };
function notifBell() {
  let b = $("#notifBell");
  if (!b) {
    b = el("button"); b.id = "notifBell"; b.type = "button"; b.title = "الإشعارات"; b.hidden = true;
    b.innerHTML = "🔔"; const badge = el("span", "notif-badge", "0"); badge.id = "notifBadge"; badge.hidden = true; b.append(badge);
    b.onclick = (e) => { e.stopPropagation(); notifTogglePanel(); };
    $("header").insertBefore(b, $("#stop"));
    const panel = el("div", "notif-panel"); panel.id = "notifPanel"; panel.hidden = true;
    const bar = el("div", "bar"); bar.append(el("strong", "", "الإشعارات"));
    const ul = el("ul"); ul.id = "notifList"; panel.append(bar, ul);
    document.body.append(panel);
    document.addEventListener("click", (e) => { if (NOTIF.open && !panel.contains(e.target) && e.target !== b) notifTogglePanel(false); });
  }
  return b;
}
function notifRender() {
  const list = $("#notifList"); if (!list) return;
  list.replaceChildren();
  if (!NOTIF.items.length) { list.append(el("li", "muted", "لا توجد إشعارات بعد.")); return; }
  for (const n of NOTIF.items) {
    const li = el("li", "notif-item" + (n.read ? "" : " unread"));
    li.append(el("div", "notif-title", n.title), el("div", "notif-msg", n.message));
    const d = new Date(n.created_at); li.append(el("div", "notif-time", d.toLocaleString("ar")));
    li.onclick = () => notifOpen(n);
    list.append(li);
  }
}
async function notifLoad() {
  if (!lsGet("wonba.session")) { notifBell().hidden = true; return; }
  let r; try { r = await caApi("GET", "/api/notifications"); } catch { return; }
  NOTIF.items = r.notifications || []; NOTIF.unread = r.unread || 0;
  const b = notifBell(); b.hidden = false;
  const badge = $("#notifBadge");
  badge.hidden = !NOTIF.unread; badge.textContent = NOTIF.unread > 99 ? "99+" : String(NOTIF.unread);
  if (NOTIF.open) notifRender();
}
function notifTogglePanel(force) {
  const panel = $("#notifPanel"); if (!panel) return;
  NOTIF.open = force !== undefined ? force : !NOTIF.open;
  panel.hidden = !NOTIF.open;
  if (NOTIF.open) { notifRender(); notifMarkAllRead(); }
}
async function notifMarkAllRead() {
  const unread = NOTIF.items.filter(n => !n.read);
  for (const n of unread) { n.read = true; try { await caApi("POST", `/api/notifications/${n.id}/read`, {}); } catch {} }
  if (unread.length) { NOTIF.unread = 0; $("#notifBadge").hidden = true; notifRender(); }
}
function notifOpen(n) {
  notifTogglePanel(false);
  if (n.kind === "agent_run") {
    show("agents");
    caLoad().then(() => {
      const li = $(`#caRunsList li[data-run-id="${n.ref_id}"]`);
      if (li) { li.scrollIntoView({ behavior: "smooth", block: "center" }); li.style.outline = "2px solid var(--accent)"; setTimeout(() => { li.style.outline = ""; }, 2000); }
    });
  } else if (n.kind === "skill_request") {
    show("skills");
  } else if (n.kind === "gpu_train") {
    location.href = "models-lab.html";
  }
}
function notifInit() {
  notifBell(); notifLoad();
  clearInterval(NOTIF.timer);
  NOTIF.timer = setInterval(notifLoad, 15000);
}
$("#caSave").onclick = async () => {
const name = $("#caName").value.trim(), instructions = $("#caInstr").value.trim();
const tools = Array.from($("#caTools").querySelectorAll("input:checked")).map(c => c.value);
const out = $("#caOut");
if (!name || !instructions) { out.textContent = "اكتب اسم الوكيل وتعليماته."; return; }
try {
if (CA.editing) await caApi("POST", `/api/custom_agents/${CA.editing}/update`, { name, instructions, tools });
else await caApi("POST", "/api/custom_agents", { name, instructions, tools });
out.textContent = ""; caResetForm(); caLoad();
} catch (e) { out.textContent = e.message; }
};
$("#caCancelEdit").onclick = caResetForm;
$("#caRunGo").onclick = () => caRun().catch(e => say(e.message, "t bad"));
$("#caRunCancel").onclick = () => { $("#caRunBox").hidden = true; };
$("#caRunsRefresh").onclick = () => caLoadRuns();
caResetForm();
/* ---------------- screen control panel: starts a run on the PC engine and shows every step with its picture ---------------- */
(() => {
const sc = { id: "", timer: 0, urls: new Map() };
const box = $("#scSteps"), stat = $("#scStatus");
const need = () => { if (!S.eng) { stat.textContent = "اربط محرك WONBA أولاً من زر «ربط بجهازي» في الأعلى، فالموقع وحده لا يتحكم بشاشتك."; return false; } return true; };
async function pic(name) {
  if (sc.urls.has(name)) return sc.urls.get(name);
  const r = await fetch(S.eng.base + "/api/screenshots/" + encodeURIComponent(name), { headers: { "X-WONBA-Token": S.eng.token } });
  if (!r.ok) throw new Error("HTTP " + r.status);
  const u = URL.createObjectURL(await r.blob()); sc.urls.set(name, u); return u;
}
async function refresh() {
  if (!sc.id || !S.eng) return;
  let run; try { run = (await eng("/api/computer/" + sc.id)).run; } catch (e) { stat.textContent = e.message; return; }
  const done = !["starting", "running", "paused"].includes(run.status);
  stat.textContent = `الحالة: ${run.status} · الخطوات ${run.steps.length}${run.max_steps ? "/" + run.max_steps : ""}` + (run.result ? " · " + run.result : "");
  for (const st of run.steps) {
    if (box.querySelector(`[data-n="${st.n}"]`)) continue;
    const d = el("div", "m t " + (st.verify && st.verify.ok === false ? "bad" : "ok")); d.dataset.n = st.n;
    d.append(el("div", "", `${st.n}. ${st.say || (st.action && st.action.type) || ""}`));
    if (st.thought) d.append(el("div", "thought", st.thought));
    d.append(el("div", "", st.outcome || ""));
    const name = st.shot && String(st.shot.path || st.shot).split(/[\\/]/).pop();
    if (name) pic(name).then(u => { const im = el("img"); im.src = u; im.style.cssText = "max-width:100%;border-radius:8px;margin-top:6px;border:1px solid var(--line)"; d.append(im); }).catch(() => {});
    box.append(d);
  }
  if (done) { clearInterval(sc.timer); sc.timer = 0; $("#scGo").disabled = false; }
}
$("#scGo").onclick = async () => {
  if (!need()) return; const goal = $("#scGoal").value.trim(); if (!goal) { stat.textContent = "اكتب المهمة أولاً"; return; }
  $("#scGo").disabled = true; box.replaceChildren(); stat.textContent = "… يبدأ";
  try { const j = await eng("/api/computer/start", { goal, mode: $("#scMode").value });
    sc.id = j.id || (j.run && j.run.id) || ""; if (!sc.id) throw new Error("لم يرجع المحرك رقم الجلسة");
    clearInterval(sc.timer); sc.timer = setInterval(refresh, 2000); refresh();
  } catch (e) { stat.textContent = e.message; $("#scGo").disabled = false; }
};
for (const [id, act] of [["#scPause", "pause"], ["#scResume", "resume"], ["#scStop", "stop"]])
  $(id).onclick = async () => { if (!need() || !sc.id) return; try { await eng(`/api/computer/${sc.id}/${act}`, {}); refresh(); } catch (e) { stat.textContent = e.message; } };
})();
boot();
}
