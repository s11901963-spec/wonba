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
  { by: "OpenRouter", secret: "OPENROUTER_API_KEY", kind: "openai", base: "https://openrouter.ai/api/v1", models: ["nvidia/nemotron-3.5-super-vl:free"], more: { reasoning: { enabled: false } }, patience: 30_000 },
  { by: "NVIDIA", secret: "NVIDIA_API_KEY", kind: "openai", base: "https://integrate.api.nvidia.com/v1", models: ["nvidia/nemotron-3.5-super-vl-120b-a12b"], more: { chat_template_kwargs: { enable_thinking: false } }, patience: 45_000 },
  { by: "Cloudflare", kind: "workers-ai", models: ["@cf/google/gemma-4-26b-a4b-it", "@cf/zai-org/glm-4.7-flash"], patience: 60_000 },
];
/* In a conversation, the ones that speak Arabic most naturally come first. Compared with real questions on 24 December 2026. */
const TALKERS = [["Google", ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]], ["Groq", ["openai/gpt-oss-120b"]], ["NVIDIA"], ["OpenRouter"], ["Cloudflare"]];
const FIRST_WORD = 14_000; // ms a service gets to begin; after that the next one is asked
const QUIET = 25_000; // ms it may fall silent in the middle
/* The ones that can look at a picture, the best at naming things and their parts first. Compared on real photos on 24 December
   2026: the first names the thing and marks its parts in about 4 s; the third reads more of the lettering but takes 20 s. */
const SEERS = [["Google", ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]], ["NVIDIA"], ["OpenRouter"], ["Cloudflare", ["@cf/google/gemma-4-26b-a4b-it"]]];
const LONGEST = 48_000; // characters in, system and schema included
const LARGEST = 1_700_000; // the same with a picture
const MOST = 6_000; // tokens out, thinking included
const ALL = 100_000; // ms for the whole answer

const number = (text, otherwise) => (Number(text) > 0 ? Number(text) : otherwise);
const limits = (env) => ({ visitor: number(env.PER_VISITOR, 120), minute: number(env.PER_MINUTE, 14), day: number(env.PER_DAY, 1100), neurons: number(env.NEURONS, 5000) });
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
        { systemInstruction: { parts: [{ text: ask.system }] }, contents: [{ role: "user", parts: [...(ask.image ? [{ inlineData: { mimeType: ask.image.slice(5, ask.image.indexOf(";")), data: ask.image.slice(ask.image.indexOf(",") + 1) } }] : []), { text: ask.prompt }] }], generationConfig: { ...form, maxOutputTokens: ask.tokens } }, patience);
      const first = said.candidates?.[0];
      return { text: (first?.content?.parts ?? []).filter((p) => !p.thought).map((p) => p.text ?? "").join(""), model: said.modelVersion ?? model };
    } catch (e) { if (!(e instanceof Refused) || e.status !== 400) throw e; refusal = e; }
  }
  throw refusal;
}

/** What a person asks, with the picture if there is one. */
const shownTo = (ask) => (ask.image ? [{ type: "image_url", image_url: { url: ask.image } }, { type: "text", text: ask.prompt }] : ask.prompt);

async function openai(route, model, key, ask, patience) {
  const strict = ask.schema && { type: "json_schema", json_schema: { name: "answer", strict: true, schema: ask.schema } };
  const forms = ask.schema ? [[strict, ""], [{ type: "json_object" }, shown(ask.schema)], [null, shown(ask.schema)]] : [[null, ""]];
  let refusal;
  for (const [form, more] of forms) {
    try {
      const said = await post(route.base + OPENAI_FORM, { authorization: `Bearer ${key}` },
        { model, max_tokens: ask.tokens, messages: [{ role: "system", content: ask.system + more }, { role: "user", content: shownTo(ask) }], ...(form ? { response_format: form } : {}), ...(route.more ?? {}) }, patience);
      return { text: said.choices?.[0]?.message?.content ?? "", model };
    } catch (e) { if (!(e instanceof Refused) || ![400, 422].includes(e.status)) throw e; refusal = e; }
  }
  throw refusal;
}

/* Cloudflare counts its free allowance in neurons. These are its published prices for a million tokens in and out. */
const NEURONS = { "@cf/google/gemma-4-26b-a4b-it": [9_091, 27_273], "@cf/zai-org/glm-4.7-flash": [5_500, 36_400] };
async function workersAI(env, model, ask, patience) {
  const messages = [{ role: "system", content: ask.system + shown(ask.schema) }, { role: "user", content: shownTo(ask) }];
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
  const until = Date.now() + ALL, tried = [], ready = open(env, spent);
  const able = ask.image ? SEERS.flatMap(([by, only]) => ready.filter((r) => r.by === by).map((r) => ({ ...r, models: only ?? r.models }))) : ready;
  for (const route of able.sort((a, b) => (b.by === ask.by) - (a.by === ask.by))) {
    const key = route.secret && env[route.secret];
    for (const model of route.models) {
      const name = `${route.by} ${model}`, left = until - Date.now();
      if ((resting.get(name) ?? 0) > Date.now()) continue;
      if (left < 4_000) return { tried };
      const patience = Math.min(left, ask.image && /lite/.test(model) ? 22_000 : route.patience);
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

/* --- Conversation: the words are passed on as they are written ------------------------------------------------ */

/** Every "data:" line of a stream, read as JSON. */
async function* events(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader(); let rest = "";
  try {
    for (let over = false; !over; ) {
      const { done, value } = await reader.read(); over = done;
      const lines = (rest + (done ? "\n" : value)).split("\n"); rest = lines.pop();
      for (const line of lines) if (line.startsWith("data:") && line.includes("{")) { try { yield JSON.parse(line.slice(5)); } catch { /* half a line, or not for us */ } }
    }
  } finally { reader.cancel().catch(() => {}); }
}

const opened = async (address, headers, body, signal) => {
  const answer = await fetch(address, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body), signal });
  if (!answer.ok) { await answer.body?.cancel(); throw new Refused(answer.status, Number(answer.headers.get("retry-after")) || 0); }
  return answer.body;
};

/** Services say why they stopped. Anything but having finished means that the message broke off. */
const whole = (why) => { if (why && !/^(stop|end_turn|eos)$/i.test(why)) throw new Error(`stopped: ${why}`); };

/** The words one model says next in a conversation, piece by piece. */
async function* spoken(env, route, model, key, ask, signal) {
  if (route.kind === "gemini") {
    const contents = ask.messages.map((m) => ({ role: m.role === "assistant" ? "model" : "user", parts: [{ text: m.content }] }));
    let why = "";
    for await (const said of events(await opened(`${route.base}/models/${model}:streamGenerateContent?alt=sse`, { "x-goog-api-key": key }, { systemInstruction: { parts: [{ text: ask.system }] }, contents, generationConfig: { maxOutputTokens: ask.tokens, temperature: 0.7 } }, signal))) {
      why = said.candidates?.[0]?.finishReason ?? why;
      yield (said.candidates?.[0]?.content?.parts ?? []).filter((p) => !p.thought).map((p) => p.text ?? "").join("");
    }
    return whole(why);
  }
  const messages = [{ role: "system", content: ask.system }, ...ask.messages];
  const quick = /gpt-oss/.test(model) ? { reasoning_effort: "low" } : {};
  const body = route.kind === "workers-ai" ? await env.AI.run(model, { messages, max_tokens: ask.tokens, temperature: 0.6, stream: true, chat_template_kwargs: { enable_thinking: false } })
    : await opened(route.base + OPENAI_FORM, { authorization: `Bearer ${key}` }, { model, max_tokens: ask.tokens, temperature: 0.7, stream: true, messages, ...quick, ...(route.more ?? {}) }, signal);
  let why = "";
  for await (const said of events(body)) { why = said.choices?.[0]?.finish_reason ?? why; yield said.choices?.[0]?.delta?.content ?? (typeof said.response === "string" ? said.response : ""); }
  whole(why);
}

/** Who would be asked first in a conversation now, and which model of each service talks. */
const talkers = (ready) => TALKERS.flatMap(([by, only]) => { const route = ready.find((r) => r.by === by); return route ? [{ by, model: (only ?? route.models).find((m) => (resting.get(`${by} ${m}`) ?? 0) <= Date.now()) ?? (only ?? route.models)[0] }] : []; });

/** Ask one after another until one begins to speak. Whoever begins is allowed to finish. */
export async function converse(env, ask, spent) {
  const tried = [], ready = open(env, spent), order = [...TALKERS].sort((a, b) => (b[0] === ask.by) - (a[0] === ask.by));
  for (const [by, only] of order) {
    const route = ready.find((r) => r.by === by); if (!route) continue;
    for (const model of only ?? route.models) {
      const name = `${by} ${model}`; if ((resting.get(name) ?? 0) > Date.now()) continue;
      const stop = new AbortController(), late = setTimeout(() => stop.abort(new Error("too slow")), FIRST_WORD);
      try {
        const words = spoken(env, route, model, route.secret && env[route.secret], ask, stop.signal);
        let first = ""; // the first words prove that it answers; an empty answer is not one
        while (!first.trim()) { const { done, value } = await Promise.race([words.next(), new Promise((_, no) => stop.signal.addEventListener("abort", () => no(new Error("too slow"))))]); if (done) throw new Error("nothing said"); first += value; }
        clearTimeout(late); return { by, model, first, words, stop, tried };
      } catch (e) {
        clearTimeout(late); stop.abort();
        const status = e instanceof Refused ? e.status : 0; tried.push(`${name}: ${status || "no answer"}`);
        resting.set(name, Date.now() + ([401, 403, 404, 410].includes(status) ? 3_600_000 : status === 429 ? Math.min(600, Math.max(20, e.wait)) * 1000 : 30_000));
        if ([401, 403].includes(status)) break;
      }
    }
  }
  return { tried };
}

/** One JSON object on each line: who speaks, then the words, then the end. */
function passedOn(talker, left, spentOn, headers, ctx) {
  const { readable, writable } = new TransformStream(), out = writable.getWriter(), text = new TextEncoder(), say = (x) => out.write(text.encode(`${JSON.stringify(x)}\n`));
  let size = talker.first.length;
  ctx.waitUntil((async () => {
    try {
      await say({ by: talker.by, model: talker.model, left }); await say({ t: talker.first });
      for (;;) {
        let late; const quiet = new Promise((_, no) => { late = setTimeout(() => no(new Error("fell silent")), QUIET); });
        const { done, value } = await Promise.race([talker.words.next(), quiet]).finally(() => clearTimeout(late));
        if (done) break;
        if (value) { size += value.length; await say({ t: value }); }
      }
      await say({ end: true });
    } catch (e) { talker.stop.abort(); await say({ cut: true, why: String(e?.message ?? "").slice(0, 60) }).catch(() => {}); } finally { await out.close().catch(() => {}); await spentOn(size); }
  })());
  return new Response(readable, { headers: { ...headers, "content-type": "application/x-ndjson" } });
}

/** A conversation a page may ask for: a few rules, and messages of two sides that take turns. */
function conversation(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;
  const { system = "", messages, tokens = 1500, by = "" } = body;
  if (typeof system !== "string" || !Array.isArray(messages) || !messages.length || messages.length > 60) return null;
  if (!messages.every((m) => m && ["user", "assistant"].includes(m.role) && typeof m.content === "string" && m.content.trim()) || messages.at(-1).role !== "user") return null;
  return { system, by, messages: messages.map(({ role, content }) => ({ role, content })), tokens: Math.round(Math.min(3000, Math.max(200, Number(tokens) || 1500))) };
}

/** What a page may ask: words for a model, and the form of the answer. Everything else is refused. */
function wanted(body, seeing) {
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;
  const { system = "", prompt, schema = null, tokens = 3000, by = "", image = "" } = body;
  if (seeing ? typeof image !== "string" || !/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(image) : image) return null;
  if (typeof system !== "string" || typeof prompt !== "string" || !prompt.trim() || (schema !== null && (typeof schema !== "object" || Array.isArray(schema)))) return null;
  return { system, prompt, schema, by, image, tokens: Math.round(Math.min(MOST, Math.max(200, Number(tokens) || 3000))) };
}

export default {
  async fetch(request, env, ctx) {
    const from = request.headers.get("origin") ?? "", home = (env.PAGES ?? "").split(",").map((x) => x.trim()).filter(Boolean), { pathname } = new URL(request.url);
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff", vary: "Origin", ...(home.includes(from) ? { "access-control-allow-origin": from } : {}) };
    const reply = (value, status = 200) => Response.json(value, { status, headers });
    if (request.method === "OPTIONS") return new Response(null, { status: home.includes(from) ? 204 : 403, headers: { ...headers, "access-control-allow-methods": "GET, POST", "access-control-allow-headers": "content-type", "access-control-max-age": "86400" } });
    const meter = env.METER.get(env.METER.idFromName("all")), address = request.headers.get("cf-connecting-ip") ?? "unknown";
    if (request.method === "GET" && pathname === "/") {
      const seen = await meter.look(address), ready = open(env, seen.neurons), known = ready.some((r) => r.by === seen.by);
      return reply({ service: "nexora-ai", ready: ready.length > 0, model: known ? seen.model : (ready[0]?.models[0] ?? null), by: known ? seen.by : (ready[0]?.by ?? null),
        talk: talkers(ready)[0] ?? null, choices: ready.map((r) => ({ by: r.by, model: r.models[0], talk: talkers([r])[0]?.model ?? null })), left: seen.left, renews: midnight() });
    }
    if (request.method !== "POST" || !["/think", "/talk", "/see"].includes(pathname)) return reply({ error: "not_found" }, 404);
    if (!home.includes(from)) return reply({ error: "not_here" }, 403);
    const raw = await request.text();
    if (raw.length > (pathname === "/see" ? LARGEST : LONGEST)) return reply({ error: "too_long" }, 413);
    let ask = null;
    try { ask = pathname === "/talk" ? conversation(JSON.parse(raw)) : wanted(JSON.parse(raw), pathname === "/see"); } catch { /* answered below */ }
    if (!ask) return reply({ error: "not_understood" }, 400);
    const pass = await meter.take(address);
    if (pass.why) return reply({ error: pass.why, renews: midnight() }, 429);
    if (pathname === "/talk") {
      const talker = await converse(env, ask, pass.neurons), how = { answered: !!talker.words, model: talker.model, by: talker.by };
      if (!talker.words) { await meter.done(address, how); return reply({ error: "busy", tried: talker.tried }, 503); }
      const [dear, dearer] = NEURONS[talker.model] ?? [0, 0], read = raw.length / 3;
      return passedOn(talker, pass.left, (size) => meter.done(address, { ...how, neurons: (read * dear + (size / 3) * dearer) / 1e6 }), headers, ctx);
    }
    const said = await think(env, ask, pass.neurons);
    await meter.done(address, { answered: !!said.text, model: said.model, by: said.by, neurons: said.neurons });
    return said.text ? reply({ text: said.text, model: said.model, by: said.by, left: pass.left, tried: said.tried }) : reply({ error: "busy", tried: said.tried }, 503);
  },
};
