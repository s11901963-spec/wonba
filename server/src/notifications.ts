// A real notification channel: see docs/systems/notifications.md for why this exists and the exact three
// completion points that call into it (agent_runs.ts's /finish, skills.ts's skillStatus() the first time it reads
// a truly-finished status file, gpu-train.ts's new status route). This file never fakes success: if no email
// provider secret is configured, or the provider call fails, the notification row is still written for real and
// `emailed_at` stays NULL — the row itself (the in-app notification) never depends on the email succeeding.
import type { Db } from "./store";
import type { Env } from "./index";

export interface NotifyCaller { readonly kind: string; readonly userId: number | null }
export interface NotifyHelpers {
  readonly reply: (status: number, body: unknown) => Response;
  readonly fail: (status: number, message: string) => Response;
}

interface NotificationRow {
  id: number; user_id: number; kind: string; ref_id: string; title: string; message: string;
  created_at: number; read_at: number | null; emailed_at: number | null;
}

function wire(r: NotificationRow): Record<string, unknown> {
  return {
    id: r.id, kind: r.kind, ref_id: r.ref_id, title: r.title, message: r.message,
    created_at: r.created_at, read: r.read_at !== null, emailed: r.emailed_at !== null,
  };
}

// Resend's REST API (https://resend.com/docs/api-reference/emails/send-email): one JSON POST, a bearer key. Picked
// over alternatives needing a Node SDK a Workers runtime cannot run; see docs/systems/notifications.md section 4.
async function sendEmail(env: Env, fetchImpl: typeof fetch, to: string, subject: string, text: string): Promise<boolean> {
  const key = env.RESEND_API_KEY;
  if (!key || !to) return false;
  try {
    // RESEND_API_URL only ever overridden by the test suite (a local stub standing in for api.resend.com, so the
    // real send call's shape can be proven without a real Resend account) — never set in production.
    const r = await fetchImpl(env.RESEND_API_URL || "https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ from: env.RESEND_FROM || "WONBA <notifications@wonba.app>", to: [to], subject, text }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

// The one place a notification row is actually inserted, for a real, already-known user_id. Used directly by
// agent_runs.ts (which already has the real user_id on hand — no lookup needed) and, after a request_owners
// lookup, by notifyOwner() below for skills.ts/gpu-train.ts.
export async function notifyUser(
  db: Db, env: Env, fetchImpl: typeof fetch, userId: number, kind: string, refId: string, title: string, message: string,
): Promise<void> {
  const now = Date.now();
  await db.prepare(
    "INSERT INTO notifications (user_id, kind, ref_id, title, message, created_at) VALUES (?, ?, ?, ?, ?, ?)",
  ).bind(userId, kind, refId, title, message, now).run();
  const email = (await db.prepare("SELECT email FROM users WHERE id = ?").bind(userId).first<{ email: string }>())?.email ?? "";
  const sent = await sendEmail(env, fetchImpl, email, title, message);
  if (sent) {
    await db.prepare(
      "UPDATE notifications SET emailed_at = ? WHERE id = (SELECT id FROM notifications WHERE user_id = ? AND kind = ? AND ref_id = ? ORDER BY id DESC LIMIT 1)",
    ).bind(Date.now(), userId, kind, refId).run();
  }
}

// Remembers, only when the caller was signed in at request time, which account asked for a skill-acquisition or
// GPU-training request — neither of those has a user_id of its own (see docs/systems/notifications.md section 1).
export async function recordRequestOwner(db: Db, kind: string, requestId: string, userId: number): Promise<void> {
  await db.prepare(
    "INSERT INTO request_owners (kind, request_id, user_id, notified, created_at) VALUES (?, ?, ?, 0, ?) ON CONFLICT (kind, request_id) DO NOTHING",
  ).bind(kind, requestId, userId, Date.now()).run();
}

// Called from inside skillStatus()/gpuTrainStatus() the first time a poll observes a real terminal status. Notifies
// at most once per request id (the `notified` flag), and does nothing (no error) when the request was never tied
// to a signed-in account — that account simply has no in-app bell entry for it, same as before this feature existed.
export async function notifyOwner(
  db: Db, env: Env, fetchImpl: typeof fetch, kind: string, requestId: string, title: string, message: string,
): Promise<void> {
  const row = await db.prepare(
    "SELECT user_id, notified FROM request_owners WHERE kind = ? AND request_id = ?",
  ).bind(kind, requestId).first<{ user_id: number; notified: number }>();
  if (row === null || row.notified) return;
  await db.prepare("UPDATE request_owners SET notified = 1 WHERE kind = ? AND request_id = ?").bind(kind, requestId).run();
  await notifyUser(db, env, fetchImpl, row.user_id, kind, requestId, title, message);
}

export async function handleNotifications(
  req: Request, db: Db, path: string, caller: NotifyCaller, h: NotifyHelpers,
): Promise<Response> {
  if (caller.kind !== "user" || caller.userId === null) return h.fail(401, "سجّل الدخول لرؤية إشعاراتك.");
  const uid = caller.userId;

  if (req.method === "GET" && path === "/api/notifications") {
    const rows = await db.prepare(
      "SELECT id, user_id, kind, ref_id, title, message, created_at, read_at, emailed_at FROM notifications WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 100",
    ).bind(uid).all<NotificationRow>();
    const unread = rows.results.filter((r) => r.read_at === null).length;
    return h.reply(200, { notifications: rows.results.map(wire), unread });
  }

  const readM = /^\/api\/notifications\/(\d+)\/read$/u.exec(path);
  if (req.method === "POST" && readM !== null) {
    const id = Number(readM[1]);
    const row = await db.prepare("SELECT id FROM notifications WHERE id = ? AND user_id = ?").bind(id, uid).first<{ id: number }>();
    if (row === null) return h.fail(404, "الإشعار غير موجود.");
    await db.prepare("UPDATE notifications SET read_at = ? WHERE id = ?").bind(Date.now(), id).run();
    return h.reply(200, { ok: true });
  }

  return h.fail(404, "غير موجود.");
}
