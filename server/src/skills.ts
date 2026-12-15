// A light bridge from the public web chat to the real skill-acquisition engine (wonba/skills/*), which needs a real
// git checkout, Python and a writable disk — things this Worker cannot do (see docs/systems/web-skills-bridge.md).
// requestSkill() only hands the request to GitHub Actions (repository_dispatch, event_type "skill-acquire", handled
// by .github/workflows/skill-acquire.yml) and answers at once with a request id; the engine itself runs there and
// takes minutes, not seconds. skillStatus() reads back the one JSON file that run writes to the "shots" branch
// (skills/requests/<id>.json) once it finishes. Neither function stores or returns the GH_DISPATCH_TOKEN secret.
import type { Env } from "./index";
import { recordRequestOwner, notifyOwner } from "./notifications";

export const SKILLS_REPO = "s11901963-spec/wonba";    // this repository (owner/name); not a secret
const DISPATCH_EVENT = "skill-acquire";
const ID_RX = /^[A-Za-z0-9_-]{1,120}$/;

function randomId(): string {
  const b = crypto.getRandomValues(new Uint8Array(9));
  let s = "";
  for (const x of b) s += x.toString(36).padStart(2, "0");
  return "req-" + s.slice(0, 16);
}

export async function requestSkill(
  raw: unknown, env: Env, fetchImpl: typeof fetch = fetch, userId: number | null = null,
): Promise<{ status: number; body: unknown }> {
  const text = (raw && typeof raw === "object" && raw !== null && "request" in raw ? String((raw as { request: unknown }).request ?? "") : "").trim();
  if (!text) return { status: 400, body: { error: { message: "اكتب وصف المهارة أو الحاجة المطلوبة." } } };
  if (text.length > 2000) return { status: 400, body: { error: { message: "الوصف طويل جداً (٢٠٠٠ حرف كحد أقصى)." } } };
  const token = env.GH_DISPATCH_TOKEN;
  if (!token) {
    return { status: 503, body: { error: { message: "طلب المهارات غير مفعّل على الخادم بعد: على صاحب المشروع إضافة GH_DISPATCH_TOKEN كسر (secret) على Cloudflare Workers أولاً." } } };
  }
  const id = randomId();
  let r: Response;
  try {
    r = await fetchImpl(`https://api.github.com/repos/${SKILLS_REPO}/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "wonba-skills-bridge" },
      body: JSON.stringify({ event_type: DISPATCH_EVENT, client_payload: { request: text, request_id: id } }),
    });
  } catch {
    return { status: 502, body: { error: { message: "تعذّر الوصول إلى GitHub Actions." } } };
  }
  if (!r.ok) {
    const detail = (await r.text().catch(() => "")).slice(0, 300);
    return { status: 502, body: { error: { message: "رفض GitHub Actions تشغيل محرك المهارات.", status: r.status, detail } } };
  }
  // remembered only when the caller was signed in, so a later status poll can notify the right account — see
  // docs/systems/notifications.md section 1 (no session is required to request a skill, same as before this)
  if (userId !== null) await recordRequestOwner(env.DB, "skill_request", id, userId);
  return { status: 200, body: {
    ok: true, request_id: id, status: "queued",
    note: "بدأ تشغيل حقيقي على GitHub Actions (محرك المهارات الفعلي: بحث، فحص ترخيص، تحميل، تحييد، اختبار، تسجيل). يستغرق عادة بضع دقائق، لا ثوانٍ. تابع النتيجة من GET /api/skills/status?id=" + id,
  } };
}

// The real, currently-shipping skill folders (wonba/skills/builtin/<name>/, see docs/systems/skills.md), read live
// from GitHub's Contents API for `main` — never a simulated or hand-written list. This is a plain HTTPS GET, which
// the Worker can do directly (unlike running the skill-acquisition engine itself, see requestSkill above).
const BUILTIN_PATH = "wonba/skills/builtin";
let builtinCache: { at: number; names: string[] } | null = null;
const BUILTIN_TTL_MS = 300_000;

export async function builtinSkills(fetchImpl: typeof fetch = fetch): Promise<{ status: number; body: unknown }> {
  if (builtinCache !== null && Date.now() - builtinCache.at < BUILTIN_TTL_MS) {
    return { status: 200, body: { ok: true, skills: builtinCache.names, source: "cached" } };
  }
  let r: Response;
  try {
    r = await fetchImpl(`https://api.github.com/repos/${SKILLS_REPO}/contents/${BUILTIN_PATH}?ref=main`, {
      headers: { Accept: "application/vnd.github+json", "User-Agent": "wonba-skills-bridge" },
    });
  } catch {
    return { status: 502, body: { error: { message: "تعذّر الوصول إلى GitHub لقراءة قائمة المهارات الحقيقية." } } };
  }
  if (!r.ok) {
    return { status: 502, body: { error: { message: "تعذّر قراءة قائمة المهارات من GitHub.", status: r.status } } };
  }
  let entries: unknown;
  try {
    entries = await r.json();
  } catch {
    return { status: 502, body: { error: { message: "رد غير صالح من GitHub." } } };
  }
  const names = Array.isArray(entries)
    ? entries.filter((e): e is { type: string; name: string } => typeof e === "object" && e !== null && (e as { type?: unknown }).type === "dir")
        .map((e) => e.name).sort()
    : [];
  builtinCache = { at: Date.now(), names };
  return { status: 200, body: { ok: true, skills: names, source: "github:main" } };
}

export async function skillStatus(id: string, env?: Env, fetchImpl: typeof fetch = fetch): Promise<{ status: number; body: unknown }> {
  if (!ID_RX.test(id || "")) return { status: 400, body: { error: { message: "معرّف طلب غير صالح." } } };
  const url = `https://raw.githubusercontent.com/${SKILLS_REPO}/shots/skills/requests/${id}.json`;
  let r: Response;
  try {
    r = await fetchImpl(url, { headers: { "User-Agent": "wonba-skills-bridge" } });
  } catch {
    return { status: 502, body: { error: { message: "تعذّر الوصول إلى GitHub." } } };
  }
  if (r.status === 404) {
    return { status: 200, body: { ok: true, request_id: id, status: "pending", note: "لا تزال الخطوة تعمل على GitHub Actions، أو لم يُطلق أي عمل بهذا المعرّف." } };
  }
  if (!r.ok) return { status: 502, body: { error: { message: "تعذّر قراءة حالة الطلب.", status: r.status } } };
  let parsed: unknown;
  try {
    parsed = JSON.parse(await r.text());
  } catch {
    return { status: 502, body: { error: { message: "ملف حالة غير صالح." } } };
  }
  // this file is only ever written once, at the very end of the run (see scripts/skill_acquire_ci.py) — so the
  // first time it is successfully read IS the real completion signal; notify (at most once per request id).
  if (env !== undefined) {
    const status = (parsed && typeof parsed === "object" ? (parsed as { status?: unknown }).status : "") ?? "";
    const ok = (parsed && typeof parsed === "object" ? (parsed as { ok?: unknown }).ok : false) === true;
    const title = ok ? "اكتمل طلب مهارة جديدة" : "انتهى طلب مهارة بلا نتيجة";
    await notifyOwner(env.DB, env, fetchImpl, "skill_request", id, title, `طلب المهارة (${id}): ${String(status)}`);
  }
  return { status: 200, body: parsed };
}
