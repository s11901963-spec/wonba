// The last resort when every model of a level, and every free Google backup, could not answer: an open model that runs
// on Cloudflare's own GPUs in this same account (Workers AI, no key). It is used only inside Cloudflare's free daily
// allocation (10,000 Neurons, reset at 00:00 UTC): the server counts what it used and stops well before the end, so it
// never costs money even on a paid plan. Plain chat only (no tools, no web search).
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
