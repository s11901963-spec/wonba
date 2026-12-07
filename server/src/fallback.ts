// The last resort when every model of a level, and every free Google backup, could not answer: an open model that runs
// on Cloudflare's own GPUs in this same account (Workers AI, no key). It is used only inside Cloudflare's free daily
// allocation (10,000 Neurons, reset at 00:00 UTC): the server counts what it used and stops well before the end, so it
// never costs money even on a paid plan. Chat, and tasks with tools through a model that calls tools (no web search).
import type { ChatInput, CompletionBody } from "./models";

export interface AiBinding {
  run(model: string, input: Record<string, unknown>): Promise<unknown>;
}

export interface AiModel { readonly id: string; readonly inPerM: number; readonly outPerM: number }

// Neurons per million tokens, from Cloudflare's pricing page (December 2026). Neither needs a paid plan.
export const AI_MODELS: ReadonlyArray<AiModel> = [
  { id: "@cf/google/gemma-4-26b-a4b-it", inPerM: 9_091, outPerM: 27_273 },     // Google Gemma 4, 140+ languages
  { id: "@cf/zai-org/glm-4.7-flash", inPerM: 5_500, outPerM: 36_400 },         // GLM 4.7 Flash, 100+ languages
];
export const FREE_NEURONS = 10_000;
export const DEFAULT_CAP = 8_000;

export interface PlainMessage { role: "system" | "user" | "assistant"; content: string }

// The conversation as plain text turns (pictures and tool results are not sent to the backup model).
export function plainMessages(messages: ReadonlyArray<unknown>): PlainMessage[] {
  const out: PlainMessage[] = [];
  for (const raw of messages) {
    if (raw === null || typeof raw !== "object") continue;
    const m = raw as { role?: unknown; content?: unknown };
    const role = m.role === "system" || m.role === "assistant" ? m.role : m.role === "user" ? "user" : null;
    if (role === null) continue;
    let text = "";
    if (typeof m.content === "string") text = m.content;
    else if (Array.isArray(m.content)) {
      text = m.content.map((p) => (p !== null && typeof p === "object" && typeof (p as { text?: unknown }).text === "string"
        ? (p as { text: string }).text : "")).filter((t) => t !== "").join("\n");
    }
    if (text.trim() !== "") out.push({ role, content: text });
  }
  return out;
}

export interface AiUsage { prompt_tokens: number; completion_tokens: number }

// Workers AI answers in two shapes: { response, usage } (most models) or OpenAI's { choices: [{ message }] }.
export function answerText(r: unknown): string {
  if (r === null || typeof r !== "object") return typeof r === "string" ? r : "";
  const o = r as { response?: unknown; choices?: unknown };
  if (typeof o.response === "string") return o.response.trim();
  if (Array.isArray(o.choices) && o.choices.length > 0) {
    const msg = (o.choices[0] as { message?: { content?: unknown } }).message;
    if (msg !== undefined && typeof msg.content === "string") return msg.content.trim();
  }
  return "";
}

export function usageOf(r: unknown): AiUsage | null {
  const u = r !== null && typeof r === "object" ? (r as { usage?: { prompt_tokens?: unknown; completion_tokens?: unknown } }).usage : undefined;
  if (u === undefined || typeof u.prompt_tokens !== "number" || typeof u.completion_tokens !== "number") return null;
  return { prompt_tokens: u.prompt_tokens, completion_tokens: u.completion_tokens };
}

// Neurons one answer used: from the token counts the model reports, else a generous estimate from the text length
// (about 3 characters per token, rounded up) so the daily count never runs low.
export function neuronsUsed(m: AiModel, usage: AiUsage | null, promptChars: number, answerChars: number): number {
  const tin = usage?.prompt_tokens ?? Math.ceil(promptChars / 3);
  const tout = usage?.completion_tokens ?? Math.ceil(answerChars / 3) + 1;
  return (tin * m.inPerM + tout * m.outPerM) / 1_000_000;
}

export function aiCap(setting: string | undefined): number {
  const v = Number(setting);
  return Number.isFinite(v) && v > 0 ? Math.min(FREE_NEURONS, v) : DEFAULT_CAP;
}

export function aiRequest(input: ChatInput, messages: PlainMessage[]): Record<string, unknown> {
  return { messages, max_tokens: Math.min(Math.max(input.max_tokens ?? 2048, 256), 4096), temperature: input.temperature ?? 0.6 };
}

export function asCompletion(_model: string, text: string, usage: AiUsage | null): CompletionBody {
  return {
    id: `wai-${Date.now().toString(36)}`, object: "chat.completion", created: Math.floor(Date.now() / 1000),
    choices: [{ index: 0, message: { role: "assistant", content: text }, finish_reason: "stop" }],
    usage: usage === null ? {} : { ...usage, total_tokens: usage.prompt_tokens + usage.completion_tokens },
    ...{ backup: true },                  // customers never see which model answered; the owner's stats do
  } as CompletionBody;
}

// Models here that call tools (Cloudflare lists function calling for them): a task keeps working on the backup.
export const TOOL_MODELS: ReadonlyArray<AiModel> = AI_MODELS.filter((m) => m.id === "@cf/zai-org/glm-4.7-flash");

export interface ToolCall { id: string; type: "function"; function: { name: string; arguments: string } }

const textOf = (c: unknown): string => typeof c === "string" ? c : Array.isArray(c)
  ? c.map((p) => (p !== null && typeof p === "object" && typeof (p as { text?: unknown }).text === "string" ? (p as { text: string }).text : "")).filter((t) => t !== "").join("\n")
  : "";

// The conversation in OpenAI's shape for a model that calls tools: text turns, the assistant's tool calls and
// the tools' results (pictures are left out: this model reads text).
export function toolMessages(messages: ReadonlyArray<unknown>): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = [];
  for (const raw of messages) {
    if (raw === null || typeof raw !== "object") continue;
    const m = raw as Record<string, unknown>;
    const role = m["role"];
    if (role !== "system" && role !== "user" && role !== "assistant" && role !== "tool") continue;
    const content = textOf(m["content"]);
    const item: Record<string, unknown> = { role, content };
    if (role === "assistant" && Array.isArray(m["tool_calls"]) && m["tool_calls"].length > 0) item["tool_calls"] = m["tool_calls"];
    if (role === "tool") {
      item["tool_call_id"] = String(m["tool_call_id"] ?? "");
      if (typeof m["name"] === "string") item["name"] = m["name"];
    }
    if ((role === "system" || role === "user") && content.trim() === "") continue;
    out.push(item);
  }
  return out;
}

// Tool calls in either shape Workers AI answers with: OpenAI's choices[0].message.tool_calls, or { tool_calls: [{ name, arguments }] }.
export function toolCallsOf(r: unknown): ToolCall[] {
  if (r === null || typeof r !== "object") return [];
  const o = r as { tool_calls?: unknown; choices?: unknown };
  let raw: unknown = o.tool_calls;
  if (Array.isArray(o.choices) && o.choices.length > 0) {
    const msg = (o.choices[0] as { message?: { tool_calls?: unknown } }).message;
    if (msg !== undefined && Array.isArray(msg.tool_calls)) raw = msg.tool_calls;
  }
  if (!Array.isArray(raw)) return [];
  const out: ToolCall[] = [];
  raw.forEach((c, i) => {
    if (c === null || typeof c !== "object") return;
    const x = c as { id?: unknown; function?: { name?: unknown; arguments?: unknown }; name?: unknown; arguments?: unknown };
    const name = x.function?.name ?? x.name;
    if (typeof name !== "string" || name === "") return;
    const args = x.function?.arguments ?? x.arguments ?? {};
    out.push({ id: typeof x.id === "string" && x.id !== "" ? x.id : `call_${Date.now().toString(36)}_${String(i)}`, type: "function",
      function: { name, arguments: typeof args === "string" ? args : JSON.stringify(args) } });
  });
  return out;
}

export function aiToolRequest(input: ChatInput): Record<string, unknown> {
  return { messages: toolMessages(input.messages), tools: input.tools, max_tokens: Math.min(Math.max(input.max_tokens ?? 2048, 256), 4096),
    temperature: input.temperature ?? 0.3 };
}

export function asToolCompletion(text: string, calls: ReadonlyArray<ToolCall>, usage: AiUsage | null): CompletionBody {
  return {
    id: `wai-${Date.now().toString(36)}`, object: "chat.completion", created: Math.floor(Date.now() / 1000),
    choices: [{ index: 0, message: { role: "assistant", content: text === "" ? null : text, ...(calls.length > 0 ? { tool_calls: calls } : {}) },
      finish_reason: calls.length > 0 ? "tool_calls" : "stop" }],
    usage: usage === null ? {} : { ...usage, total_tokens: usage.prompt_tokens + usage.completion_tokens },
    ...{ backup: true },
  } as CompletionBody;
}
