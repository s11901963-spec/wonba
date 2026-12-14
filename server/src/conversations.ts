// Conversations and the working-context profile of signed-in people, kept on their account (System 1).
// Every query carries the caller's user_id, taken from their session by the router, never from the request body: one
// person can never read, change or delete another's. Limits keep one account from filling the shared database:
// LIMITS below. Only GET and POST are used, so the server's CORS rules stay as they are.
import { z } from "zod";
import type { Db, Stmt } from "./store";

export interface ConvCaller { readonly kind: string; readonly userId: number | null }
export interface ConvHelpers {
  readonly reply: (status: number, body: unknown) => Response;
  readonly fail: (status: number, message: string) => Response;
  readonly body: () => Promise<unknown>;
}

export const LIMITS = {
  conversations: 300,          // per account
  messages: 400,               // per conversation
  conversationChars: 1_000_000,
  messageChars: 30_000,
  accountChars: 20_000_000,
  perSync: 10,                 // conversations in one save request
  perGet: 40,                  // conversations asked for in one read request
  getChars: 3_000_000,         // characters returned by one read request (the rest is listed in "more")
  profileChars: 64_000,
  perMinute: 120,              // requests per account per minute (per server copy)
} as const;
const TOMBSTONE_DAYS = 90;

const ID = /^[A-Za-z0-9_-]{4,64}$/u;
const message = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string().max(LIMITS.messageChars),
  at: z.number().int().nonnegative().nullable().optional(),
  err: z.boolean().optional(),
});
const item = z.object({
  id: z.string().regex(ID),
  title: z.string().max(200).optional(),
  titled: z.boolean().optional(),
  project: z.string().max(80).optional(),
  created: z.number().int().nonnegative(),
  updated: z.number().int().nonnegative(),
  summary: z.string().max(4000).optional(),
  summary_kind: z.enum(["model", "extract", ""]).optional(),
  summary_upto: z.number().int().nonnegative().optional(),
  meta: z.record(z.string(), z.unknown()).optional(),
  messages: z.array(message).max(LIMITS.messages),
});
type Item = z.infer<typeof item>;
const syncBody = z.object({ items: z.array(z.unknown()).min(1).max(LIMITS.perSync) });
const idsBody = z.object({ ids: z.array(z.string().regex(ID)).min(1).max(200) });
const deleteBody = z.union([
  z.object({ all: z.literal(true), confirm: z.literal("delete-all") }),
  idsBody,
]);
const profileBody = z.object({ profile: z.record(z.string(), z.unknown()) });

interface Row {
  id: string; title: string; titled: number; project: string; summary: string; summary_kind: string; summary_upto: number;
  meta: string; created: number; updated: number; count: number; chars: number;
}
interface MsgRow { conversation_id: string; seq: number; role: string; content: string; at: number | null; err: number }

/* requests per account and minute, in this copy of the server (enough to stop a runaway loop) */
const recent = new Map<number, number[]>();
function tooMany(uid: number): boolean {
  const now = Date.now(), list = (recent.get(uid) ?? []).filter((t) => now - t < 60_000);
  list.push(now);
  recent.set(uid, list);
  if (recent.size > 5000) recent.clear();
  return list.length > LIMITS.perMinute;
}

const size = (i: Item): number => i.messages.reduce((n, m) => n + m.content.length, 0) + (i.title ?? "").length + (i.summary ?? "").length + JSON.stringify(i.meta ?? {}).length;
function wire(r: Row, msgs: ReadonlyArray<MsgRow>): Record<string, unknown> {
  let meta: unknown = {};
  try { meta = JSON.parse(r.meta); } catch { meta = {}; }
  return {
    id: r.id, title: r.title, titled: r.titled === 1, project: r.project, summary: r.summary, summary_kind: r.summary_kind, summary_upto: r.summary_upto,
    meta, created: r.created, updated: r.updated,
    messages: msgs.map((m) => ({ role: m.role, content: m.content, at: m.at, err: m.err === 1 })),
  };
}
const COLS = "id, title, titled, project, summary, summary_kind, summary_upto, meta, created, updated, count, chars";

async function full(db: Db, uid: number, ids: ReadonlyArray<string>): Promise<{ items: Record<string, unknown>[]; more: string[] }> {
  const items: Record<string, unknown>[] = [];
  let used = 0;
  for (const [k, id] of ids.entries()) {
    const r = await db.prepare(`SELECT ${COLS} FROM conversations WHERE user_id = ? AND id = ?`).bind(uid, id).first<Row>();
    if (r === null) continue;
    if (items.length > 0 && used + r.chars > LIMITS.getChars) return { items, more: ids.slice(k) };
    const msgs = await db.prepare("SELECT conversation_id, seq, role, content, at, err FROM conversation_messages WHERE user_id = ? AND conversation_id = ? ORDER BY seq")
      .bind(uid, id).all<MsgRow>();
    items.push(wire(r, msgs.results));
    used += r.chars;
  }
  return { items, more: [] };
}

async function save(db: Db, uid: number, raw: unknown): Promise<{ saved?: { id: string; updated: number }; stale?: string; gone?: string; refused?: { id: string; reason: string } }> {
  const p = item.safeParse(raw);
  const rawId = z.object({ id: z.string() }).safeParse(raw);
  const id = rawId.success ? rawId.data.id.slice(0, 64) : "";
  if (!p.success) return { refused: { id, reason: "بيانات المحادثة غير صالحة أو أكبر من الحد" } };
  const it = p.data, chars = size(it);
  if (chars > LIMITS.conversationChars) return { refused: { id: it.id, reason: `المحادثة أكبر من حد ${String(LIMITS.conversationChars)} حرف` } };
  if (JSON.stringify(it.meta ?? {}).length > 20_000) return { refused: { id: it.id, reason: "بيانات الذاكرة أكبر من الحد" } };
  const have = await db.prepare("SELECT updated, chars FROM conversations WHERE user_id = ? AND id = ?").bind(uid, it.id).first<{ updated: number; chars: number }>();
  if (have !== null && have.updated > it.updated) return { stale: it.id };
  if (have === null) {
    const gone = await db.prepare("SELECT at FROM conversation_deleted WHERE user_id = ? AND id = ?").bind(uid, it.id).first<{ at: number }>();
    if (gone !== null && gone.at >= it.updated) return { gone: it.id };
    const n = (await db.prepare("SELECT count(*) AS n FROM conversations WHERE user_id = ?").bind(uid).first<{ n: number }>())?.n ?? 0;
    if (n >= LIMITS.conversations) return { refused: { id: it.id, reason: `وصلت إلى حد ${String(LIMITS.conversations)} محادثة على الحساب؛ احذف محادثات قديمة` } };
  }
  const used = (await db.prepare("SELECT coalesce(sum(chars), 0) AS n FROM conversations WHERE user_id = ?").bind(uid).first<{ n: number }>())?.n ?? 0;
  if (used - (have?.chars ?? 0) + chars > LIMITS.accountChars) return { refused: { id: it.id, reason: "امتلأت مساحة المحادثات في حسابك؛ احذف محادثات قديمة" } };
  const stmts: Stmt[] = [
    db.prepare(
      "INSERT INTO conversations (user_id, id, title, titled, project, summary, summary_kind, summary_upto, meta, created, updated, count, chars) " +
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id, id) DO UPDATE SET title = excluded.title, titled = excluded.titled, " +
        "project = excluded.project, summary = excluded.summary, summary_kind = excluded.summary_kind, summary_upto = excluded.summary_upto, " +
        "meta = excluded.meta, created = excluded.created, updated = excluded.updated, count = excluded.count, chars = excluded.chars",
    ).bind(uid, it.id, it.title ?? "", it.titled === true ? 1 : 0, it.project ?? "", it.summary ?? "", it.summary_kind ?? "", it.summary_upto ?? 0,
      JSON.stringify(it.meta ?? {}), it.created, it.updated, it.messages.length, chars),
    db.prepare("DELETE FROM conversation_messages WHERE user_id = ? AND conversation_id = ?").bind(uid, it.id),
    db.prepare("DELETE FROM conversation_deleted WHERE user_id = ? AND id = ?").bind(uid, it.id),
    ...it.messages.map((m, seq) => db.prepare("INSERT INTO conversation_messages (user_id, conversation_id, seq, role, content, at, err) VALUES (?, ?, ?, ?, ?, ?, ?)")
      .bind(uid, it.id, seq, m.role, m.content, m.at ?? null, m.err === true ? 1 : 0)),
  ];
  await db.batch(stmts);                                   // one transaction: the conversation and its messages together
  return { saved: { id: it.id, updated: it.updated } };
}

async function remove(db: Db, uid: number, ids: ReadonlyArray<string>): Promise<number> {
  const at = Date.now();
  let n = 0;
  for (const id of ids) {
    const had = await db.prepare("SELECT 1 AS x FROM conversations WHERE user_id = ? AND id = ?").bind(uid, id).first();
    await db.batch([
      db.prepare("DELETE FROM conversation_messages WHERE user_id = ? AND conversation_id = ?").bind(uid, id),
      db.prepare("DELETE FROM conversations WHERE user_id = ? AND id = ?").bind(uid, id),
      db.prepare("INSERT INTO conversation_deleted (user_id, id, at) VALUES (?, ?, ?) ON CONFLICT (user_id, id) DO UPDATE SET at = excluded.at").bind(uid, id, at),
    ]);
    if (had !== null) n += 1;
  }
  return n;
}

export async function handleConversations(req: Request, db: Db, path: string, caller: ConvCaller, h: ConvHelpers): Promise<Response> {
  if (caller.kind !== "user" || caller.userId === null) return h.fail(401, "سجّل الدخول لتُحفظ محادثاتك على حسابك.");
  const uid = caller.userId;
  if (tooMany(uid)) return h.fail(429, "طلبات كثيرة لحفظ المحادثات؛ حاول بعد دقيقة.");
  if (Math.random() < 0.02) {
    await db.prepare("DELETE FROM conversation_deleted WHERE at < ?").bind(Date.now() - TOMBSTONE_DAYS * 86_400_000).run();
  }

  if (path === "/api/profile") {
    if (req.method === "GET") {
      const r = await db.prepare("SELECT data FROM user_profiles WHERE user_id = ?").bind(uid).first<{ data: string }>();
      let profile: unknown = null;
      if (r !== null) { try { profile = JSON.parse(r.data); } catch { profile = null; } }
      return h.reply(200, { profile });
    }
    if (req.method !== "POST") return h.fail(405, "طريقة غير مسموحة.");
    const p = profileBody.safeParse(await h.body());
    if (!p.success) return h.fail(400, "بيانات سياق العمل غير صالحة.");
    const text = JSON.stringify(p.data.profile);
    if (text.length > LIMITS.profileChars) return h.fail(413, "بيانات سياق العمل أكبر من الحد.");
    const updated = typeof p.data.profile["updated"] === "number" ? Math.floor(p.data.profile["updated"]) : Date.now();
    await db.prepare("INSERT INTO user_profiles (user_id, data, updated) VALUES (?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET data = excluded.data, updated = excluded.updated")
      .bind(uid, text, updated).run();
    return h.reply(200, { ok: true, updated });
  }

  if (req.method === "GET" && path === "/api/conversations") {
    const rows = await db.prepare("SELECT id, title, project, summary_kind, created, updated, count, chars FROM conversations WHERE user_id = ? ORDER BY updated DESC LIMIT ?")
      .bind(uid, LIMITS.conversations).all<Omit<Row, "titled" | "summary" | "summary_upto" | "meta">>();
    const gone = await db.prepare("SELECT id, at FROM conversation_deleted WHERE user_id = ? AND at > ? ORDER BY at DESC LIMIT 500")
      .bind(uid, Date.now() - TOMBSTONE_DAYS * 86_400_000).all<{ id: string; at: number }>();
    const chars = rows.results.reduce((n, r) => n + r.chars, 0);
    return h.reply(200, { items: rows.results, deleted: gone.results, used: { conversations: rows.results.length, chars }, limits: LIMITS });
  }
  if (req.method === "GET" && path === "/api/conversations/export") {
    const ids = (await db.prepare("SELECT id FROM conversations WHERE user_id = ? ORDER BY updated DESC").bind(uid).all<{ id: string }>()).results.map((r) => r.id);
    const items: Record<string, unknown>[] = [];
    for (const id of ids) items.push(...(await full(db, uid, [id])).items);
    return h.reply(200, { exported: new Date().toISOString(), items });
  }
  if (req.method === "GET" && path.startsWith("/api/conversations/")) {
    const id = path.slice("/api/conversations/".length);
    if (!ID.test(id)) return h.fail(400, "رقم المحادثة غير صالح.");
    const got = await full(db, uid, [id]);
    const one = got.items[0];
    return one === undefined ? h.fail(404, "المحادثة غير موجودة.") : h.reply(200, one);
  }
  if (req.method !== "POST") return h.fail(405, "طريقة غير مسموحة.");
  if (path === "/api/conversations/sync") {
    const p = syncBody.safeParse(await h.body());
    if (!p.success) return h.fail(400, `أرسل من 1 إلى ${String(LIMITS.perSync)} محادثات.`);
    const saved: { id: string; updated: number }[] = [], stale: string[] = [], gone: string[] = [], refused: { id: string; reason: string }[] = [];
    for (const raw of p.data.items) {
      const r = await save(db, uid, raw);
      if (r.saved) saved.push(r.saved);
      if (r.stale !== undefined) stale.push(r.stale);
      if (r.gone !== undefined) gone.push(r.gone);
      if (r.refused) refused.push(r.refused);
    }
    return h.reply(200, { saved, stale, gone, refused });
  }
  if (path === "/api/conversations/get") {
    const p = idsBody.safeParse(await h.body());
    if (!p.success || p.data.ids.length > LIMITS.perGet) return h.fail(400, `اطلب من 1 إلى ${String(LIMITS.perGet)} محادثة.`);
    return h.reply(200, await full(db, uid, p.data.ids));
  }
  if (path === "/api/conversations/delete") {
    const p = deleteBody.safeParse(await h.body());
    if (!p.success) return h.fail(400, "حدد المحادثات، أو أرسل all مع confirm: delete-all لحذفها كلها.");
    const ids = "all" in p.data
      ? (await db.prepare("SELECT id FROM conversations WHERE user_id = ?").bind(uid).all<{ id: string }>()).results.map((r) => r.id)
      : p.data.ids;
    const deleted = await remove(db, uid, ids);
    return h.reply(200, { deleted });
  }
  return h.fail(404, "غير موجود.");
}
