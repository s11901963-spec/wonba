// WONBA server on Cloudflare Workers: accounts, fair daily limits, the five model levels and the
// owner's model management. Data lives in D1; model keys live in Worker secrets or, when the owner
// adds one from the site, encrypted (AES-GCM) in D1. Nothing here ever returns a key to a browser.
import { z } from "zod";
import { callModel, listGeminiModels, listOpenAIModels, DEFAULT_GEMINI_BASE, failure, tierFromName, TIERS } from "./models";
import { AI_MODELS, type AiBinding, TOOL_MODELS, aiCap, aiRequest, aiToolRequest, answerText, asCompletion, asToolCompletion, neuronsUsed, plainMessages, toolCallsOf, usageOf } from "./fallback";
import type { ChatBody, ChatInput, ChatOutcome, ModelKind, ModelRow, Tier } from "./models";
import { Db, Store } from "./store";
import { SEARCH_SYSTEM, SEARCH_TOOLS, readPage, webSearch } from "./search";
import { handleConversations } from "./conversations";
import { handleCustomAgents } from "./custom_agents";
import { handleAgentRuns } from "./agent_runs";
import type { Stmt } from "./store";
import { modelsLab } from "./models-lab";
import { requestSkill, skillStatus, builtinSkills } from "./skills";
import { requestGpuTraining, gpuTrainStatus } from "./gpu-train";
import { handleNotifications } from "./notifications";

interface Raw {
  STORE: DurableObjectNamespace<Store>;
  ALLOWED_ORIGINS: string;
  DEV_ALLOW_LOCAL_HTTP?: string;
  OWNER_KEY?: string;
  OWNER_EMAILS_SHA256?: string;
  ORCAROUTER_API_KEY?: string;
  GOOGLE_API_KEY?: string;
  OPENROUTER_API_KEY?: string;    // more providers: each one its own quota, so one running out does not stop a level
  NVIDIA_API_KEY?: string;
  GROQ_API_KEY?: string;
  CEREBRAS_API_KEY?: string;
  MOONSHOT_API_KEY?: string;
  HF_TOKEN?: string;
  SAMBANOVA_API_KEY?: string;
  MISTRAL_API_KEY?: string;
  GH_MODELS_TOKEN?: string;
  TOGETHER_API_KEY?: string;
  DEEPSEEK_API_KEY?: string;
  FIREWORKS_API_KEY?: string;
  SILICONFLOW_API_KEY?: string;
  NOVITA_API_KEY?: string;
  COHERE_API_KEY?: string;
  ZAI_API_KEY?: string;
  LLM7_API_KEY?: string;
  KEY_SECRET?: string;
  PROXY_KEY?: string;          // shared with the second address (pages.dev), so it can say who the visitor is
  SIGNUPS_PER_DAY?: string;    // new accounts from one address in a day (default 10)
  AI?: AiBinding;              // Workers AI in this account: the last-resort model (free allocation only)
  AI_DAILY_NEURONS?: string;
  GH_DISPATCH_TOKEN?: string;   // a GitHub token with "repository_dispatch" rights, so the chat can ask the real
                                 // skill-acquisition engine (GitHub Actions) to run; see server/src/skills.ts
  RESEND_API_KEY?: string;      // real email notifications (resend.com); see docs/systems/notifications.md
  RESEND_FROM?: string;         // optional override of the "from" address once a sending domain is verified
  RESEND_API_URL?: string;      // test-only: a local stub URL in place of api.resend.com; never set in production
}
export interface Env extends Raw {
  DB: Db;
}
export { Store };

type Kind = "owner" | "user" | "anon";
interface Caller { kind: Kind; subject: string; userId: number | null; email: string }

const enc = new TextEncoder();
const SESSION_DAYS = 30;
const PBKDF2_ROUNDS = 100_000;

/* ---------------- small helpers ---------------- */

function b64(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  for (const b of arr) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function unb64(text: string): Uint8Array {
  const s = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(s, (c) => c.charCodeAt(0));
}
async function sha256(text: string): Promise<string> {
  return b64(await crypto.subtle.digest("SHA-256", enc.encode(text)));
}
function randomToken(bytes = 32): string {
  return b64(crypto.getRandomValues(new Uint8Array(bytes)));
}
function today(): string {
  return new Date().toISOString().slice(0, 10);
}
function cors(req: Request, env: Env): Record<string, string> {
  const origin = req.headers.get("origin") ?? "";
  const allowed = env.ALLOWED_ORIGINS.split(",").map((s) => s.trim());
  const h: Record<string, string> = {
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, content-type, x-owner-key",
    "Access-Control-Max-Age": "86400",
    "Access-Control-Expose-Headers": "x-wonba-route",
    "Cache-Control": "no-store",
    Vary: "Origin",
  };
  if (allowed.includes(origin)) h["Access-Control-Allow-Origin"] = origin;
  return h;
}
function reply(req: Request, env: Env, status: number, body: unknown): Response {
  return Response.json(body, { status, headers: cors(req, env) });
}
function fail(req: Request, env: Env, status: number, message: string): Response {
  return reply(req, env, status, { error: { message } });
}
// The second address (pages.dev) reaches this server as a Worker, so Cloudflare gives every visitor who comes through
// it the same address. It sends the visitor's own address with the key both share; without that key it is not believed.
function fromProxy(req: Request, env: Raw): boolean {
  const key = env.PROXY_KEY ?? "";
  return key.length >= 16 && (req.headers.get("x-wonba-proxy") ?? "") === key;
}
function ipOf(req: Request, env: Raw): string {
  if (fromProxy(req, env)) {
    const ip = (req.headers.get("x-wonba-client-ip") ?? "").trim();
    if (/^[0-9a-fA-F:.]{2,45}$/u.test(ip)) return ip;
  }
  return req.headers.get("cf-connecting-ip") ?? req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ?? "unknown";
}

// Short bursts, counted in this copy of the Worker only (the limits that must hold everywhere are in the database).
const minuteHits = new Map<string, { windowMs: number; times: number[] }>();
let hitsSeen = 0;
function tooFast(key: string, max: number, windowMs = 60_000): boolean {
  const now = Date.now();
  hitsSeen += 1;
  if (hitsSeen % 500 === 0) {                       // forget the visitors who have gone quiet, so the map does not grow
    for (const [k, v] of minuteHits) if (v.times.every((t) => now - t >= v.windowMs)) minuteHits.delete(k);
  }
  const recent = (minuteHits.get(key)?.times ?? []).filter((t) => now - t < windowMs);
  recent.push(now);
  minuteHits.set(key, { windowMs, times: recent });
  return recent.length > max;
}

/* ---------------- limits kept in the database: they hold across every copy of the Worker ---------------- */

const signupsPerAddress = (env: Raw): number => {     // new accounts from one address in a day
  const n = Number(env.SIGNUPS_PER_DAY);
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 10;
};
const LOGIN_FAILS = 8;                     // wrong passwords for one account before it waits
const LOGIN_WAIT_MS = 15 * 60_000;

// Adds one event under `key` and returns the new count. The count starts again once `windowMs` has passed since the
// first event, or (sliding) since the last one.
async function countEvent(env: Env, key: string, windowMs: number, sliding = false): Promise<number> {
  const now = Date.now();
  const row = await env.DB.prepare(
    "INSERT INTO guard (key, count, until) VALUES (?1, 1, ?2) ON CONFLICT (key) DO UPDATE SET " +
      "count = CASE WHEN guard.until <= ?3 THEN 1 ELSE guard.count + 1 END, " +
      `until = CASE WHEN guard.until <= ?3 OR ?4 = 1 THEN ?2 ELSE guard.until END RETURNING count`,
  ).bind(key, now + windowMs, now, sliding ? 1 : 0).first<{ count: number }>();
  if (Math.random() < 0.02) await env.DB.prepare("DELETE FROM guard WHERE until <= ?").bind(now).run();
  return row?.count ?? 1;
}
async function eventCount(env: Env, key: string): Promise<number> {
  return (await env.DB.prepare("SELECT count FROM guard WHERE key = ? AND until > ?").bind(key, Date.now()).first<{ count: number }>())?.count ?? 0;
}
async function forget(env: Env, key: string): Promise<void> {
  await env.DB.prepare("DELETE FROM guard WHERE key = ?").bind(key).run();
}
const loginKey = async (email: string): Promise<string> => `loginfail:${await sha256(email.trim().toLowerCase())}`;

/* ---------------- passwords, sessions, callers ---------------- */

async function hashPassword(password: string, saltText?: string): Promise<string> {
  const salt = saltText === undefined ? crypto.getRandomValues(new Uint8Array(16)) : unb64(saltText);
  const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: PBKDF2_ROUNDS }, key, 256);
  return `pbkdf2$${PBKDF2_ROUNDS}$${b64(salt)}$${b64(bits)}`;
}
async function checkPassword(password: string, stored: string): Promise<boolean> {
  const parts = stored.split("$");
  if (parts.length !== 4 || parts[0] !== "pbkdf2") return false;
  return (await hashPassword(password, parts[2])) === stored;
}
async function newSession(env: Env, userId: number): Promise<string> {
  const token = randomToken();
  const expires = new Date(Date.now() + SESSION_DAYS * 86_400_000).toISOString();
  await env.DB.prepare("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)").bind(await sha256(token), userId, expires).run();
  return token;
}
async function isOwner(env: Env, key: string): Promise<boolean> {
  return env.OWNER_KEY !== undefined && env.OWNER_KEY.length >= 8 && key.length > 0 && (await sha256(key)) === (await sha256(env.OWNER_KEY));
}
// the owner's own account: open, with no daily limit (its e-mail is known only as a SHA-256)
async function ownerAccount(env: Env, email: string): Promise<boolean> {
  if (email === "" || env.OWNER_EMAILS_SHA256 === undefined) return false;
  const mine = await sha256(email.trim().toLowerCase());
  return env.OWNER_EMAILS_SHA256.split(",").map((h) => h.trim()).includes(mine);
}
async function identify(req: Request, env: Env): Promise<Caller> {
  if (await isOwner(env, req.headers.get("x-owner-key") ?? "")) return { kind: "owner", subject: "owner", userId: null, email: "" };
  const auth = req.headers.get("authorization") ?? "";
  if (auth.startsWith("Bearer ")) {
    const row = await env.DB.prepare(
      "SELECT u.id, u.email FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
    ).bind(await sha256(auth.slice(7).trim()), new Date().toISOString()).first<{ id: number; email: string }>();
    if (row !== null) return { kind: "user", subject: `user:${row.id}`, userId: row.id, email: row.email };
  }
  return { kind: "anon", subject: `ip:${ipOf(req, env)}`, userId: null, email: "" };
}

/* ---------------- daily limits ---------------- */

// A message costs its level's weight from the daily balance (deep thinking costs the owner more).
type Weights = Record<Tier, number>;
const DEFAULT_WEIGHTS: Readonly<Weights> = { max: 4, strong: 2, medium: 1, light: 1, fast: 1 };
const LEVEL_AR: Readonly<Record<Tier, string>> = { max: "ماكس", strong: "قوي", medium: "متوسط", light: "خفيف", fast: "سريع" };
interface Limits { limit_anon: number; limit_user: number; weights: Weights }

async function limits(env: Env): Promise<Limits> {
  const rows = await env.DB.prepare("SELECT key, value FROM settings WHERE key IN ('limit_anon', 'limit_user') OR key LIKE 'weight_%'").all<{ key: string; value: string }>();
  const get = (k: string, d: number): number => {
    const v = Number(rows.results.find((r) => r.key === k)?.value);
    return Number.isFinite(v) && v >= 0 ? Math.floor(v) : d;
  };
  const weights: Weights = {
    max: get("weight_max", DEFAULT_WEIGHTS.max), strong: get("weight_strong", DEFAULT_WEIGHTS.strong),
    medium: get("weight_medium", DEFAULT_WEIGHTS.medium), light: get("weight_light", DEFAULT_WEIGHTS.light),
    fast: get("weight_fast", DEFAULT_WEIGHTS.fast),
  };
  return { limit_anon: get("limit_anon", 40), limit_user: get("limit_user", 600), weights };
}
async function usage(env: Env, caller: Caller): Promise<{ kind: Kind; used: number; limit: number | null } & Limits> {
  const all = await limits(env);
  if (caller.kind === "owner") return { kind: "owner", used: 0, limit: null, ...all };
  const limit = caller.kind === "user" ? all.limit_user : all.limit_anon;
  const row = await env.DB.prepare("SELECT count FROM usage WHERE day = ? AND subject = ?").bind(today(), caller.subject).first<{ count: number }>();
  return { kind: caller.kind, used: row?.count ?? 0, limit, ...all };
}
// Takes `weight` from today's balance in one statement, only if it stays within the limit; null when it would not.
async function spend(env: Env, caller: Caller, weight: number, limit: number): Promise<number | null> {
  const row = await env.DB.prepare(
    "INSERT INTO usage (day, subject, count) SELECT ?1, ?2, ?3 WHERE ?3 <= ?4 " +
      "ON CONFLICT (day, subject) DO UPDATE SET count = usage.count + excluded.count WHERE usage.count + excluded.count <= ?4 RETURNING count",
  ).bind(today(), caller.subject, weight, limit).first<{ count: number }>();
  return row === null ? null : row.count;
}
async function refund(env: Env, caller: Caller, weight: number): Promise<void> {
  await env.DB.prepare("UPDATE usage SET count = max(0, count - ?) WHERE day = ? AND subject = ?").bind(weight, today(), caller.subject).run();
}

/* ---------------- model keys and tiers ---------------- */

interface StoredModel {
  id: number; tier: Tier; kind: ModelKind; base_url: string; model: string;
  key_ref: string; key_enc: string; enabled: number; priority: number; note: string;
}

async function aesKey(env: Env): Promise<CryptoKey> {
  if (env.KEY_SECRET === undefined || env.KEY_SECRET.length < 16) throw new Error("KEY_SECRET missing");
  const raw = await crypto.subtle.digest("SHA-256", enc.encode(env.KEY_SECRET));
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}
async function sealKey(env: Env, value: string): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const box = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await aesKey(env), enc.encode(value));
  return `${b64(iv)}.${b64(box)}`;
}
async function openKey(env: Env, sealed: string): Promise<string | null> {
  const [iv, box] = sealed.split(".");
  if (iv === undefined || box === undefined) return null;
  try {
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(iv) }, await aesKey(env), unb64(box));
    return new TextDecoder().decode(plain);
  } catch {
    return null;
  }
}
const ENV_KEYS = ["ORCAROUTER_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "NVIDIA_API_KEY", "GROQ_API_KEY",
  "CEREBRAS_API_KEY", "MOONSHOT_API_KEY",
  "HF_TOKEN", "SAMBANOVA_API_KEY", "MISTRAL_API_KEY", "GH_MODELS_TOKEN", "TOGETHER_API_KEY", "DEEPSEEK_API_KEY", "FIREWORKS_API_KEY",
  "SILICONFLOW_API_KEY", "NOVITA_API_KEY", "COHERE_API_KEY", "ZAI_API_KEY", "LLM7_API_KEY"] as const;
type EnvKey = (typeof ENV_KEYS)[number];
const isEnvKey = (name: string): name is EnvKey => (ENV_KEYS as ReadonlyArray<string>).includes(name);
async function keyOf(env: Env, m: StoredModel): Promise<string | null> {
  if (m.key_ref === "none") return "anonymous";         // a free endpoint that needs no key (the header is ignored there)
  if (m.key_ref.startsWith("env:")) {
    const name = m.key_ref.slice(4);
    const value = isEnvKey(name) ? env[name] : undefined;
    return value !== undefined && value !== "" ? value : null;
  }
  return m.key_enc === "" ? null : openKey(env, m.key_enc);
}
function asRow(m: StoredModel): ModelRow {
  return { id: m.id, tier: m.tier, kind: m.kind, base_url: m.base_url, model: m.model, key_name: m.key_ref, enabled: m.enabled === 1, priority: m.priority, note: m.note };
}
async function allModels(env: Env): Promise<StoredModel[]> {
  return (await env.DB.prepare("SELECT * FROM models ORDER BY priority DESC, id ASC").all<StoredModel>()).results;
}
async function runModel(env: Env, m: StoredModel, input: ChatInput): Promise<ChatOutcome> {
  const key = await keyOf(env, m);
  const out = key === null ? failure(500, "missing_key", { started: Date.now(), model: m.model }) : await callModel(asRow(m), key, input);
  await env.DB.prepare("INSERT INTO model_log (tier, model_id, ok, status, ms, resolved_model, error) VALUES (?, ?, ?, ?, ?, ?, ?)")
    .bind(m.tier, m.id, out.ok ? 1 : 0, out.status, out.ms, out.resolvedModel.slice(0, 120), out.error.slice(0, 120)).run();
  return out;
}
// Health: a model that just failed is skipped for a while (longer each time it fails again), so a visitor does not
// wait for every dead or rate-limited provider before a working one answers. One success clears it.
function rawStatus(o: ChatOutcome): number {
  const m = /^(?:http|models)_(\d+)$/u.exec(o.error);
  return m?.[1] !== undefined ? Number(m[1]) : o.status;
}
export function coolMs(o: ChatOutcome, fails: number): number {
  const step = (list: ReadonlyArray<number>): number => list[Math.min(Math.max(fails, 1), list.length) - 1] ?? 0;
  if (o.error === "missing_key") return 15 * 60_000;                       // no key: until one is added (and deployed)
  const s = rawStatus(o);
  if (s === 401 || s === 403 || s === 402 || s === 404) return 60 * 60_000;  // bad key, no credit, unknown model
  if (s === 429) return step([30_000, 120_000, 480_000, 1_800_000]);       // rate limit, then the day's quota
  if (s === 400) return 60_000;
  return step([30_000, 60_000, 120_000, 300_000]);                         // 5xx, timeout, network, bad answer
}
async function cooling(env: Env): Promise<Map<number, number>> {
  const rows = (await env.DB.prepare("SELECT model_id, cool_until FROM model_health WHERE cool_until > ?").bind(Date.now())
    .all<{ model_id: number; cool_until: number }>()).results;
  return new Map(rows.map((r) => [r.model_id, r.cool_until]));
}
async function noteHealth(env: Env, m: StoredModel, o: ChatOutcome): Promise<void> {
  if (o.ok) {
    await env.DB.prepare("DELETE FROM model_health WHERE model_id = ?").bind(m.id).run();
    return;
  }
  const fails = ((await env.DB.prepare("SELECT fails FROM model_health WHERE model_id = ?").bind(m.id).first<{ fails: number }>())?.fails ?? 0) + 1;
  await env.DB.prepare("INSERT INTO model_health (model_id, fails, cool_until, last_status, last_error, updated_at) VALUES (?, ?, ?, ?, ?, datetime('now')) " +
    "ON CONFLICT (model_id) DO UPDATE SET fails = excluded.fails, cool_until = excluded.cool_until, last_status = excluded.last_status, " +
    "last_error = excluded.last_error, updated_at = excluded.updated_at")
    .bind(m.id, fails, Date.now() + coolMs(o, fails), rawStatus(o), o.error.slice(0, 120)).run();
}

// The tier's enabled models in priority order until one answers (the owner's own backups). When they are all busy,
// the free Google backups of the other levels are tried too (never a paid model of another level), and once more
// after a short pause, so a visitor rarely sees "busy".
async function routeChat(env: Env, tier: Tier, input: ChatInput): Promise<ChatOutcome | null> {
  const all = (await allModels(env)).filter((m) => m.enabled === 1);
  let rows = all.filter((m) => m.tier === tier);
  if (input.search !== true) {
    const own = new Set(rows.map((m) => `${m.kind}|${m.base_url}|${m.model}`));
    const free = all.filter((m) => m.tier !== tier && m.kind === "gemini" && !own.has(`${m.kind}|${m.base_url}|${m.model}`));
    const seen = new Set<string>();
    rows = [...rows, ...free.filter((m) => {
      const k = `${m.kind}|${m.base_url}|${m.model}`;
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    })];
  }
  if (input.search === true) {
    // only Google's models search the web: this level's Google model, else any level's. Google gives free keys
    // search only on its 2.5 models (none on 3.x), so those are tried first with the same key.
    const google = rows.filter((m) => m.kind === "gemini");
    const base = google.length > 0 ? google : all.filter((m) => m.kind === "gemini");
    const first = base[0];
    rows = first === undefined ? [] : [...SEARCH_MODELS.map((model) => ({ ...first, model })), ...base];
  }
  let last: ChatOutcome | null = null;
  const cool = await cooling(env);
  const tried: string[] = [];
  const note = (o: ChatOutcome): ChatOutcome => { o.route = tried.join(" "); return o; };
  for (const [i, m] of rows.entries()) {
    if (cool.has(m.id)) continue;
    last = await runModel(env, m, input);
    await noteHealth(env, m, last);
    tried.push(`${String(i + 1)}:${/^(?:http|models)_(\d+)$/u.exec(last.error)?.[1] ?? (last.ok ? "200" : last.error.slice(0, 12))}:${(last.ms / 1000).toFixed(1)}s`);
    if (last.ok) return note(last);
  }
  if (input.search !== true && input.test !== true) {
    // rather an answer from a free open model than "busy" (a test run never spends the visitors' allocation)
    const spare = await lastResort(env, tier, input);
    if (spare !== null) { tried.push(`backup:${String(spare.status)}:${(spare.ms / 1000).toFixed(1)}s`); return note(spare); }
  }
  if (last === null && rows.length > 0) {
    // everything is resting after recent failures and there is no backup left: try the one that rests the shortest
    const m = [...rows].sort((a, b) => (cool.get(a.id) ?? 0) - (cool.get(b.id) ?? 0))[0];
    if (m !== undefined) {
      last = await runModel(env, m, input);
      await noteHealth(env, m, last);
      tried.push(`rest:${last.ok ? "200" : last.error.slice(0, 12)}:${(last.ms / 1000).toFixed(1)}s`);
    }
  }
  return last === null ? null : note(last);
}

// For diagnosis: which routes of the level failed and with what (provider note, HTTP status, first words of the reason; no keys).
async function triedSummary(env: Env, tier: Tier): Promise<string> {
  const rows = (await env.DB.prepare("SELECT m.note AS note, h.last_status AS st, h.last_error AS er FROM model_health h JOIN models m ON m.id = h.model_id " +
    "WHERE m.tier = ? ORDER BY m.priority DESC LIMIT 12").bind(tier).all<{ note: string; st: number; er: string }>()).results;
  return rows.map((r) => `${r.note.split(" · ")[0]}:${r.st}:${r.er.slice(0, 24)}`).join(" | ").replace(/[^\x20-\x7e]/gu, "?").slice(0, 600);
}

// Workers AI on Cloudflare's GPUs in this account, only while today's use stays inside the free allocation.
async function lastResort(env: Env, tier: Tier, input: ChatInput): Promise<ChatOutcome | null> {
  if (env.AI === undefined) return null;
  const day = today();
  const used = (await env.DB.prepare("SELECT neurons FROM ai_usage WHERE day = ?").bind(day).first<{ neurons: number }>())?.neurons ?? 0;
  if (used >= aiCap(env.AI_DAILY_NEURONS)) return null;
  if (input.tools !== undefined && input.tools.length > 0) {
    // a task: the backup model that calls tools keeps it going (the steps still run on the user's side, with approvals)
    const req = aiToolRequest(input);
    const promptChars = JSON.stringify(req).length;
    for (const m of TOOL_MODELS) {
      const started = Date.now();
      let text = "";
      let calls: ReturnType<typeof toolCallsOf> = [];
      let error = "";
      let usage = null;
      try {
        const r = await env.AI.run(m.id, req);
        text = answerText(r);
        calls = toolCallsOf(r);
        usage = usageOf(r);
      } catch (e) {
        error = String(e instanceof Error ? e.message : e).slice(0, 120);
      }
      const ok = text !== "" || calls.length > 0;
      const spent = error === "" ? neuronsUsed(m, usage, promptChars, text.length + JSON.stringify(calls).length) : 0;
      await env.DB.prepare("INSERT INTO ai_usage (day, neurons, calls) VALUES (?, ?, 1) ON CONFLICT (day) DO UPDATE SET " +
        "neurons = ai_usage.neurons + excluded.neurons, calls = ai_usage.calls + 1").bind(day, spent).run();
      await env.DB.prepare("INSERT INTO model_log (tier, model_id, ok, status, ms, resolved_model, error) VALUES (?, NULL, ?, ?, ?, ?, ?)")
        .bind(tier, ok ? 1 : 0, ok ? 200 : 502, Date.now() - started, m.id, error || (ok ? "" : "empty")).run();
      if (ok) {
        return { ok: true, status: 200, body: asToolCompletion(text, calls, usage), resolvedModel: m.id, ms: Date.now() - started, error: "" };
      }
    }
  }
  const plain = plainMessages(input.messages);
  if (plain.length === 0) return null;
  // this backup has no tools: in a task it says so plainly instead of pretending a step was done
  const messages = input.tools !== undefined && input.tools.length > 0
    ? [{ role: "system" as const, content: "The main models are busy, so no tools can run right now. Do not claim that any action was done. " +
        "Help with what can be done in words (explain the steps the user can take), and say briefly that the task can continue when the main models are back. Answer in the user's language." }, ...plain]
    : plain;
  const promptChars = messages.reduce((n, m) => n + m.content.length, 0);
  for (const m of AI_MODELS) {
    const started = Date.now();
    let text = "";
    let error = "";
    let usage = null;
    try {
      const r = await env.AI.run(m.id, aiRequest(input, messages));
      text = answerText(r);
      usage = usageOf(r);
    } catch (e) {
      error = String(e instanceof Error ? e.message : e).slice(0, 120);
    }
    const spent = error === "" ? neuronsUsed(m, usage, promptChars, text.length) : 0;
    await env.DB.prepare("INSERT INTO ai_usage (day, neurons, calls) VALUES (?, ?, 1) ON CONFLICT (day) DO UPDATE SET " +
      "neurons = ai_usage.neurons + excluded.neurons, calls = ai_usage.calls + 1").bind(day, spent).run();
    await env.DB.prepare("INSERT INTO model_log (tier, model_id, ok, status, ms, resolved_model, error) VALUES (?, NULL, ?, ?, ?, ?, ?)")
      .bind(tier, text !== "" ? 1 : 0, text !== "" ? 200 : 502, Date.now() - started, m.id, error || (text === "" ? "empty" : "")).run();
    if (text !== "") {
      return { ok: true, status: 200, body: asCompletion(m.id, text, usage), resolvedModel: m.id, ms: Date.now() - started, error: "" };
    }
  }
  return null;
}

/* ---------------- web search: the model uses the server's search tools ---------------- */
const toolCallShape = z.object({ id: z.string(), function: z.object({ name: z.string(), arguments: z.string().optional() }) }).loose();
const replyShape = z.object({ choices: z.array(z.object({ message: z.object({ content: z.string().nullable().optional(),
  tool_calls: z.array(toolCallShape).optional() }).loose() })) });

// Searching may take this long before the answer is written from what was found (each page read and search also has
// its own time limit): measured live, a search question took 65-101 s when every step ran one after another.
const SEARCH_BUDGET_MS = 45_000;

async function searchChat(env: Env, tier: Tier, input: ChatInput, history: ReadonlyArray<{ role: string; content: string }>): Promise<ChatOutcome | null> {
  const started = Date.now();
  const messages: Array<unknown> = [{ role: "system", content: SEARCH_SYSTEM }, ...history];
  const used: Array<string> = [];
  const found: Array<string> = [];            // what the searches and pages returned, for the final answer
  const hitUrls: Array<string> = [];          // the results' addresses, best first
  const log: Array<{ step: string; detail: string; results: number; ms: number }> = [];
  let last: ChatOutcome | null = null;
  for (let round = 0; round < 4; round += 1) {
    if (Date.now() - started > SEARCH_BUDGET_MS) break;      // enough time spent: answer from what was found
    const t0 = Date.now();
    last = await routeChat(env, tier, { ...input, messages, tools: SEARCH_TOOLS, search: false, effort: "low" });
    log.push({ step: "model", detail: `round ${String(round + 1)}`, results: 0, ms: Date.now() - t0 });
    if (last === null || !last.ok) return last;
    const r = replyShape.safeParse(last.body);
    const msg = r.success ? r.data.choices[0]?.message : undefined;
    const calls = msg?.tool_calls ?? [];
    if (msg === undefined || calls.length === 0) {
      return withSources(last, msg?.content ?? "", used, log);
    }
    messages.push(msg);
    // the round's searches and page reads run together, then their results go back in the order they were asked
    const done = await Promise.all(calls.slice(0, 4).map(async (c) => {
      const t = Date.now();
      let raw: unknown = null;
      try {
        raw = JSON.parse(c.function.arguments ?? "{}");
      } catch {
        raw = null;                              // a model that wrote broken arguments gets "bad arguments" back
      }
      const args = z.object({ query: z.string().optional(), url: z.string().optional() }).safeParse(raw);
      if (args.success && c.function.name === "web_search" && args.data.query !== undefined) {
        const s = await webSearch(args.data.query);
        return { c, result: s.results.length > 0 ? s as unknown : { results: [], note: "no results for these words: try different, shorter words" },
          entry: { step: "search", detail: `${args.data.query} (${s.engine})`, results: s.results.length, ms: Date.now() - t },
          hits: s.results.map((h) => `${h.title} — ${h.url}\n${h.snippet}`), url: "", links: s.results.map((h) => h.url) };
      }
      if (args.success && c.function.name === "read_page" && args.data.url !== undefined) {
        const text = await readPage(args.data.url);
        return { c, result: text as unknown, entry: { step: "read", detail: args.data.url, results: text.length, ms: Date.now() - t },
          hits: [`PAGE ${args.data.url}:\n${text.slice(0, 2500)}`], url: args.data.url, links: [] as string[] };
      }
      return { c, result: "bad arguments" as unknown, entry: null, hits: [] as string[], url: "", links: [] as string[] };
    }));
    for (const d of done) {
      if (d.entry !== null) log.push(d.entry);
      if (d.url !== "") used.push(d.url);
      found.push(...d.hits);
      for (const u of d.links) if (!hitUrls.includes(u)) hitUrls.push(u);
      messages.push({ role: "tool", tool_call_id: d.c.id, name: d.c.function.name, content: JSON.stringify(d.result).slice(0, 9000) });
    }
  }
  // measured live: a model may only search and never open a page, and the snippets rarely hold the fact asked for
  // (a phone number): the two best results are read now, together, so the answer comes from the pages themselves
  if (used.length === 0 && hitUrls.length > 0) {
    const t = Date.now();
    const pages = await Promise.all(hitUrls.slice(0, 2).map(async (u) => ({ u, text: await readPage(u) })));
    for (const p of pages) {
      used.push(p.u);
      found.push(`PAGE ${p.u}:\n${p.text.slice(0, 2500)}`);
      log.push({ step: "read", detail: `${p.u} (before answering)`, results: p.text.length, ms: Date.now() - t });
    }
  }
  // enough searching: answer now from what was found (plain text in, plain text out: no more tool calls)
  const notes = found.length > 0 ? found.join("\n\n").slice(0, 24_000) : "(the searches found nothing)";
  const final: Array<unknown> = [
    { role: "system", content: SEARCH_SYSTEM },
    ...history,
    { role: "user", content: `Search results and pages read so far:\n${notes}\n\nAnswer my request now from these only. If the answer is not in them, say clearly that you did not find it and suggest where to look. Include the links.` },
  ];
  // measured live: left to think freely, the free model spent its whole answer length thinking and said nothing
  last = await routeChat(env, tier, { ...input, messages: final, tools: undefined, search: false, effort: "low", max_tokens: 4000 });
  if (last === null || !last.ok) return last;
  const r = replyShape.safeParse(last.body);
  let text = r.success ? (r.data.choices[0]?.message.content ?? "") : "";
  if (text.trim() === "") {
    const top = found.filter((f) => !f.startsWith("PAGE ")).slice(0, 6);
    text = top.length > 0 ? `هذي أهم النتائج اللي لقيتها في البحث:\n\n${top.map((f) => "• " + f.replace(/\n/gu, "\n  ")).join("\n\n")}`
      : "بحثت وما لقيت نتيجة واضحة. جرّب تكتب الطلب بكلمات ثانية أو تحدد أكثر.";
  }
  return withSources(last, text, used, log);
}

function withSources(out: ChatOutcome, text: string, used: ReadonlyArray<string>, log: ReadonlyArray<unknown>): ChatOutcome {
  const links = used.filter((u, i) => used.indexOf(u) === i).slice(0, 8);
  const tail = links.length > 0 && !links.some((u) => text.includes(u)) ? `\n\nالمصادر:\n${links.map((u) => "- " + u).join("\n")}` : "";
  const body = { ...out.body, choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: text + tail } }], search_log: log };
  return { ...out, body };
}

/* ---------------- request schemas ---------------- */

const chatBody = z.object({
  model: z.string().optional(),
  messages: z.array(z.unknown()).min(1).max(400),
  tools: z.array(z.unknown()).max(200).optional(),
  temperature: z.number().optional(),
  max_tokens: z.number().int().positive().max(32_768).optional(),
  search: z.union([z.boolean(), z.literal("auto")]).optional(),
  long: z.boolean().optional(),           // a long answer (a whole website): each route may take up to LONG_ROUTE_MS
});
const LONG_ROUTE_MS = 100_000;

const SEARCH_MODELS = ["gemini-2.5-flash-lite", "gemini-2.5-flash"];
// "ابحث / دوّر / فتّش / search / find / look up" in the last message: answer from a live Google search
const SEARCH_WORDS = /(بحث|ابحث|يبحث|دور|دوّر|دورلي|فتش|فتّش|قوقل|جوجل|google|search|look\s*up|find\s+(me|a|an|the))/iu;
// asking for a link is a search too ("أبغى رابط تحميل ..."), unless it is the link of something the user made
const LINK_WORDS = /(رابط|روابط|لينك|لنك|\blink\b|\burl\b|الموقع الرسمي|official\s+(site|website|page))/iu;
const OWN_THING = /(اللي\s*(سويت|بنيت|عملت|انشأت|أنشأت|سويته|بنيته|عملته)|موقعي|مشروعي|ملفي|ملفاتي|تطبيقي)/iu;
// the app on a computer has its own tools for local work: "search my files" or "open ... in the browser" is not a web search
const LOCAL_WORDS = /(جهازي|كمبيوتري|حاسوبي|ملفاتي|ملفي|مجلد|الشاشة|سطح المكتب|الطرفية|افتح|شغّل|نفّذ|نفذ|my\s+(computer|pc|files?|folder|desktop)|\bopen\b|\bterminal\b)/iu;
const WEB_WORDS = /(الإنترنت|الانترنت|النت(?![\u0600-\u06FF])|قوقل|جوجل|google|الويب|\bweb\b|\bonline\b)/iu;
const wantsSearch = (text: string): boolean => WEB_WORDS.test(text)
  || ((SEARCH_WORDS.test(text) || (LINK_WORDS.test(text) && !OWN_THING.test(text))) && !LOCAL_WORDS.test(text));
function lastUserText(messages: ReadonlyArray<unknown>): string {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = z.object({ role: z.string(), content: z.unknown() }).safeParse(messages[i]);
    if (m.success && m.data.role === "user") {
      const c = m.data.content;
      return typeof c === "string" ? c : JSON.stringify(c ?? "");
    }
  }
  return "";
}
const credentials = z.object({ email: z.string().trim().toLowerCase().email().max(200), password: z.string().min(8).max(200) });
const httpsUrl = z.string().max(300).regex(/^(https:\/\/\S+|http:\/\/127\.0\.0\.1(:\d+)?(\/\S*)?)$/);
const modelName = z.string().max(120).regex(/^[\w.:/@+-]*$/);
const apiKey = z.string().min(8).max(400).regex(/^\S+$/);
const weight = z.number().int().min(0).max(100);
const ownerAction = z.discriminatedUnion("action", [
  z.object({ action: z.literal("check") }),
  z.object({ action: z.literal("add"), tier: z.enum(TIERS), kind: z.enum(["openai", "gemini"]),
    base_url: z.union([httpsUrl, z.literal("")]), model: modelName, api_key: apiKey, note: z.string().max(80).optional() }),
  z.object({ action: z.literal("update"), id: z.number().int().positive(), tier: z.enum(TIERS).optional(), base_url: z.union([httpsUrl, z.literal("")]).optional(),
    model: modelName.optional(), enabled: z.boolean().optional(), priority: z.number().int().min(-100).max(100).optional(),
    note: z.string().max(80).optional(), api_key: apiKey.optional() }),
  z.object({ action: z.literal("delete"), id: z.number().int().positive() }),
  z.object({ action: z.literal("test"), id: z.number().int().positive() }),
  z.object({ action: z.literal("remote_models"), id: z.number().int().positive() }),
  z.object({ action: z.literal("limits"), limit_anon: z.number().int().min(0).max(100_000), limit_user: z.number().int().min(0).max(1_000_000),
    weights: z.object({ max: weight, strong: weight, medium: weight, light: weight, fast: weight }).partial().optional() }),
]);

async function body(req: Request): Promise<unknown> {
  const text = await req.text();
  if (text.length > 2_000_000) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function firstReply(b: ChatBody): string {
  const r = z.object({ choices: z.array(z.object({ message: z.object({ content: z.string().nullable().optional() }).optional() })) }).safeParse(b);
  return r.success ? (r.data.choices[0]?.message?.content ?? "") : "";
}
async function testModel(env: Env, m: StoredModel): Promise<Record<string, unknown>> {
  const o = await runModel(env, m, { messages: [{ role: "user", content: "ردّ بكلمة واحدة فقط: تم" }], max_tokens: 256 });
  return { configured: true, ok: o.ok, status: o.status, ms: o.ms, model: o.resolvedModel, error: o.error, reply: o.ok ? firstReply(o.body).slice(0, 80) : "" };
}

/* ---------------- handlers ---------------- */

// AI usage costs the owner real money (a paid provider key behind callModel/models.ts), so every caller must be a
// known account first — an anonymous visitor (kind "anon", keyed only by IP) never reaches the model-calling code
// below. This is the one gate asked for in docs/systems/require-signin-for-ai.md: it closes the anonymous-abuse
// hole, but a signed-in account's own per-day call-count limit (limit_user) is not a real-dollar budget cap — see
// that doc's honest caveat before assuming this protects total spend from a single abusive account.
const SIGNIN_REQUIRED_MSG = "لازم تسجّل الدخول أو تنشئ حساباً مجانياً أولاً قبل استخدام الذكاء الاصطناعي. سجّل الدخول أو أنشئ حساباً من نفس الصفحة.";

async function handleChat(req: Request, env: Env): Promise<Response> {
  if (tooFast(`chat:${ipOf(req, env)}`, 60)) return fail(req, env, 429, "تم تجاوز حد الطلبات (60 طلباً في الدقيقة). حاول بعد قليل.");
  const parsed = chatBody.safeParse(await body(req));
  if (!parsed.success) return fail(req, env, 400, "طلب غير صالح.");
  const caller = await identify(req, env);
  if (caller.kind === "anon") return fail(req, env, 401, SIGNIN_REQUIRED_MSG);
  const name = parsed.data.model ?? "";
  const tier = tierFromName(name) ?? "medium";
  const all = await limits(env);
  const cost = caller.kind === "owner" || (caller.kind === "user" && (await ownerAccount(env, caller.email))) ? 0 : all.weights[tier];
  if (cost > 0) {
    const limit = caller.kind === "user" ? all.limit_user : all.limit_anon;
    if ((await spend(env, caller, cost, limit)) === null) {
      const base = caller.kind === "user" ? "وصلت للحد اليومي لحسابك. يتجدد رصيدك غداً." : "وصلت للحد اليومي للزوار. أنشئ حساباً مجانياً للحصول على المزيد.";
      return fail(req, env, 429, cost > 1 ? `${base} مستوى «${LEVEL_AR[tier]}» يحسب ${String(cost)} من الرصيد؛ جرّب مستوى أخف.` : base);
    }
  }
  const want = parsed.data.search ?? "auto";
  const search = want === true || (want === "auto" && wantsSearch(lastUserText(parsed.data.messages)));
  // a search answer: earlier tool calls and their results are kept as text, then the model searches the web through
  // the server's own web_search / read_page tools (Google's built-in search is not free), at most 6 rounds
  const flat = parsed.data.messages.flatMap((raw) => {
    const m = z.object({ role: z.string(), content: z.unknown() }).safeParse(raw);
    if (!m.success || m.data.role === "tool") return [];
    const c = m.data.content;
    const text = typeof c === "string" ? c : c === null || c === undefined ? "" : JSON.stringify(c);
    return text === "" ? [] : [{ role: m.data.role === "system" ? "system" : m.data.role, content: text }];
  });
  let out: ChatOutcome | null;
  const test = (req.headers.get("x-wonba-purpose") ?? "").toLowerCase() === "test";
  const input: ChatInput = { messages: parsed.data.messages, tools: parsed.data.tools, temperature: parsed.data.temperature,
    max_tokens: parsed.data.max_tokens, search: false, test, timeoutMs: parsed.data.long === true ? LONG_ROUTE_MS : undefined };
  if (search) {
    out = await searchChat(env, tier, input, flat);
    // no searching model answered: a plain answer (the free backup included) beats "busy"
    if (out === null || !out.ok) out = (await routeChat(env, tier, input)) ?? out;
  } else {
    out = await routeChat(env, tier, input);
  }
  if (cost > 0 && (out === null || !out.ok)) await refund(env, caller, cost);   // no answer, no charge
  else if (cost > 1 && out !== null && out.resolvedModel.startsWith("@cf/")) {
    await refund(env, caller, cost - 1);                     // the free backup answered: it costs like the lightest level
  }
  if (out === null) return fail(req, env, 503, "لا يوجد نموذج مفعّل لهذا المستوى بعد.");
  if (!out.ok && env.AI !== undefined) {
    // nothing answered and the free backup's allocation for today is used up: say that, not "key missing" or "busy"
    const used = (await env.DB.prepare("SELECT neurons FROM ai_usage WHERE day = ?").bind(today()).first<{ neurons: number }>())?.neurons ?? 0;
    if (used >= aiCap(env.AI_DAILY_NEURONS)) {
      const r = fail(req, env, 503, "النماذج غير متاحة الآن: انتهى رصيد اليوم المجاني ولا يوجد مزوّد آخر متاح. يتجدد الساعة 3 فجراً بتوقيت السعودية (منتصف الليل UTC).");
      r.headers.set("x-wonba-tried", await triedSummary(env, tier));
      return r;
    }
  }
  const res = reply(req, env, out.ok ? 200 : out.status, out.ok ? { ...out.body, model: name } : out.body);
  if (out.route !== undefined && out.route !== "") res.headers.set("x-wonba-route", out.route.slice(0, 300));
  return res;
}

/* ---------------- websites from code: a page from the chat gets its own address ---------------- */

const PAGE_MAX = 400_000;
const PAGE_PATH = /^[\w.@-]{1,80}(\/[\w.@-]{1,80}){0,4}$/u;
const pageInput = z.object({
  html: z.string().max(PAGE_MAX).optional(),
  // a whole site: its files by path (index.html, about.html, style.css, ...), served at /p/<id>/<path>
  files: z.record(z.string().regex(PAGE_PATH), z.string()).optional(),
  title: z.string().max(120).optional(),
  id: z.string().regex(/^[a-z0-9]{10}$/u).optional(),
});
const PAGE_TYPES: Readonly<Record<string, string>> = {
  html: "text/html; charset=utf-8", htm: "text/html; charset=utf-8", css: "text/css; charset=utf-8",
  js: "text/javascript; charset=utf-8", mjs: "text/javascript; charset=utf-8", json: "application/json; charset=utf-8",
  svg: "image/svg+xml; charset=utf-8", txt: "text/plain; charset=utf-8", md: "text/plain; charset=utf-8",
  xml: "application/xml; charset=utf-8", webmanifest: "application/manifest+json; charset=utf-8",
};

// The files of a site, or null when they are not a site that can be published (too many, too big, no home page, bad names).
export function siteFiles(files: Readonly<Record<string, string>> | undefined): Record<string, string> | null {
  if (files === undefined) return null;
  const list = Object.entries(files);
  if (list.length === 0 || list.length > 80 || files["index.html"] === undefined) return null;
  let size = 0;
  for (const [p, c] of list) {
    if (p.split("/").some((part) => part === "." || part === "..")) return null;
    size += p.length + c.length;
  }
  return size <= PAGE_MAX ? Object.fromEntries(list) : null;
}

async function publishPage(req: Request, env: Env): Promise<Response> {
  const parsed = pageInput.safeParse(await body(req));
  if (!parsed.success) return fail(req, env, 400, "الصفحة فاضية أو أكبر من 400 KB.");
  const files = siteFiles(parsed.data.files);
  if (parsed.data.files !== undefined && files === null) return fail(req, env, 400, "ملفات الموقع غير صالحة: يلزم index.html، و80 ملفاً بحد أقصى، و400 KB للكل.");
  const html = files !== null ? files["index.html"] ?? "" : parsed.data.html ?? "";
  if (html === "") return fail(req, env, 400, "الصفحة فاضية أو أكبر من 400 KB.");
  const caller = await identify(req, env);
  if (tooFast(`pages:${caller.subject}`, 30) && caller.kind !== "owner") return fail(req, env, 429, "طلبات نشر كثيرة في دقيقة واحدة. انتظر قليلاً ثم حاول.");
  const title = parsed.data.title ?? "";
  const stored = files === null ? "" : JSON.stringify(files);
  let id = parsed.data.id ?? "";
  if (id !== "") {                       // updating a page: only the one who made it
    const row = await env.DB.prepare("SELECT owner FROM pages WHERE id = ?").bind(id).first<{ owner: string }>();
    if (row === null || row.owner !== caller.subject) id = "";
  }
  if (id === "") {
    const daily = caller.kind === "anon" ? 10 : 100;
    const made = (await env.DB.prepare("SELECT count(*) AS n FROM pages WHERE owner = ? AND created_at >= ?")
      .bind(caller.subject, `${today()} 00:00:00`).first<{ n: number }>())?.n ?? 0;
    if (made >= daily && caller.kind !== "owner") return fail(req, env, 429, "وصلت لحد نشر الصفحات الجديدة اليوم. تقدر تحدّث صفحاتك الحالية.");
    id = Array.from(crypto.getRandomValues(new Uint8Array(10)), (b) => "abcdefghijkmnpqrstuvwxyz23456789"[b % 32]).join("");
    await env.DB.prepare("INSERT INTO pages (id, owner, title, html, files) VALUES (?, ?, ?, ?, ?)").bind(id, caller.subject, title, html, stored).run();
  } else {
    await env.DB.prepare("UPDATE pages SET html = ?, files = ?, title = ?, updated_at = datetime('now') WHERE id = ?").bind(html, stored, title, id).run();
  }
  const front = req.headers.get("x-wonba-front") ?? "";             // asked through the second address: its links use it too
  const base = /^https:\/\/[a-z0-9-]+\.pages\.dev$/u.test(front) ? front : new URL(req.url).origin;
  return reply(req, env, 200, { id, url: files === null ? `${base}/p/${id}` : `${base}/p/${id}/` });
}

function pageNotFound(): Response {
  return new Response("<!doctype html><meta charset=utf-8><title>غير موجودة</title><p style='font:18px system-ui;text-align:center;margin-top:20vh'>الصفحة غير موجودة.</p>", { status: 404, headers: { "content-type": "text/html; charset=utf-8" } });
}

// rest: what follows /p/ in the address, as it was asked ("<id>", "<id>/", "<id>/about.html")
async function servePage(env: Env, rest: string): Promise<Response> {
  const slash = rest.indexOf("/");
  const id = slash < 0 ? rest : rest.slice(0, slash);
  const row = /^[a-z0-9]{10}$/u.test(id) ? await env.DB.prepare("SELECT html, files FROM pages WHERE id = ?").bind(id).first<{ html: string; files: string | null }>() : null;
  if (row === null) return pageNotFound();
  let body = row.html, type = PAGE_TYPES["html"] ?? "text/html";
  if (row.files !== null && row.files !== "") {
    // a whole site: its own address ends with "/" so the pages' relative links (style.css, about.html) work
    if (slash < 0) return new Response(null, { status: 301, headers: { location: `/p/${id}/` } });
    let path: string;
    try {
      path = decodeURIComponent(rest.slice(slash + 1));
    } catch {
      return pageNotFound();
    }
    if (path === "" || path.endsWith("/")) path += "index.html";
    const files = JSON.parse(row.files) as Record<string, string>;
    const hit = files[path] ?? (/\.[a-z0-9]+$/iu.test(path) ? undefined : files[`${path}.html`]);
    if (hit === undefined) return pageNotFound();
    const ext = (/\.([a-z0-9]+)$/iu.exec(path)?.[1] ?? "html").toLowerCase();
    body = hit;
    type = PAGE_TYPES[ext] ?? "text/plain; charset=utf-8";
  } else if (slash >= 0 && rest.slice(slash + 1) !== "") {
    return pageNotFound();
  }
  // pages may keep data in the browser (a cart, a to-do list), but no form can send data away
  const headers: Record<string, string> = { "content-type": type, "x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "cache-control": "public, max-age=60" };
  if (type.startsWith("text/html") || type.startsWith("image/svg")) headers["content-security-policy"] = "sandbox allow-scripts allow-same-origin allow-popups allow-modals; form-action 'none'";
  return new Response(body, { headers });
}

const TAKEN_MESSAGE = "هذا الإيميل مسجّل من قبل؛ سجّل الدخول بدلاً من ذلك.";
const WAIT_MESSAGE = "محاولات دخول خاطئة كثيرة على هذا الحساب. انتظر ربع ساعة ثم حاول من جديد.";

async function handleAuth(req: Request, env: Env, path: string): Promise<Response> {
  if (path === "/api/auth/me") {
    const c = await identify(req, env);
    if (c.kind !== "user") return fail(req, env, 401, "لست مسجّلاً الدخول.");
    const row = await env.DB.prepare("SELECT created_at FROM users WHERE id = ?").bind(c.userId).first<{ created_at: string }>();
    return reply(req, env, 200, { email: c.email, created_at: row?.created_at ?? "", usage: await usage(env, c), unlimited: await ownerAccount(env, c.email) });
  }
  if (req.method !== "POST") return fail(req, env, 405, "طريقة غير مسموحة.");
  if (tooFast(`auth:${ipOf(req, env)}`, 10)) return fail(req, env, 429, "محاولات كثيرة؛ انتظر دقيقة ثم حاول.");
  if (path === "/api/auth/logout") {
    const auth = req.headers.get("authorization") ?? "";
    if (auth.startsWith("Bearer ")) await env.DB.prepare("DELETE FROM sessions WHERE token_hash = ?").bind(await sha256(auth.slice(7).trim())).run();
    return reply(req, env, 200, { ok: true });
  }
  if (path === "/api/auth/password") {
    const c = await identify(req, env);
    if (c.kind !== "user") return fail(req, env, 401, "لست مسجّلاً الدخول.");
    const p = z.object({ current: z.string().max(200), next: z.string().min(8).max(200) }).safeParse(await body(req));
    if (!p.success) return fail(req, env, 400, "كلمة المرور الجديدة 8 أحرف على الأقل.");
    const lock = await loginKey(c.email);
    if ((await eventCount(env, lock)) >= LOGIN_FAILS) return fail(req, env, 429, WAIT_MESSAGE);
    const row = await env.DB.prepare("SELECT pass FROM users WHERE id = ?").bind(c.userId).first<{ pass: string }>();
    if (row === null || !(await checkPassword(p.data.current, row.pass))) {
      await countEvent(env, lock, LOGIN_WAIT_MS, true);
      return fail(req, env, 403, "كلمة المرور الحالية غير صحيحة.");
    }
    await env.DB.prepare("UPDATE users SET pass = ? WHERE id = ?").bind(await hashPassword(p.data.next), c.userId).run();
    return reply(req, env, 200, { ok: true });
  }
  const cred = credentials.safeParse(await body(req));
  if (!cred.success) return fail(req, env, 400, "اكتب إيميلاً صحيحاً وكلمة مرور من 8 أحرف على الأقل.");
  const { email, password } = cred.data;
  if (path === "/api/auth/signup") {
    const exists = await env.DB.prepare("SELECT id FROM users WHERE email = ?").bind(email).first();
    if (exists !== null) return fail(req, env, 409, TAKEN_MESSAGE);
    const from = `signup:${ipOf(req, env)}`;
    if ((await eventCount(env, from)) >= signupsPerAddress(env)) {
      return fail(req, env, 429, "أُنشئت حسابات كثيرة من هذا الاتصال اليوم. حاول غداً، أو سجّل الدخول بحساب موجود.");
    }
    let row: { id: number } | null;
    try {
      row = await env.DB.prepare("INSERT INTO users (email, pass) VALUES (?, ?) RETURNING id").bind(email, await hashPassword(password)).first<{ id: number }>();
    } catch (e) {
      // two sign-ups with the same e-mail at once: the second one finds it taken
      if ((await env.DB.prepare("SELECT id FROM users WHERE email = ?").bind(email).first()) !== null) return fail(req, env, 409, TAKEN_MESSAGE);
      throw e;
    }
    if (row === null) return fail(req, env, 500, "تعذّر إنشاء الحساب.");
    await countEvent(env, from, 86_400_000);
    return reply(req, env, 200, { token: await newSession(env, row.id), email });
  }
  if (path === "/api/auth/login") {
    const lock = await loginKey(email);
    if ((await eventCount(env, lock)) >= LOGIN_FAILS) return fail(req, env, 429, WAIT_MESSAGE);
    const row = await env.DB.prepare("SELECT id, pass FROM users WHERE email = ?").bind(email).first<{ id: number; pass: string }>();
    if (row === null || !(await checkPassword(password, row.pass))) {
      await countEvent(env, lock, LOGIN_WAIT_MS, true);
      return fail(req, env, 401, "الإيميل أو كلمة المرور غير صحيحة.");
    }
    await forget(env, lock);
    if (Math.random() < 0.05) await env.DB.prepare("DELETE FROM sessions WHERE expires_at < ?").bind(new Date().toISOString()).run();
    return reply(req, env, 200, { token: await newSession(env, row.id), email });
  }
  return fail(req, env, 404, "غير موجود.");
}

/* ---------------- who is on the site: a random id per browser, no IP and no account ---------------- */
async function handlePing(req: Request, env: Env): Promise<Response> {
  if (tooFast(`ping:${ipOf(req, env)}`, 40)) return reply(req, env, 200, { ok: true });
  const p = z.object({ v: z.string().regex(/^[A-Za-z0-9_-]{8,40}$/u), page: z.string().max(40).optional() }).safeParse(await body(req));
  if (!p.success) return fail(req, env, 400, "طلب غير صالح.");
  await env.DB.prepare("INSERT INTO presence (visitor, at, page) VALUES (?, ?, ?) ON CONFLICT (visitor) DO UPDATE SET at = excluded.at, page = excluded.page")
    .bind(p.data.v, new Date().toISOString(), (p.data.page ?? "").replace(/[^\w.-]/gu, "").slice(0, 40)).run();
  if (Math.random() < 0.01) {
    await env.DB.prepare("DELETE FROM presence WHERE at < ?").bind(new Date(Date.now() - 3 * 86_400_000).toISOString()).run();
  }
  return reply(req, env, 200, { ok: true });
}

// Numbers for the owner's accounts only: who is here now, today's visitors, accounts, messages, busy answers.
async function handleStats(req: Request, env: Env): Promise<Response> {
  const c = await identify(req, env);
  if (!(c.kind === "owner" || (c.kind === "user" && (await ownerAccount(env, c.email))))) {
    return fail(req, env, 403, "هذه الأرقام لحسابات المالك فقط.");
  }
  const n = async (sql: string, ...args: Array<string | number>): Promise<number> =>
    (await env.DB.prepare(sql).bind(...args).first<{ n: number | null }>())?.n ?? 0;
  const ago = (ms: number): string => new Date(Date.now() - ms).toISOString();
  const day = today();
  const pages = (await env.DB.prepare("SELECT page, count(*) AS n FROM presence WHERE at > ? GROUP BY page ORDER BY n DESC LIMIT 8")
    .bind(ago(2 * 60_000)).all<{ page: string; n: number }>()).results;
  return reply(req, env, 200, {
    online_now: await n("SELECT count(*) AS n FROM presence WHERE at > ?", ago(2 * 60_000)),
    online_pages: pages,
    visitors_today: await n("SELECT count(*) AS n FROM presence WHERE at >= ?", `${day}T00:00:00`),
    visitors_7d: await n("SELECT count(*) AS n FROM presence WHERE at > ?", ago(7 * 86_400_000)),
    accounts: await n("SELECT count(*) AS n FROM users"),
    new_accounts_today: await n("SELECT count(*) AS n FROM users WHERE created_at >= ?", `${day} 00:00:00`),
    chatting_today: await n("SELECT count(*) AS n FROM usage WHERE day = ?", day),
    messages_today: await n("SELECT sum(count) AS n FROM usage WHERE day = ?", day),
    answers_today: await n("SELECT count(*) AS n FROM model_log WHERE ok = 1 AND created_at >= ?", `${day} 00:00:00`),
    busy_today: await n("SELECT count(*) AS n FROM model_log WHERE status = 429 AND created_at >= ?", `${day} 00:00:00`),
    failed_today: await n("SELECT count(*) AS n FROM model_log WHERE ok = 0 AND created_at >= ?", `${day} 00:00:00`),
    backup_answers_today: await n("SELECT count(*) AS n FROM model_log WHERE model_id IS NULL AND ok = 1 AND created_at >= ?", `${day} 00:00:00`),
    backup_neurons_today: Math.round(await n("SELECT neurons AS n FROM ai_usage WHERE day = ?", day)),
    since: "presence counting started with this update",
  });
}

// Every enabled model of every level, tested one by one with a tiny real request (owner accounts only).
async function handleModelsCheck(req: Request, env: Env): Promise<Response> {
  const c = await identify(req, env);
  if (!(c.kind === "owner" || (c.kind === "user" && (await ownerAccount(env, c.email))))) {
    return fail(req, env, 403, "فحص النماذج لحسابات المالك فقط.");
  }
  if (tooFast(`modelscheck:${c.subject}`, 6, 600_000)) return fail(req, env, 429, "انتظر دقائق قبل فحص جديد.");
  const rows = (await allModels(env)).filter((m) => m.enabled === 1);
  const results = await Promise.all(rows.map(async (m) => {
    const t = await testModel(env, m);
    return { ...t, level: m.tier, priority: m.priority, note: m.note, model: m.model, ok: t["ok"] === true };
  }));
  const order: Record<string, number> = { max: 0, strong: 1, medium: 2, light: 3, fast: 4 };
  results.sort((a, b) => (order[a.level] ?? 9) - (order[b.level] ?? 9) || b.priority - a.priority);
  const levels = TIERS.map((t) => ({ level: t, answers: results.some((r) => r.level === t && r.ok === true),
    primary_ok: results.find((r) => r.level === t)?.ok === true }));
  const backup = await checkBackup(env);
  return reply(req, env, 200, { checked: results.length, working: results.filter((r) => r.ok).length, levels, results, backup });
}

// The last-resort model, asked one tiny real question (counted in today's free allocation like any backup answer).
async function checkBackup(env: Env): Promise<Record<string, unknown>> {
  if (env.AI === undefined) return { available: false, note: "Workers AI is not bound to this server" };
  const day = today();
  const used = (await env.DB.prepare("SELECT neurons FROM ai_usage WHERE day = ?").bind(day).first<{ neurons: number }>())?.neurons ?? 0;
  const m = AI_MODELS[0];
  if (m === undefined) return { available: false };
  const started = Date.now();
  try {
    const messages = plainMessages([{ role: "user", content: "قل كلمة: تمام" }]);
    const r = await env.AI.run(m.id, aiRequest({ messages, max_tokens: 256 }, messages));
    const text = answerText(r);
    const spent = neuronsUsed(m, usageOf(r), 20, text.length);
    await env.DB.prepare("INSERT INTO ai_usage (day, neurons, calls) VALUES (?, ?, 1) ON CONFLICT (day) DO UPDATE SET " +
      "neurons = ai_usage.neurons + excluded.neurons, calls = ai_usage.calls + 1").bind(day, spent).run();
    return { available: true, ok: text !== "", model: m.id, ms: Date.now() - started, answer: text.slice(0, 80),
      neurons_today: Math.round(used + spent), cap: aiCap(env.AI_DAILY_NEURONS) };
  } catch (e) {
    return { available: true, ok: false, model: m.id, ms: Date.now() - started, error: String(e instanceof Error ? e.message : e).slice(0, 200) };
  }
}

async function handleOwner(req: Request, env: Env, path: string): Promise<Response> {
  const ip = ipOf(req, env);
  if (tooFast(`ownerfail:${ip}`, 10, 600_000) && !(await isOwner(env, req.headers.get("x-owner-key") ?? ""))) {
    return fail(req, env, 429, "محاولات كثيرة. حاول بعد عشر دقائق.");
  }
  if (!(await isOwner(env, req.headers.get("x-owner-key") ?? ""))) return fail(req, env, 403, "مفتاح المالك غير صحيح.");
  minuteHits.delete(`ownerfail:${ip}`);
  if (path === "/api/owner/selftest") {
    const rows = (await allModels(env)).filter((m) => m.enabled === 1);
    const out: Record<string, unknown> = {};
    for (const tier of TIERS) {
      const m = rows.find((r) => r.tier === tier);
      out[tier] = m === undefined ? { configured: false } : await testModel(env, m);
    }
    return reply(req, env, 200, { selftest: out });
  }
  if (req.method === "GET") {
    const rows = await allModels(env);
    const models = await Promise.all(rows.map(async (m) => {
      const key = await keyOf(env, m);
      return { id: m.id, tier: m.tier, kind: m.kind, base_url: m.base_url, model: m.model, enabled: m.enabled === 1, priority: m.priority, note: m.note, key_hint: key === null ? "" : `…${key.slice(-4)}` };
    }));
    const recent = (await env.DB.prepare("SELECT created_at, tier, model_id, ok, status, ms, resolved_model, error FROM model_log ORDER BY id DESC LIMIT 15").all()).results;
    return reply(req, env, 200, { models, recent, limits: await limits(env), users: (await env.DB.prepare("SELECT count(*) AS n FROM users").first<{ n: number }>())?.n ?? 0 });
  }
  const a = ownerAction.safeParse(await body(req));
  if (!a.success) return fail(req, env, 400, "بيانات غير صالحة: تأكد من الرابط (https) واسم النموذج والمفتاح.");
  const act = a.data;
  const url = "base_url" in act ? act.base_url : undefined;
  if (url !== undefined && url.startsWith("http://") && env.DEV_ALLOW_LOCAL_HTTP !== "1") {
    return fail(req, env, 400, "رابط الخدمة لازم يبدأ بـ https.");
  }
  const find = async (id: number): Promise<StoredModel | null> => (await allModels(env)).find((m) => m.id === id) ?? null;
  try {
    switch (act.action) {
      case "check":
        return reply(req, env, 200, { ok: true });
      case "limits": {
        const put = (k: string, v: number): Stmt =>
          env.DB.prepare("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value").bind(k, String(v));
        const stmts = [put("limit_anon", act.limit_anon), put("limit_user", act.limit_user)];
        for (const t of TIERS) {
          const w = act.weights?.[t];
          if (w !== undefined) stmts.push(put(`weight_${t}`, w));
        }
        await env.DB.batch(stmts);
        return reply(req, env, 200, { ok: true });
      }
      case "add": {
        if (act.kind === "openai" && (act.base_url === "" || act.model === "")) return fail(req, env, 400, "النموذج المتوافق مع OpenAI يحتاج رابط الخدمة واسم النموذج.");
        const base = act.kind === "gemini" && act.base_url === "" ? DEFAULT_GEMINI_BASE : act.base_url.replace(/\/+$/, "");
        const row = await env.DB.prepare("INSERT INTO models (tier, kind, base_url, model, key_ref, key_enc, priority, note) VALUES (?, ?, ?, ?, 'enc', ?, 20, ?) RETURNING id")
          .bind(act.tier, act.kind, base, act.model, await sealKey(env, act.api_key), act.note ?? "").first<{ id: number }>();
        return reply(req, env, 200, { id: row?.id ?? 0 });
      }
      case "update": {
        const m = await find(act.id);
        if (m === null) return fail(req, env, 404, "النموذج غير موجود.");
        await env.DB.prepare(
          "UPDATE models SET tier = ?, base_url = ?, model = ?, enabled = ?, priority = ?, note = ?, key_ref = ?, key_enc = ?, updated_at = datetime('now') WHERE id = ?",
        ).bind(
          act.tier ?? m.tier, act.base_url ?? m.base_url, act.model ?? m.model, act.enabled === undefined ? m.enabled : act.enabled ? 1 : 0,
          act.priority ?? m.priority, act.note ?? m.note, act.api_key === undefined ? m.key_ref : "enc",
          act.api_key === undefined ? m.key_enc : await sealKey(env, act.api_key), m.id,
        ).run();
        return reply(req, env, 200, { ok: true });
      }
      case "delete":
        await env.DB.prepare("DELETE FROM models WHERE id = ?").bind(act.id).run();
        return reply(req, env, 200, { ok: true });
      case "test": {
        const m = await find(act.id);
        return m === null ? fail(req, env, 404, "النموذج غير موجود.") : reply(req, env, 200, await testModel(env, m));
      }
      case "remote_models": {
        const m = await find(act.id);
        if (m === null) return fail(req, env, 404, "النموذج غير موجود.");
        const key = await keyOf(env, m);
        if (key === null) return reply(req, env, 200, { ids: [] });
        const list = m.kind === "gemini" ? await listGeminiModels(m.base_url || DEFAULT_GEMINI_BASE, key) : await listOpenAIModels(m.base_url, key);
        return list.status === 200 ? reply(req, env, 200, { ids: list.names.slice(0, 300) }) : fail(req, env, 502, `رفض المزوّد طلب القائمة (${list.status}).`);
      }
    }
  } catch (e) {
    return fail(req, env, 502, e instanceof Error && e.message === "KEY_SECRET missing" ? "سر التشفير غير مضبوط على الخادم." : "تعذّر تنفيذ الطلب.");
  }
}

const POST_ONLY = new Set(["/api/chat", "/api/ping", "/api/models/check", "/api/pages", "/api/skills/request", "/api/models/gpu_train"]);

export default {
  async fetch(req: Request, raw: Raw): Promise<Response> {
    const env: Env = { ...raw, DB: new Db(raw.STORE) };
    const url = new URL(req.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(req, env) });
    try {
      if (path === "/" || path === "/health") {
        if (url.searchParams.get("deep") !== "1") return reply(req, env, 200, { ok: true, service: "wonba-api" });
        // the database answers and every migration ran (a failed migration would break every request that needs it)
        const done = (await env.DB.prepare("SELECT count(*) AS n FROM app_migrations").first<{ n: number }>())?.n ?? 0;
        return reply(req, env, 200, { ok: true, service: "wonba-api", db: { ok: true, migrations: done }, via_proxy: fromProxy(req, env) });
      }
      if (POST_ONLY.has(path) && req.method !== "POST") return fail(req, env, 405, "طريقة غير مسموحة: هذا العنوان يستقبل POST فقط.");
      if (path === "/api/chat" && req.method === "POST") return await handleChat(req, env);
      if (path === "/api/usage") return reply(req, env, 200, await usage(env, await identify(req, env)));
      if (path === "/api/ping" && req.method === "POST") return await handlePing(req, env);
      if (path === "/api/stats") return await handleStats(req, env);
      if (path === "/api/models/check" && req.method === "POST") return await handleModelsCheck(req, env);
      if (path === "/api/models/lab" && req.method === "GET") { // owner-only model development dashboard (models-lab.ts)
        const out = await modelsLab({ owner: async () => { const c = await identify(req, env); return c.kind === "owner" || (c.kind === "user" && (await ownerAccount(env, c.email))); },
          rows: async () => (await allModels(env)).map((m) => ({ tier: m.tier, kind: m.kind, base_url: m.base_url, model: m.model, enabled: m.enabled, priority: m.priority })), db: env.DB });
        return reply(req, env, out.status, out.body);
      }
      if (path === "/api/levels") {
        // what a customer may pick: the level, whether it is served now and what it costs; never the model
        const live = (await allModels(env)).filter((m) => m.enabled === 1);
        const all = await limits(env);
        return reply(req, env, 200, {
          default: "medium",
          levels: TIERS.map((t) => ({ id: t, available: live.some((m) => m.tier === t), weight: all.weights[t] })),
        });
      }
      if (path === "/api/skills/request" && req.method === "POST") {
        // signed in or not, same as before (see docs/systems/web-skills-bridge.md) — but when the caller IS signed
        // in, requestSkill() remembers the account so a later status poll can notify it (docs/systems/notifications.md)
        const caller = await identify(req, env);
        const out = await requestSkill(await body(req), env, fetch, caller.userId);
        return reply(req, env, out.status, out.body);
      }
      if (path === "/api/skills/status" && req.method === "GET") { const out = await skillStatus(url.searchParams.get("id") || "", env, fetch); return reply(req, env, out.status, out.body); }
      if (path === "/api/skills/list" && req.method === "GET") { const out = await builtinSkills(); return reply(req, env, out.status, out.body); }
      if (path === "/api/models/gpu_train" && req.method === "POST") {
        // owner-only: a real, paid GPU training run (or a free cost estimate with dry_run) — see gpu-train.ts
        const caller = await identify(req, env);
        const owner = caller.kind === "owner" || (caller.kind === "user" && (await ownerAccount(env, caller.email)));
        if (!owner) return fail(req, env, 403, "هذا القسم لمالك WONBA فقط.");
        const out = await requestGpuTraining(await body(req), env, fetch, caller.userId);
        return reply(req, env, out.status, out.body);
      }
      if (path === "/api/models/gpu_train/status" && req.method === "GET") {
        const caller = await identify(req, env);
        const owner = caller.kind === "owner" || (caller.kind === "user" && (await ownerAccount(env, caller.email)));
        if (!owner) return fail(req, env, 403, "هذا القسم لمالك WONBA فقط.");
        const out = await gpuTrainStatus(url.searchParams.get("id") || "", env, fetch);
        return reply(req, env, out.status, out.body);
      }
      if (path === "/api/pages" && req.method === "POST") return await publishPage(req, env);
      if (url.pathname.startsWith("/p/")) return await servePage(env, url.pathname.slice(3));
      if (path.startsWith("/api/auth/")) return await handleAuth(req, env, path);
      if (path === "/api/profile" || path === "/api/conversations" || path.startsWith("/api/conversations/")) {
        return await handleConversations(req, env.DB, path, await identify(req, env), { reply: (s, b) => reply(req, env, s, b), fail: (s, m) => fail(req, env, s, m), body: () => body(req) });
      }
      if (path === "/api/custom_agents/runs" || path.startsWith("/api/custom_agents/runs/")) {
        // /tool and /finish are called by the GitHub Actions runner with no session (authenticated by the run's
        // own token, checked inside handleAgentRuns before caller.kind is ever looked at); every other route here
        // needs the visitor's own session, same as identify() already provides for custom_agents.ts.
        return await handleAgentRuns(req, env.DB, path, await identify(req, env), { reply: (s, b) => reply(req, env, s, b), fail: (s, m) => fail(req, env, s, m), body: () => body(req) }, env);
      }
      if (path === "/api/custom_agents" || path.startsWith("/api/custom_agents/")) {
        return await handleCustomAgents(req, env.DB, path, await identify(req, env), { reply: (s, b) => reply(req, env, s, b), fail: (s, m) => fail(req, env, s, m), body: () => body(req) });
      }
      if (path === "/api/notifications" || path.startsWith("/api/notifications/")) {
        return await handleNotifications(req, env.DB, path, await identify(req, env), { reply: (s, b) => reply(req, env, s, b), fail: (s, m) => fail(req, env, s, m) });
      }
      if (path.startsWith("/api/owner/")) return await handleOwner(req, env, path);
      return fail(req, env, 404, "غير موجود.");
    } catch (e) {
      // the reason goes to the log and, as a short code, to the response header (no secrets: an error class and its first words)
      console.error("server error", e instanceof Error ? e.message : String(e));
      const r = fail(req, env, 500, "خطأ في الخادم. حاول بعد قليل.");
      r.headers.set("x-wonba-error", (e instanceof Error ? `${e.name}: ${e.message}` : String(e)).replace(/[^\x20-\x7e]/gu, "?").slice(0, 180));
      return r;
    }
  },
} satisfies ExportedHandler<Raw>;
