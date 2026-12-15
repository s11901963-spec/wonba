// Background ("persistent") Custom Agent runs: see docs/systems/web-persistent-agent-runs.md for the full design
// and the honest boundary this enforces. A Custom Agent (custom_agents.ts) whose whole allow-list sits inside
// ELIGIBLE_BG_TOOLS can be run in the background: this file stores the run, hands the step-loop to a GitHub
// Actions runner (repository_dispatch, same mechanism as skills.ts's requestSkill, reusing GH_DISPATCH_TOKEN —
// no new secret), and is the one real server-side place a tool call in this path is checked against the run's own
// allow-list before ever touching this run's small per-run "cloud workspace" (its own JSON columns here, never the
// visitor's computer, never the browser's own localStorage/S.vfs — a background run's files are their own thing).
import { z } from "zod";
import type { Db, Stmt } from "./store";
import type { Env } from "./index";
import { notifyUser } from "./notifications";

export const AGENT_RUN_REPO = "s11901963-spec/wonba";
const DISPATCH_EVENT = "agent-run";

// The only tools whose real effect can honestly keep happening with no browser tab and no visitor's computer
// involved at all — see docs/systems/web-persistent-agent-runs.md section 2/4 for why each of the others is not
// here. Kept in sync, by comment, with the identical list in site/wonba-app.js (BG_ELIGIBLE_TOOLS).
export const ELIGIBLE_BG_TOOLS: ReadonlySet<string> = new Set([
  "list_files", "read_file", "write_file", "make_folder", "delete_path",
  "skill_create", "skill_list", "create_website",
]);

export const RUN_LIMITS = {
  runsPerAccount: 20,
  taskChars: 4000,
  maxToolCalls: 60,
  maxLogEntries: 200,
  maxWorkspaceChars: 300_000,
  maxWorkspaceEntries: 300,
} as const;

const ID = /^[A-Za-z0-9_-]{4,64}$/u;

interface AgentRow { id: string; name: string; instructions: string; tools: string }
interface RunRow {
  id: string; agent_id: string; token: string; task: string; instructions: string; tools: string;
  status: string; log: string; workspace: string; skills: string; result: string; created: number; updated: number;
  user_id?: number;
}

export interface RunCaller { readonly kind: string; readonly userId: number | null }
export interface RunHelpers {
  readonly reply: (status: number, body: unknown) => Response;
  readonly fail: (status: number, message: string) => Response;
  readonly body: () => Promise<unknown>;
}

function newId(prefix: string): string {
  const b = crypto.getRandomValues(new Uint8Array(12));
  let s = "";
  for (const x of b) s += x.toString(36).padStart(2, "0");
  return prefix + "-" + s.slice(0, 20);
}

function wireRun(r: RunRow): Record<string, unknown> {
  let tools: unknown = [], log: unknown = [];
  try { tools = JSON.parse(r.tools); } catch { tools = []; }
  try { log = JSON.parse(r.log); } catch { log = []; }
  return {
    id: r.id, agent_id: r.agent_id, task: r.task, status: r.status,
    tools: Array.isArray(tools) ? tools : [], log: Array.isArray(log) ? log.slice(-RUN_LIMITS.maxLogEntries) : [],
    result: r.result, created: r.created, updated: r.updated,
  };
}

function appendLog(logJson: string, entry: Record<string, unknown>): string {
  let log: unknown[] = [];
  try { const p = JSON.parse(logJson); if (Array.isArray(p)) log = p; } catch { log = []; }
  log.push({ t: Date.now(), ...entry });
  if (log.length > RUN_LIMITS.maxLogEntries) log = log.slice(-RUN_LIMITS.maxLogEntries);
  return JSON.stringify(log);
}

/* -------- website starter files: verbatim port of siteFiles() in site/wonba-app.js (kept in sync by comment,
   same honesty note as docs/systems/web-persistent-agent-runs.md section 3) -------- */
function siteFiles(name: string, desc: string): Record<string, string> {
  const title = (desc || name).trim().slice(0, 60) || name;
  const html = `<!DOCTYPE html>\n<html lang="ar" dir="rtl">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1">\n<title>${title}</title>\n<link rel="stylesheet" href="style.css">\n</head>\n<body>\n<header><h1>${title}</h1><p>موقع أنشأه WONBA ويمكنك تعديله من تبويب الملفات.</p></header>\n<main>\n<section class="cards">\n<article><h2>من نحن</h2><p>اكتب هنا نبذة عن مشروعك.</p></article>\n<article><h2>خدماتنا</h2><p>أضف خدماتك أو منتجاتك هنا.</p></article>\n<article><h2>تواصل</h2><form id="f"><input id="email" type="email" placeholder="بريدك الإلكتروني" required><button>إرسال</button></form><p id="msg"></p></article>\n</section>\n<button id="like">إعجاب <span id="n">0</span></button>\n</main>\n<footer>© ${new Date().getFullYear()} ${title}</footer>\n<script src="script.js"></script>\n</body>\n</html>\n`;
  const css = `body{margin:0;font-family:system-ui,sans-serif;background:#f6f5f2;color:#1b1b1b}header{padding:48px 6vw;background:#1b1b1b;color:#fff}h1{margin:0 0 8px;font-size:clamp(28px,5vw,48px)}main{padding:24px 6vw}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}article{background:#fff;border-radius:14px;padding:18px;box-shadow:0 2px 10px #0001}input,button{font:inherit;padding:10px;border-radius:10px;border:1px solid #ccc;margin-top:6px}button{background:#ff4f00;color:#fff;border:0;cursor:pointer}#like{margin-top:20px}footer{padding:24px 6vw;color:#666}\n`;
  const js = `let n=0;document.getElementById("like").onclick=()=>{document.getElementById("n").textContent=++n};\ndocument.getElementById("f").onsubmit=e=>{e.preventDefault();const v=document.getElementById("email").value;document.getElementById("msg").textContent=/^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$/.test(v)?"شكراً، وصلتنا رسالتك":"البريد غير صحيح";};\n`;
  return { [name + "/index.html"]: html, [name + "/style.css"]: css, [name + "/script.js"]: js };
}

function workspaceChars(ws: Record<string, string>): number {
  let n = 0;
  for (const k in ws) n += k.length + (ws[k] ?? "").length;
  return n;
}

/* -------- the one real place a tool call in this path is executed (or refused) -------- */
function runTool(run: RunRow, name: string, args: Record<string, unknown>): { ok: boolean; result?: unknown; error?: string } {
  const allowed: unknown = (() => { try { return JSON.parse(run.tools); } catch { return []; } })();
  const allowList = new Set(Array.isArray(allowed) ? (allowed as unknown[]).map(String) : []);
  if (!ELIGIBLE_BG_TOOLS.has(name) || !allowList.has(name)) {
    return { ok: false, error: `tool '${name}' not allowed for this background run` };
  }
  let ws: Record<string, string> = {};
  try { const p = JSON.parse(run.workspace); if (p && typeof p === "object") ws = p as Record<string, string>; } catch { ws = {}; }
  let skills: Record<string, unknown> = {};
  try { const p = JSON.parse(run.skills); if (p && typeof p === "object") skills = p as Record<string, unknown>; } catch { skills = {}; }

  const path = String(args.path ?? "").replace(/^\/+/, "").replace(/\.\.(\/|$)/g, "");
  switch (name) {
    case "list_files": {
      const prefix = path && path !== "." ? path.replace(/\/+$/, "") + "/" : "";
      const names = Object.keys(ws).filter((p) => p.startsWith(prefix)).sort();
      return { ok: true, result: { path: path || ".", files: names } };
    }
    case "read_file": {
      if (!(path in ws)) return { ok: false, error: "الملف غير موجود في مساحة هذا التشغيل: " + path };
      return { ok: true, result: ws[path]?.slice(0, 20000) };
    }
    case "write_file": {
      const content = String(args.content ?? "");
      if (!path) return { ok: false, error: "path مطلوب" };
      const next = { ...ws, [path]: content };
      if (Object.keys(next).length > RUN_LIMITS.maxWorkspaceEntries || workspaceChars(next) > RUN_LIMITS.maxWorkspaceChars) {
        return { ok: false, error: "تجاوز الحد الأقصى لحجم مساحة هذا التشغيل." };
      }
      ws = next;
      run.workspace = JSON.stringify(ws);
      return { ok: true, result: { path, bytes: content.length } };
    }
    case "make_folder": {
      // this workspace is a flat path->content map (same shape as list_files above); a folder needs no entry of
      // its own, it exists the moment any file is written under it — but record the intent so an empty folder
      // still shows up in list_files, same way the browser's S.vdirs does.
      const marker = path.replace(/\/+$/, "") + "/.keep";
      const next = { ...ws, [marker]: "" };
      if (Object.keys(next).length > RUN_LIMITS.maxWorkspaceEntries) return { ok: false, error: "تجاوز الحد الأقصى لعدد الملفات." };
      ws = next;
      run.workspace = JSON.stringify(ws);
      return { ok: true, result: { created: path } };
    }
    case "delete_path": {
      const next: Record<string, string> = {};
      let removed = 0;
      for (const [p, c] of Object.entries(ws)) { if (p === path || p.startsWith(path.replace(/\/+$/, "") + "/")) { removed += 1; continue; } next[p] = c; }
      ws = next;
      run.workspace = JSON.stringify(ws);
      return { ok: true, result: { removed } };
    }
    case "create_website": {
      const site = String(args.name ?? "my-site").replace(/[^\w؀-ۿ-]/g, "-") || "my-site";
      const files = siteFiles(site, String(args.description ?? ""));
      const next = { ...ws, ...files };
      if (Object.keys(next).length > RUN_LIMITS.maxWorkspaceEntries || workspaceChars(next) > RUN_LIMITS.maxWorkspaceChars) {
        return { ok: false, error: "تجاوز الحد الأقصى لحجم مساحة هذا التشغيل." };
      }
      ws = next;
      run.workspace = JSON.stringify(ws);
      return { ok: true, result: { folder: site, files: ["index.html", "style.css", "script.js"] } };
    }
    case "skill_create": {
      const n = String(args.name ?? "").toLowerCase().trim().replace(/[^a-z0-9؀-ۿ-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
      if (!n) return { ok: false, error: "اسم المهارة مطلوب" };
      const instructions = String(args.instructions ?? "").trim();
      if (!instructions) return { ok: false, error: "تعليمات المهارة مطلوبة" };
      const triggersRaw = args.triggers;
      const triggers = (Array.isArray(triggersRaw) ? triggersRaw : String(triggersRaw ?? "").split(/[,،]/))
        .map((x) => String(x).trim()).filter(Boolean).slice(0, 20);
      skills = { ...skills, [n]: { title: String(args.title ?? n), description: String(args.description ?? ""), instructions: instructions.slice(0, 8000), triggers: triggers.length ? triggers : [n], enabled: true } };
      run.skills = JSON.stringify(skills);
      return { ok: true, result: { created: n, enabled: true } };
    }
    case "skill_list": {
      return { ok: true, result: Object.entries(skills).map(([n, k]) => ({ name: n, ...(k as Record<string, unknown>) })) };
    }
    default:
      return { ok: false, error: `tool '${name}' not implemented for background runs` };
  }
}

async function dispatch(env: Env, fetchImpl: typeof fetch, payload: Record<string, unknown>): Promise<boolean> {
  const token = env.GH_DISPATCH_TOKEN;
  if (!token) return false;
  try {
    const r = await fetchImpl(`https://api.github.com/repos/${AGENT_RUN_REPO}/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "wonba-agent-runs-bridge" },
      body: JSON.stringify({ event_type: DISPATCH_EVENT, client_payload: payload }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

const createBody = z.object({ agent_id: z.string().min(1), task: z.string().trim().min(1).max(RUN_LIMITS.taskChars) });
const toolBody = z.object({ token: z.string().min(1), name: z.string().min(1), args: z.record(z.string(), z.unknown()).default({}) });
const finishBody = z.object({ token: z.string().min(1), status: z.enum(["done", "failed"]), result: z.string().max(40_000).default("") });

export async function handleAgentRuns(
  req: Request, db: Db, path: string, caller: RunCaller, h: RunHelpers, env: Env, fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  // /tool and /finish are called by the Actions runner with no session, authenticated by the run's own token
  const toolM = /^\/api\/custom_agents\/runs\/([^/]+)\/tool$/u.exec(path);
  const finishM = /^\/api\/custom_agents\/runs\/([^/]+)\/finish$/u.exec(path);
  if (req.method === "POST" && (toolM !== null || finishM !== null)) {
    const id = (toolM ?? finishM)?.[1] ?? "";
    if (!ID.test(id)) return h.fail(400, "معرّف تشغيل غير صالح.");
    const row = await db.prepare(
      "SELECT id, agent_id, user_id, token, task, instructions, tools, status, log, workspace, skills, result, created, updated FROM custom_agent_runs WHERE id = ?",
    ).bind(id).first<RunRow>();
    if (row === null) return h.fail(404, "التشغيل غير موجود.");
    const b = await h.body();
    const bodyObj = (b && typeof b === "object" ? b : {}) as { token?: unknown };
    if (typeof bodyObj.token !== "string" || bodyObj.token !== row.token) return h.fail(403, "رمز غير صحيح.");
    if (row.status === "done" || row.status === "failed") return h.fail(409, "انتهى هذا التشغيل بالفعل.");

    if (toolM !== null) {
      const p = toolBody.safeParse(b);
      if (!p.success) return h.fail(400, "طلب أداة غير صالح.");
      let logLen = 0;
      try { const l = JSON.parse(row.log); logLen = Array.isArray(l) ? l.length : 0; } catch { logLen = 0; }
      if (logLen >= RUN_LIMITS.maxToolCalls * 2) { // one entry per call + one per result, roughly
        return h.reply(200, { ok: false, error: "تجاوز الحد الأقصى لعدد الخطوات لهذا التشغيل." });
      }
      const r = runTool(row, p.data.name, p.data.args as Record<string, unknown>);
      const now = Date.now();
      const log = appendLog(row.log, { kind: "tool", name: p.data.name, ok: r.ok, error: r.error });
      await db.prepare(
        "UPDATE custom_agent_runs SET status = 'running', log = ?, workspace = ?, skills = ?, updated = ? WHERE id = ?",
      ).bind(log, row.workspace, row.skills, now, id).run();
      return h.reply(200, r.ok ? { ok: true, result: r.result } : { ok: false, error: r.error });
    }

    const p = finishBody.safeParse(b);
    if (!p.success) return h.fail(400, "طلب إنهاء غير صالح.");
    const now = Date.now();
    const log = appendLog(row.log, { kind: "finish", status: p.data.status });
    await db.prepare("UPDATE custom_agent_runs SET status = ?, result = ?, log = ?, updated = ? WHERE id = ?")
      .bind(p.data.status, p.data.result, log, now, id).run();
    // the real completion point: the Actions runner itself calls this route the instant the run reaches a
    // terminal state, with the real user_id already on the row — no lookup needed (docs/systems/notifications.md).
    if (typeof row.user_id === "number") {
      const agent = await db.prepare("SELECT name FROM custom_agents WHERE id = ?").bind(row.agent_id).first<{ name: string }>();
      const title = p.data.status === "done" ? "انتهى تشغيل وكيل مخصص في الخلفية" : "فشل تشغيل وكيل مخصص في الخلفية";
      const message = `${agent?.name ?? row.agent_id}: ${row.task.slice(0, 200)}`;
      await notifyUser(db, env, fetchImpl, row.user_id, "agent_run", id, title, message);
    }
    return h.reply(200, { ok: true });
  }

  // owner-only diagnostic: the run's own token is otherwise never returned to any browser (see the design doc) —
  // this lets the project owner (and this file's own tests, which have no other way to reach the Actions-runner
  // side of /tool and /finish) look at one real run including its token, the same "owner can see what support
  // needs" shape index.ts already grants elsewhere (modelsLab, handleOwner).
  const ownerGet = /^\/api\/custom_agents\/runs\/([^/]+)$/u.exec(path);
  if (req.method === "GET" && caller.kind === "owner" && ownerGet !== null) {
    const id = ownerGet[1] ?? "";
    if (!ID.test(id)) return h.fail(400, "معرّف غير صالح.");
    const row = await db.prepare(
      "SELECT id, agent_id, token, task, instructions, tools, status, log, workspace, skills, result, created, updated FROM custom_agent_runs WHERE id = ?",
    ).bind(id).first<RunRow>();
    if (row === null) return h.fail(404, "التشغيل غير موجود.");
    return h.reply(200, { run: { ...wireRun(row), token: row.token } });
  }

  // everything else needs a signed-in session, same gate as custom_agents.ts
  if (caller.kind !== "user" || caller.userId === null) return h.fail(401, "سجّل الدخول لتشغيل الوكلاء المخصصة في الخلفية.");
  const uid = caller.userId;

  if (req.method === "GET" && path === "/api/custom_agents/runs") {
    const rows = await db.prepare(
      "SELECT id, agent_id, token, task, instructions, tools, status, log, workspace, skills, result, created, updated FROM custom_agent_runs WHERE user_id = ? ORDER BY updated DESC LIMIT ?",
    ).bind(uid, RUN_LIMITS.runsPerAccount).all<RunRow>();
    return h.reply(200, { runs: rows.results.map(wireRun) });
  }
  const getM = /^\/api\/custom_agents\/runs\/([^/]+)$/u.exec(path);
  if (req.method === "GET" && getM !== null) {
    const id = getM[1] ?? "";
    if (!ID.test(id)) return h.fail(400, "معرّف غير صالح.");
    const row = await db.prepare(
      "SELECT id, agent_id, token, task, instructions, tools, status, log, workspace, skills, result, created, updated FROM custom_agent_runs WHERE user_id = ? AND id = ?",
    ).bind(uid, id).first<RunRow>();
    if (row === null) return h.fail(404, "التشغيل غير موجود.");
    let ws: Record<string, string> = {};
    try { const parsed = JSON.parse(row.workspace); if (parsed && typeof parsed === "object") ws = parsed as Record<string, string>; } catch { ws = {}; }
    return h.reply(200, { run: { ...wireRun(row), workspace: Object.keys(ws).sort() } });
  }

  if (req.method !== "POST" || path !== "/api/custom_agents/runs") return h.fail(404, "غير موجود.");
  const p = createBody.safeParse(await h.body());
  if (!p.success) return h.fail(400, "اذكر الوكيل والمهمة المطلوبة.");
  const agent = await db.prepare("SELECT id, name, instructions, tools FROM custom_agents WHERE user_id = ? AND id = ?")
    .bind(uid, p.data.agent_id).first<AgentRow>();
  if (agent === null) return h.fail(404, "الوكيل غير موجود.");
  let tools: string[] = [];
  try { const t = JSON.parse(agent.tools); if (Array.isArray(t)) tools = t.map(String); } catch { tools = []; }
  const bad = tools.find((t) => !ELIGIBLE_BG_TOOLS.has(t));
  if (bad !== undefined) {
    return h.fail(400, `هذا الوكيل يستخدم أداة (${bad}) لا تعمل إلا وأنت أمام جهازك، فلا يمكن تشغيله في الخلفية — فقط أثناء بقاء الصفحة مفتوحة.`);
  }
  const n = (await db.prepare("SELECT count(*) AS n FROM custom_agent_runs WHERE user_id = ? AND status IN ('queued','running')").bind(uid).first<{ n: number }>())?.n ?? 0;
  if (n >= RUN_LIMITS.runsPerAccount) return h.fail(429, `وصلت إلى حد ${String(RUN_LIMITS.runsPerAccount)} تشغيلاً في الخلفية في آنٍ واحد؛ انتظر انتهاء بعضها.`);

  const id = newId("run"), token = newId("tok"), now = Date.now();
  await db.prepare(
    "INSERT INTO custom_agent_runs (user_id, id, agent_id, token, task, instructions, tools, status, log, workspace, skills, result, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', '[]', '{}', '{}', '', ?, ?)",
  ).bind(uid, id, agent.id, token, p.data.task, agent.instructions, JSON.stringify(tools), now, now).run();

  const dispatched = await dispatch(env, fetchImpl, {
    run_id: id, token, task: p.data.task, instructions: agent.instructions, tools, agent_name: agent.name,
  });
  if (!dispatched) {
    await db.prepare("UPDATE custom_agent_runs SET status = 'dispatch_failed' WHERE id = ?").bind(id).run();
    return h.reply(200, {
      ok: true, run_id: id, status: "dispatch_failed",
      note: "لم يبدأ التشغيل في الخلفية فعلياً: GH_DISPATCH_TOKEN غير مضبوط على الخادم بعد أو رفض GitHub الطلب. التشغيل محفوظ لكنه لن يتقدّم.",
    });
  }
  return h.reply(200, {
    ok: true, run_id: id, status: "queued",
    note: "بدأ تشغيل حقيقي على GitHub Actions يستمر حتى بعد إغلاق هذه الصفحة. تابع النتيجة من GET /api/custom_agents/runs/" + id + " أو بالأمر /agentstatus " + id,
  });
}
