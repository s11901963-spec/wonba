// Owner-only data for the model development dashboard (System 3.7) and model monitoring (System 5).
// - inventory: every level model this server uses (real model ids, so owner only), the free backup models, and the
//   facts of each family (open weights or API only, license, architecture, whether WONBA can train it)
// - inference: answers, failures and busy answers per level today and over 7 days, from model_log
// - registry, monitor, lab, levels: what the CI workflows record on the repository's "shots" branch
//   (models/registry.json, models/monitor.json, shots/evolution-latest.json, levels-history.json), read from GitHub
//   and kept for 5 minutes. A file that cannot be read is reported with the reason; nothing is filled in.
// - kinds: the records sorted into five kinds that are never mixed: weight training, adapter training, memory
//   improvement, skill acquisition, prompt optimization (plus switching to another existing model, which trains nothing).
import { AI_MODELS } from "./fallback";
import { FAMILIES, type Family } from "./model-facts";

const RAW = "https://raw.githubusercontent.com/s11901963-spec/wonba/shots/";
const FILES = { registry: "models/registry.json", monitor: "models/monitor.json", lab: "shots/evolution-latest.json",
  labRegistry: "shots/evolution-lab/registry.json", levels: "levels-history.json" } as const;
type FileName = keyof typeof FILES;
const TTL_MS = 300_000;
const cache = new Map<string, { at: number; value: ShotsFile }>();

export interface LevelRow { readonly tier: string; readonly kind: string; readonly base_url: string; readonly model: string; readonly enabled: number; readonly priority: number }
interface Stmt { bind(...args: Array<string | number>): Stmt; all<T>(): Promise<{ results: T[] }> }
export interface LabDb { prepare(sql: string): Stmt }
export interface LabDeps { owner: () => Promise<boolean>; rows: () => Promise<ReadonlyArray<LevelRow>>; db: LabDb; fetcher?: typeof fetch }
interface ShotsFile { ok: boolean; data: unknown; error: string; read_at: string; source: string }
type Rec = Record<string, unknown>;

const isRec = (v: unknown): v is Rec => typeof v === "object" && v !== null && !Array.isArray(v);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string => (typeof v === "string" ? v : "");

export function factsFor(model: string): Omit<Family, "match"> {
  for (const f of FAMILIES) {
    if (new RegExp(f.match, "i").test(model)) {
      const { match: _m, ...rest } = f;
      return rest;
    }
  }
  return { family: "unknown", provider: "unknown", open_weight: null, license: "unknown", architecture: "unknown", context: "unknown",
    training: "none", why: "nothing is known about this model here, so it is not trained" };
}

export function billions(name: string): number {
  const m = /(\d+(?:\.\d+)?)\s*b(?![a-z])/iu.exec(name.split("/").pop() ?? "");
  return m?.[1] !== undefined ? Number(m[1]) : 0;
}

function entry(model: string, role: string, where: string, extra: Rec): Rec {
  let f = factsFor(model);
  const p = billions(model);
  if (f.training === "lora" && p > 2) f = { ...f, training: "not-here", why: `open weights, but ${p}B parameters do not fit LoRA on the free 16 GB runners` };
  return { id: model, role, where, params_b: p || null, ...f, trainable_here: f.training === "lora", ...extra };
}

export function inventory(rows: ReadonlyArray<LevelRow>): Rec[] {
  const out = rows.map((r) => {
    const host = r.base_url.replace(/^https?:\/\/([^/]+).*$/u, "$1") || (r.kind === "gemini" ? "Google" : "");
    return entry(r.model || "(chosen automatically)", `level ${r.tier} (priority ${r.priority})`, `remote API (${host})`,
      { level: r.tier, enabled: r.enabled === 1, version: r.model || "chosen automatically" });
  });
  for (const m of AI_MODELS) out.push(entry(m.id, "last-resort backup (free daily allocation)", "remote (Cloudflare Workers AI)", { level: "backup", enabled: true, version: m.id }));
  return out;
}

async function shots(name: FileName, fetcher: typeof fetch): Promise<ShotsFile> {
  const hit = cache.get(name);
  if (hit !== undefined && Date.now() - hit.at < TTL_MS) return hit.value;
  const source = RAW + FILES[name];
  let value: ShotsFile;
  try {
    const r = await fetcher(source, { headers: { "user-agent": "wonba-server" }, signal: AbortSignal.timeout(10_000) });
    value = r.ok ? { ok: true, data: await r.json(), error: "", read_at: new Date().toISOString(), source }
      : { ok: false, data: null, error: r.status === 404 ? "not recorded yet" : `HTTP ${r.status}`, read_at: new Date().toISOString(), source };
  } catch (e) {
    value = { ok: false, data: null, error: String(e instanceof Error ? e.message : e).slice(0, 160), read_at: new Date().toISOString(), source };
  }
  cache.set(name, { at: Date.now(), value });
  return value;
}

// Lab experiments are sorted by what they change: instructions or examples in the prompt -> prompt optimization,
// memory retrieval or knowledge -> memory improvement, another existing model -> routing (no training at all).
function labKind(candidate: Rec, base: Rec): "prompt" | "memory" | "routing" {
  if (str(candidate["kind"]) === "model") return "routing";
  if (str(candidate["kind"]) === "knowledge") return "memory";
  const c = isRec(candidate["config"]) ? candidate["config"] : {};
  const b = isRec(base["config"]) ? base["config"] : {};
  if (c["memory_k"] !== undefined && c["memory_k"] !== b["memory_k"]) return "memory";
  return "prompt";
}

export function kinds(registry: unknown, lab: unknown, labRegistry: unknown = null): Rec {
  const versions = isRec(registry) ? arr(registry["versions"]).filter(isRec) : [];
  const out: Record<string, Rec[]> = { weight_training: [], adapter_training: [], memory_improvement: [], skill_acquisition: [], prompt_optimization: [], model_routing: [] };
  for (const v of versions) (str(v["kind"]) === "weights" ? out["weight_training"] : out["adapter_training"])?.push(v);
  if (isRec(lab)) {
    const cands = new Map(arr(lab["candidates"]).filter(isRec).map((c) => [str(c["id"]), c] as const));
    const labVersions = isRec(labRegistry) && isRec(labRegistry["versions"]) ? labRegistry["versions"] : {};
    for (const e of arr(lab["experiments"]).filter(isRec)) {
      const c = cands.get(str(e["candidate"])) ?? { kind: e["kind"] };
      const full = isRec(labVersions[str(e["candidate"])]) ? (labVersions[str(e["candidate"])] as Rec) : c;
      const base = isRec(labVersions["v1"]) ? (labVersions["v1"] as Rec) : {};
      const k = labKind({ ...c, ...full }, base);
      const rec: Rec = { id: e["candidate"], note: e["note"], verdict: e["verdict"], delta: e["delta"], p: e["p"], wins: e["wins"],
        losses: e["losses"], regressions: e["regressions"], day: lab["day"], level: lab["level"], suites: e["suites"] };
      out[k === "prompt" ? "prompt_optimization" : k === "memory" ? "memory_improvement" : "model_routing"]?.push(rec);
    }
  }
  return out;
}

async function inference(db: LabDb): Promise<Rec> {
  const since = (ms: number): string => new Date(Date.now() - ms).toISOString().replace("T", " ").slice(0, 19);
  const q = (from: string) => db.prepare("SELECT tier, count(*) AS n, sum(ok) AS ok, sum(CASE WHEN ok = 0 AND status <> 429 THEN 1 ELSE 0 END) AS failed, " +
    "sum(CASE WHEN status = 429 THEN 1 ELSE 0 END) AS busy, CAST(avg(ms) AS INTEGER) AS avg_ms FROM model_log WHERE created_at >= ? GROUP BY tier").bind(from)
    .all<{ tier: string; n: number; ok: number; failed: number; busy: number; avg_ms: number }>();
  const [day, week] = await Promise.all([q(`${new Date().toISOString().slice(0, 10)} 00:00:00`), q(since(7 * 86_400_000))]);
  return { today: day.results, last_7_days: week.results };
}

export async function modelsLab(deps: LabDeps): Promise<{ status: number; body: Rec }> {
  if (!(await deps.owner())) return { status: 403, body: { error: { message: "هذا القسم لمالك WONBA فقط." } } };
  const fetcher = deps.fetcher ?? fetch;
  const [rows, inf, registry, monitor, lab, levels, labReg] = await Promise.all([
    deps.rows(), inference(deps.db), shots("registry", fetcher), shots("monitor", fetcher), shots("lab", fetcher), shots("levels", fetcher),
    shots("labRegistry", fetcher)]);
  const reg = registry.ok && isRec(registry.data) ? registry.data : null;
  const levelDays = Array.isArray(levels.data) ? levels.data.slice(-7) : [];
  const active = rows.filter((r) => r.enabled === 1).sort((a, b) => b.priority - a.priority);
  return {
    status: 200,
    body: {
      generated_at: new Date().toISOString(),
      active: Object.fromEntries(["max", "strong", "medium", "light", "fast"].map((t) => [t, active.find((r) => r.tier === t)?.model ?? null])),
      inventory: inventory(rows),
      registry: reg, registry_source: { ok: registry.ok, error: registry.error, read_at: registry.read_at, source: registry.source },
      monitor: monitor.ok ? monitor.data : null, monitor_source: { ok: monitor.ok, error: monitor.error, source: monitor.source },
      lab: lab.ok ? lab.data : null, levels: levelDays, inference: inf,
      kinds: kinds(reg, lab.ok ? lab.data : null, labReg.ok ? labReg.data : null),
    },
  };
}
