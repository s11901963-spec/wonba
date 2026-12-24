/* NEXORA's AI relay: the one place that holds the AI keys.
   The page sends a request here; the relay asks a model and sends the words back. The keys are secrets of this server:
   they are never sent to a page, never written to a log and never part of an answer. Requests are not stored either,
   only counted, so that one visitor cannot use up the day for everyone. */
import { DurableObject } from "cloudflare:workers";

const OPENAI_FORM = "/chat/completions";
/* In the order they are asked: the quickest first. Only services with a free allowance: a visitor can never spend the owner's
   money. A visitor may name the one to ask first; the others stand in when it does not answer. */
export const ROUTES = [
  { by: "Groq", secret: "GROQ_API_KEY", kind: "openai", base: "https://api.groq.com/openai/v1", models: ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"], patience: 25_000 },
  { by: "Google", secret: "GOOGLE_API_KEY", kind: "gemini", base: "https://generativelanguage.googleapis.com/v1beta", models: ["gemini-flash-lite-latest", "gemini-flash-latest"], patience: 40_000 },
  { by: "Cerebras", secret: "CEREBRAS_API_KEY", kind: "openai", base: "https://api.cerebras.ai/v1", models: ["gpt-oss-120b"], patience: 25_000 },
  { by: "OpenRouter", secret: "OPENROUTER_API_KEY", kind: "openai", base: "https://openrouter.ai/api/v1", models: ["z-ai/glm-5.3:free", "google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"], more: { reasoning: { enabled: false } }, patience: 40_000 },
  { by: "Cloudflare", kind: "workers-ai", models: ["@cf/google/gemma-4-26b-a4b-it", "@cf/zai-org/glm-4.7-flash"], patience: 60_000 },
  { by: "NVIDIA", secret: "NVIDIA_API_KEY", kind: "openai", base: "https://integrate.api.nvidia.com/v1", models: ["nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia/nemotron-3.5-lightning-30b-a3b"], more: { chat_template_kwargs: { enable_thinking: false } }, patience: 50_000 },
];
const LONGEST = 48_000; // characters in, system and schema included
const MOST = 6_000; // tokens out, thinking included
const ALL = 100_000; // ms for the whole answer

const number = (text, otherwise) => (Number(text) > 0 ? Number(text) : otherwise);
const limits = (env) => ({ visitor: number(env.PER_VISITOR, 40), minute: number(env.PER_MINUTE, 8), day: number(env.PER_DAY, 700), neurons: number(env.NEURONS, 5000) });
const today = (now = Date.now()) => new Date(now).toISOString().slice(0, 10);
const midnight = () => new Date(Date.parse(`${today()}T00:00:00Z`) + 86_400_000).toISOString();
const resting = new Map(); // a model that just refused is left alone for a while (kept in this instance only)

/** Counts requests for today. An address is only kept as a fingerprint that nobody can turn back, and only until midnight UTC. */
export class Meter extends DurableObject {
  constructor(state, env) {
    super(state, env);
    this.sql = state.storage.sql;
    this.sql.exec("CREATE TABLE IF NOT EXISTS used (day TEXT, who TEXT, n REAL, PRIMARY KEY (day, who)); CREATE TABLE IF NOT EXISTS kept (name TEXT PRIMARY KEY, value TEXT)");
  }
  kept(name) { return this.sql.exec("SELECT value FROM kept WHERE name = ?", name).toArray()[0]?.value; }
  keep(name, value) { this.sql.exec("INSERT INTO kept VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", name, String(value)); }
  count(day, who) { return this.sql.exec("SELECT n FROM used WHERE day = ? AND who = ?", day, who).toArray()[0]?.n ?? 0; }
  add(day, who, n) { this.sql.exec("INSERT INTO used VALUES (?, ?, ?) ON CONFLICT (day, who) DO UPDATE SET n = MAX(0, n + excluded.n)", day, who, n); }
  async mark(day, address) {
    if (this.kept("day") !== day) { // a new day: forget yesterday, and the secret that made its fingerprints
      this.sql.exec("DELETE FROM used WHERE day <> ?", day); this.keep("day", day); this.keep("salt", crypto.randomUUID() + crypto.randomUUID());
    }
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${this.kept("salt")}:${address}`));
    return [...new Uint8Array(bytes)].slice(0, 12).map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  async look(address) {
    const most = limits(this.env), day = today(), who = await this.mark(day, address);
    return { left: Math.max(0, Math.min(most.visitor - this.count(day, who), most.day - this.count(day, "all"))), model: this.kept("model") ?? null, by: this.kept("by") ?? null, neurons: this.count(day, "neurons") };
  }
  async take(address) {
    const most = limits(this.env), day = today(), who = await this.mark(day, address), minute = `${who}:${Math.floor(Date.now() / 60_000)}`;
    if (this.count(day, who) >= most.visitor) return { why: "visitor_limit" };
    if (this.count(day, "all") >= most.day) return { why: "day_limit" };
    if (this.count(day, minute) >= most.minute) return { why: "too_fast" };
    for (const name of [who, "all", minute]) this.add(day, name, 1);
    return { left: Math.min(most.visitor - this.count(day, who), most.day - this.count(day, "all")), neurons: this.count(day, "neurons") };
  }
  async done(address, how) { // how it went: a request that no model answered is not counted against the visitor
    const day = today();
    if (how.answered) { this.keep("model", how.model); this.keep("by", how.by); if (how.neurons) this.add(day, "neurons", how.neurons); }
    else for (const name of [await this.mark(day, address), "all"]) this.add(day, name, -1);
  }
}

class Refused extends Error { constructor(status, wait = 0) { super(`HTTP ${status}`); this.status = status; this.wait = wait; } }

const post = async (address, headers, body, patience) => {
  const answer = await fetch(address, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body), signal: AbortSignal.timeout(patience) });
  if (!answer.ok) { await answer.body?.cancel(); throw new Refused(answer.status, Number(answer.headers.get("retry-after")) || 0); }
  return answer.json();
};

/** The words as they came, if there is one JSON object in them that has every field the schema asks for. */
export function readable(text, schema) {
  let words = String(text ?? "").replace(/<think>[\s\S]*?<\/think>/g, "").trim();
  if (!schema) return words || null;
  const from = words.indexOf("{"), to = words.lastIndexOf("}");
  if (from < 0 || to < from) return null;
  words = words.slice(from, to + 1);
  try { const value = JSON.parse(words); return (schema.required ?? []).every((k) => k in value) ? words : null; } catch { return null; }
}

const shown = (schema) => (schema ? `\n\nAnswer with one JSON object that follows this schema, and nothing else:\n${JSON.stringify(schema)}` : "");

async function gemini(route, model, key, ask, patience) {
  const plain = ask.schema ? { responseMimeType: "application/json", responseJsonSchema: ask.schema } : {};
  const forms = [{ ...plain, thinkingConfig: { thinkingLevel: "low" } }, plain, ...(ask.schema ? [{ responseFormat: { text: { mimeType: "application/json", schema: ask.schema } } }] : [])];
  let refusal;
  for (const form of forms) {
    try {
      const said = await post(`${route.base}/models/${model}:generateContent`, { "x-goog-api-key": key },
        { systemInstruction: { parts: [{ text: ask.system }] }, contents: [{ role: "user", parts: [{ text: ask.prompt }] }], generationConfig: { ...form, maxOutputTokens: ask.tokens } }, patience);
      const first = said.candidates?.[0];
      return { text: (first?.content?.parts ?? []).filter((p) => !p.thought).map((p) => p.text ?? "").join(""), model: said.modelVersion ?? model };
    } catch (e) { if (!(e instanceof Refused) || e.status !== 400) throw e; refusal = e; }
  }
  throw refusal;
}

async function openai(route, model, key, ask, patience) {
  const strict = ask.schema && { type: "json_schema", json_schema: { name: "answer", strict: true, schema: ask.schema } };
  const forms = ask.schema ? [[strict, ""], [{ type: "json_object" }, shown(ask.schema)], [null, shown(ask.schema)]] : [[null, ""]];
  let refusal;
  for (const [form, more] of forms) {
    try {
      const said = await post(route.base + OPENAI_FORM, { authorization: `Bearer ${key}` },
        { model, max_tokens: ask.tokens, messages: [{ role: "system", content: ask.system + more }, { role: "user", content: ask.prompt }], ...(form ? { response_format: form } : {}), ...(route.more ?? {}) }, patience);
      return { text: said.choices?.[0]?.message?.content ?? "", model };
    } catch (e) { if (!(e instanceof Refused) || ![400, 422].includes(e.status)) throw e; refusal = e; }
  }
  throw refusal;
}

/* Cloudflare counts its free allowance in neurons. These are its published prices for a million tokens in and out. */
const NEURONS = { "@cf/google/gemma-4-26b-a4b-it": [9_091, 27_273], "@cf/zai-org/glm-4.7-flash": [5_500, 36_400] };
async function workersAI(env, model, ask, patience) {
  const messages = [{ role: "system", content: ask.system + shown(ask.schema) }, { role: "user", content: ask.prompt }];
  const said = await Promise.race([env.AI.run(model, { messages, max_tokens: ask.tokens, temperature: 0.4, chat_template_kwargs: { enable_thinking: false } }), new Promise((_, no) => setTimeout(() => no(new Error("too slow")), patience))]);
  const text = typeof said?.response === "string" ? said.response : said?.response ? JSON.stringify(said.response) : (said?.choices?.[0]?.message?.content ?? "");
  const [dear, dearer] = NEURONS[model] ?? [30_000, 60_000], used = said?.usage ?? {};
  const read = used.prompt_tokens ?? JSON.stringify(messages).length / 3, wrote = used.completion_tokens ?? text.length / 3;
  return { text, model: model.split("/").at(-1), neurons: (read * dear + wrote * dearer) / 1e6 };
}

/** The services that can be asked now: those with a key here, and Cloudflare's own model while its free allowance lasts. */
const open = (env, spent) => ROUTES.filter((r) => (r.kind === "workers-ai" ? env.AI && spent < limits(env).neurons : env[r.secret]));

/** Ask one model after another until one gives a usable answer. */
export async function think(env, ask, spent) {
  const until = Date.now() + ALL, tried = [];
  for (const route of open(env, spent).sort((a, b) => (b.by === ask.by) - (a.by === ask.by))) {
    const key = route.secret && env[route.secret];
    for (const model of route.models) {
      const name = `${route.by} ${model}`, left = until - Date.now();
      if ((resting.get(name) ?? 0) > Date.now()) continue;
      if (left < 4_000) return { tried };
      const patience = Math.min(left, route.patience);
      try {
        const said = route.kind === "gemini" ? await gemini(route, model, key, ask, patience) : route.kind === "openai" ? await openai(route, model, key, ask, patience) : await workersAI(env, model, ask, patience);
        const text = readable(said.text, ask.schema);
        if (text) return { text, model: said.model, by: route.by, neurons: said.neurons ?? 0, tried };
        tried.push(`${name}: not usable`); spent += said.neurons ?? 0;
      } catch (e) {
        const status = e instanceof Refused ? e.status : 0;
        tried.push(`${name}: ${status || "no answer"}`);
        resting.set(name, Date.now() + ([401, 403, 404, 410].includes(status) ? 3_600_000 : status === 429 ? Math.min(600, Math.max(20, e.wait)) * 1000 : 30_000));
        if ([401, 403].includes(status)) break; // the key itself is refused: its other models would be too
      }
    }
  }
  return { tried };
}

/** What a page may ask: words for a model, and the form of the answer. Everything else is refused. */
function wanted(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;
  const { system = "", prompt, schema = null, tokens = 3000, by = "" } = body;
  if (typeof system !== "string" || typeof prompt !== "string" || !prompt.trim() || (schema !== null && (typeof schema !== "object" || Array.isArray(schema)))) return null;
  return { system, prompt, schema, by, tokens: Math.round(Math.min(MOST, Math.max(200, Number(tokens) || 3000))) };
}

export default {
  async fetch(request, env) {
    const from = request.headers.get("origin") ?? "", home = (env.PAGES ?? "").split(",").map((x) => x.trim()).filter(Boolean), { pathname } = new URL(request.url);
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff", vary: "Origin", ...(home.includes(from) ? { "access-control-allow-origin": from } : {}) };
    const reply = (value, status = 200) => Response.json(value, { status, headers });
    if (request.method === "OPTIONS") return new Response(null, { status: home.includes(from) ? 204 : 403, headers: { ...headers, "access-control-allow-methods": "GET, POST", "access-control-allow-headers": "content-type", "access-control-max-age": "86400" } });
    const meter = env.METER.get(env.METER.idFromName("all")), address = request.headers.get("cf-connecting-ip") ?? "unknown";
    if (request.method === "GET" && pathname === "/") {
      const seen = await meter.look(address), ready = open(env, seen.neurons), known = ready.some((r) => r.by === seen.by);
      return reply({ service: "nexora-ai", ready: ready.length > 0, model: known ? seen.model : (ready[0]?.models[0] ?? null), by: known ? seen.by : (ready[0]?.by ?? null),
        choices: ready.map((r) => ({ by: r.by, model: r.models[0] })), left: seen.left, renews: midnight() });
    }
    if (request.method !== "POST" || pathname !== "/think") return reply({ error: "not_found" }, 404);
    if (!home.includes(from)) return reply({ error: "not_here" }, 403);
    const raw = await request.text();
    if (raw.length > LONGEST) return reply({ error: "too_long" }, 413);
    let ask = null;
    try { ask = wanted(JSON.parse(raw)); } catch { /* answered below */ }
    if (!ask) return reply({ error: "not_understood" }, 400);
    const pass = await meter.take(address);
    if (pass.why) return reply({ error: pass.why, renews: midnight() }, 429);
    const said = await think(env, ask, pass.neurons);
    await meter.done(address, { answered: !!said.text, model: said.model, by: said.by, neurons: said.neurons });
    return said.text ? reply({ text: said.text, model: said.model, by: said.by, left: pass.left, tried: said.tried }) : reply({ error: "busy", tried: said.tried }, 503);
  },
};
