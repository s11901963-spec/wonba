// Custom Agents on the public website: a stored definition only (name, instructions, an allow-list of tool
// names), kept per signed-in account, same scoping style as conversations.ts (every query carries the caller's
// user_id; one person never reads, changes or deletes another's). See docs/systems/web-custom-agents.md for why
// there is no "run" endpoint here: the Worker has no filesystem, no browser and no subprocess, so it cannot
// execute a tool call itself. The one real place a tool call becomes an action on the website is the visitor's
// own browser (the `runProvider` loop in site/wonba-app.js); this file only stores and returns agent definitions.
//
// Tool names are kept as opaque, format-checked strings, not meaning-checked against a server-side catalogue:
// the real catalogue (TOOLS in wonba-app.js) lives in the browser, which the Worker never loads or runs, so the
// Worker is not in a position to say which tool names are "real". The browser is the one place that checks a
// tool name against its actual, current TOOLS list before ever calling it — see the allowedTools check added to
// runProvider() in wonba-app.js.
import { z } from "zod";
import type { Db, Stmt } from "./store";

export interface AgentCaller { readonly kind: string; readonly userId: number | null }
export interface AgentHelpers {
  readonly reply: (status: number, body: unknown) => Response;
  readonly fail: (status: number, message: string) => Response;
  readonly body: () => Promise<unknown>;
}

export const LIMITS = {
  agents: 30,              // per account
  nameChars: 80,
  instructionsChars: 4000,
  tools: 40,
  perMinute: 60,
} as const;

const ID = /^[A-Za-z0-9_-]{4,64}$/u;
const TOOL_NAME = /^[a-z][a-z0-9_]{0,39}$/u;

const createBody = z.object({
  name: z.string().trim().min(1).max(LIMITS.nameChars),
  instructions: z.string().trim().min(1).max(LIMITS.instructionsChars),
  tools: z.array(z.string().regex(TOOL_NAME)).max(LIMITS.tools).default([]),
});
const updateBody = z.object({
  name: z.string().trim().min(1).max(LIMITS.nameChars).optional(),
  instructions: z.string().trim().min(1).max(LIMITS.instructionsChars).optional(),
  tools: z.array(z.string().regex(TOOL_NAME)).max(LIMITS.tools).optional(),
});

interface Row { id: string; name: string; instructions: string; tools: string; created: number; updated: number }

function wire(r: Row): Record<string, unknown> {
  let tools: unknown = [];
  try { tools = JSON.parse(r.tools); } catch { tools = []; }
  return { id: r.id, name: r.name, instructions: r.instructions, tools: Array.isArray(tools) ? tools : [], created: r.created, updated: r.updated };
}

function newId(): string {
  const b = crypto.getRandomValues(new Uint8Array(9));
  let s = "";
  for (const x of b) s += x.toString(36).padStart(2, "0");
  return "ag-" + s.slice(0, 16);
}

/* requests per account and minute, in this copy of the server (enough to stop a runaway loop) */
const recent = new Map<number, number[]>();
function tooMany(uid: number): boolean {
  const now = Date.now(), list = (recent.get(uid) ?? []).filter((t) => now - t < 60_000);
  list.push(now);
  recent.set(uid, list);
  if (recent.size > 5000) recent.clear();
  return list.length > LIMITS.perMinute;
}

export async function handleCustomAgents(req: Request, db: Db, path: string, caller: AgentCaller, h: AgentHelpers): Promise<Response> {
  if (caller.kind !== "user" || caller.userId === null) return h.fail(401, "سجّل الدخول لإنشاء وكلاء مخصصة واستخدامها.");
  const uid = caller.userId;
  if (tooMany(uid)) return h.fail(429, "طلبات كثيرة على الوكلاء المخصصة؛ حاول بعد دقيقة.");

  const find = async (id: string): Promise<Row | null> => ID.test(id) ? db.prepare(
    "SELECT id, name, instructions, tools, created, updated FROM custom_agents WHERE user_id = ? AND id = ?",
  ).bind(uid, id).first<Row>() : null;

  if (req.method === "GET" && path === "/api/custom_agents") {
    const rows = await db.prepare("SELECT id, name, instructions, tools, created, updated FROM custom_agents WHERE user_id = ? ORDER BY updated DESC LIMIT ?")
      .bind(uid, LIMITS.agents).all<Row>();
    return h.reply(200, { agents: rows.results.map(wire), limits: LIMITS });
  }
  if (req.method === "GET" && path.startsWith("/api/custom_agents/")) {
    const id = path.slice("/api/custom_agents/".length);
    const row = await find(id);
    return row === null ? h.fail(404, "الوكيل غير موجود.") : h.reply(200, { agent: wire(row) });
  }
  if (req.method !== "POST") return h.fail(405, "طريقة غير مسموحة.");

  if (path === "/api/custom_agents") {
    const p = createBody.safeParse(await h.body());
    if (!p.success) return h.fail(400, "اكتب اسماً وتعليمات للوكيل (التعليمات مطلوبة)؛ أسماء الأدوات بحروف إنجليزية صغيرة فقط.");
    const n = (await db.prepare("SELECT count(*) AS n FROM custom_agents WHERE user_id = ?").bind(uid).first<{ n: number }>())?.n ?? 0;
    if (n >= LIMITS.agents) return h.fail(429, `وصلت إلى حد ${String(LIMITS.agents)} وكيلاً مخصصاً على الحساب؛ احذف وكيلاً قديماً.`);
    const id = newId(), now = Date.now();
    await db.prepare("INSERT INTO custom_agents (user_id, id, name, instructions, tools, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?)")
      .bind(uid, id, p.data.name, p.data.instructions, JSON.stringify(p.data.tools), now, now).run();
    return h.reply(200, { agent: { id, name: p.data.name, instructions: p.data.instructions, tools: p.data.tools, created: now, updated: now } });
  }
  const m = /^\/api\/custom_agents\/([^/]+)\/(update|delete)$/u.exec(path);
  if (m !== null) {
    const id = m[1] ?? "", action = m[2];
    const row = await find(id);
    if (row === null) return h.fail(404, "الوكيل غير موجود.");
    if (action === "delete") {
      await db.prepare("DELETE FROM custom_agents WHERE user_id = ? AND id = ?").bind(uid, id).run();
      return h.reply(200, { ok: true });
    }
    const p = updateBody.safeParse(await h.body());
    if (!p.success) return h.fail(400, "بيانات التعديل غير صالحة.");
    const now = Date.now();
    const stmts: Stmt[] = [
      db.prepare("UPDATE custom_agents SET name = ?, instructions = ?, tools = ?, updated = ? WHERE user_id = ? AND id = ?").bind(
        p.data.name ?? row.name, p.data.instructions ?? row.instructions,
        p.data.tools !== undefined ? JSON.stringify(p.data.tools) : row.tools, now, uid, id,
      ),
    ];
    await db.batch(stmts);
    const updated = await find(id);
    return updated === null ? h.fail(404, "الوكيل غير موجود.") : h.reply(200, { agent: wire(updated) });
  }
  return h.fail(404, "غير موجود.");
}
