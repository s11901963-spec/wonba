// WONBA platform models: provider logic with no database access.
// A level (tier) is served by one of the owner's models: any OpenAI-compatible API ("openai")
// or Google's native Gemini API ("gemini"), which accepts AI Studio "AQ." auth keys.
// Customers see only the level (ماكس · قوي · متوسط · خفيف · سريع), never the real model.
import { z } from "zod";

export const TIERS = ["max", "strong", "medium", "light", "fast"] as const;
export type Tier = (typeof TIERS)[number];
export type ModelKind = "openai" | "gemini";
export type Effort = "max" | "high" | "medium" | "low" | "minimal";

interface TierProfile {
  // tried in order until the provider accepts one, then without it, so a model that
  // does not take the option still answers
  readonly effort: ReadonlyArray<Effort>;
  readonly maxTokens: number;
}

export const TIER_PROFILE: Readonly<Record<Tier, TierProfile>> = {
  max: { effort: ["max", "high"], maxTokens: 16_000 },
  strong: { effort: [], maxTokens: 8_000 },
  medium: { effort: [], maxTokens: 6_000 },
  light: { effort: ["low"], maxTokens: 4_000 },
  fast: { effort: ["minimal", "low"], maxTokens: 2_000 },
};

const jsonValue = z.json();
const jsonRecord = z.record(z.string(), jsonValue);
type JsonValue = z.infer<typeof jsonValue>;
type JsonRecord = z.infer<typeof jsonRecord>;

export interface ModelRow {
  readonly id: number;
  readonly tier: Tier;
  readonly kind: ModelKind;
  readonly base_url: string;
  readonly model: string;
  readonly key_name: string;
  readonly enabled: boolean;
  readonly priority: number;
  readonly note: string;
}

export interface ChatInput {
  readonly messages: ReadonlyArray<unknown>;
  readonly tools?: ReadonlyArray<unknown> | undefined;
  readonly temperature?: number | undefined;
  readonly max_tokens?: number | undefined;
  readonly effort?: Effort | undefined;
  // answer from a live Google search (Gemini models only); the reply lists its sources
  readonly search?: boolean | undefined;
  // a test or evaluation run (header x-wonba-purpose: test): never spends the visitors' free backup allocation
  readonly test?: boolean | undefined;
  // how long one route may take: a whole website takes a slow route a minute or more (default TIMEOUT_MS)
  readonly timeoutMs?: number | undefined;
}

export interface ErrorBody {
  readonly error: { readonly message: string };
}

export interface CompletionBody {
  readonly id: string;
  readonly object: "chat.completion";
  readonly created: number;
  readonly choices: ReadonlyArray<unknown>;
  readonly usage: unknown;
}

export type ChatBody = CompletionBody | ErrorBody;

export interface ChatOutcome {
  readonly ok: boolean;
  readonly status: number;
  readonly body: ChatBody;
  readonly resolvedModel: string;
  readonly ms: number;
  readonly error: string;
  // the routes tried for this answer, by position and time only (never a model name): "1:413:0.4s 2:200:12.1s"
  route?: string;
}

export interface Attempt {
  readonly started: number;
  readonly model: string;
}

export interface Listing {
  readonly status: number;
  readonly names: ReadonlyArray<string>;
}

interface Call {
  readonly row: ModelRow;
  readonly key: string;
  readonly input: ChatInput;
  readonly started: number;
}

interface GeminiTarget {
  readonly baseUrl: string;
  readonly model: string;
  readonly key: string;
  readonly timeoutMs?: number | undefined;
}

interface Picked {
  readonly status: number;
  readonly model: string;
}

export const DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta";
const TIMEOUT_MS = 40_000;          // a route that has not answered by then is skipped (cooled down), the next one answers
const LIST_TIMEOUT_MS = 20_000;
const PICK_TTL_MS = 3_600_000;
const SKIP_SIGNATURE = "skip_thought_signature_validator";

export function tierFromName(name: string): Tier | null {
  return TIERS.find((t) => name === `wonba-${t}`) ?? null;
}

export function isTier(value: string): value is Tier {
  return TIERS.some((t) => t === value);
}

export function trimSlash(url: string): string {
  return url.replace(/\/+$/u, "");
}

function decodeJson<T>(text: string, schema: z.ZodType<T>): T | null {
  try {
    const result = schema.safeParse(JSON.parse(text));
    return result.success ? result.data : null;
  } catch {
    return null;
  }
}

function newId(): string {
  return `chatcmpl-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

function nowSec(): number {
  return Math.floor(Date.now() / 1000);
}

export function arabicError(status: number, code: string): string {
  if (code === "missing_key") {
    return "لم يُضبط مفتاح هذا المستوى بعد. أضِفه من صفحة النماذج (للمالك).";
  }
  if (status === 401 || status === 403) {
    return "مفتاح نموذج هذا المستوى مرفوض. حدّثه من صفحة النماذج (للمالك).";
  }
  if (status === 402) {
    return "نفد رصيد مزوّد النموذج لهذا المستوى. يرجى إضافة رصيد للمتابعة.";
  }
  if (status === 429) {
    return "الخدمة مشغولة حالياً بسبب كثرة الطلبات. حاول بعد قليل.";
  }
  if (status === 504) {
    return "انتهت مهلة النموذج. حاول مرة أخرى.";
  }
  return "تعذّر الحصول على رد من نموذج هذا المستوى. حاول بعد قليل.";
}

// The status the browser sees: an upstream key problem is not the visitor's auth problem.
function clientStatus(status: number): number {
  if (status === 402 || status === 429 || status === 504) {
    return status;
  }
  return 502;
}

export function failure(status: number, code: string, at: Attempt): ChatOutcome {
  return {
    ok: false,
    status: clientStatus(status),
    body: { error: { message: arabicError(status, code) } },
    resolvedModel: at.model,
    ms: Date.now() - at.started,
    error: code,
  };
}

function success(body: CompletionBody, at: Attempt): ChatOutcome {
  return { ok: true, status: 200, body, resolvedModel: at.model, ms: Date.now() - at.started, error: "" };
}

/* ---------------- OpenAI-compatible providers (OrcaRouter, DeepSeek, OpenRouter, ...) ---------------- */

const openaiReply = z.looseObject({
  id: z.string().optional(),
  created: z.number().optional(),
  choices: z.array(z.unknown()),
  usage: z.unknown().optional(),
});

interface OpenAIPayload {
  model: string;
  messages: ReadonlyArray<unknown>;
  temperature?: number;
  max_tokens?: number;
  tools?: ReadonlyArray<unknown>;
  reasoning_effort?: Effort;
}

async function callOpenAI(call: Call): Promise<ChatOutcome> {
  const at = { started: call.started, model: call.row.model };
  const { temperature, max_tokens: maxTokens, tools } = call.input;
  const payload: OpenAIPayload = { model: call.row.model, messages: call.input.messages };
  if (temperature !== undefined) {
    payload.temperature = temperature;
  }
  if (maxTokens !== undefined) {
    payload.max_tokens = maxTokens;
  }
  if (tools !== undefined && tools.length > 0) {
    payload.tools = tools;
  }
  if (call.input.effort !== undefined) {
    payload.reasoning_effort = call.input.effort;
  }
  const res = await fetch(`${trimSlash(call.row.base_url)}/chat/completions`, {
    method: "POST",
    headers: { Authorization: `Bearer ${call.key}`, "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(call.input.timeoutMs ?? TIMEOUT_MS),
  });
  const text = await res.text();
  if (!res.ok) {
    return failure(res.status, `http_${String(res.status)}`, at);
  }
  const reply = decodeJson(text, openaiReply);
  if (reply === null) {
    return failure(502, "bad_json", at);
  }
  return success(
    {
      id: reply.id ?? newId(),
      object: "chat.completion",
      created: reply.created ?? nowSec(),
      choices: reply.choices,
      usage: reply.usage ?? null,
    },
    at,
  );
}

const openaiModels = z.looseObject({ data: z.array(z.looseObject({ id: z.string() })).optional() });

export async function listOpenAIModels(baseUrl: string, key: string): Promise<Listing> {
  const res = await fetch(`${trimSlash(baseUrl)}/models`, {
    headers: { Authorization: `Bearer ${key}` },
    signal: AbortSignal.timeout(LIST_TIMEOUT_MS),
  });
  if (!res.ok) {
    return { status: res.status, names: [] };
  }
  const parsed = decodeJson(await res.text(), openaiModels);
  return { status: 200, names: (parsed?.data ?? []).map((m) => m.id) };
}

/* ---------------- Google Gemini, native API ---------------- */

const geminiModels = z.looseObject({
  models: z
    .array(z.looseObject({ name: z.string(), supportedGenerationMethods: z.array(z.string()).optional() }))
    .optional(),
});

export async function listGeminiModels(baseUrl: string, key: string): Promise<Listing> {
  const res = await fetch(`${trimSlash(baseUrl)}/models?pageSize=1000`, {
    headers: { "x-goog-api-key": key },
    signal: AbortSignal.timeout(LIST_TIMEOUT_MS),
  });
  if (!res.ok) {
    return { status: res.status, names: [] };
  }
  const parsed = decodeJson(await res.text(), geminiModels);
  const names = (parsed?.models ?? [])
    .filter((m) => (m.supportedGenerationMethods ?? []).includes("generateContent"))
    .map((m) => m.name.replace(/^models\//u, ""));
  return { status: 200, names };
}

const PRO = /^gemini-(\d+(?:\.\d+)?)-pro(-preview)?$/u;
const FLASH = /^gemini-(\d+(?:\.\d+)?)-flash(-preview)?$/u;
const FLASH_LITE = /^gemini-(\d+(?:\.\d+)?)-flash-lite(-preview)?$/u;

const TIER_ALIAS: Readonly<Record<Tier, string>> = {
  max: "gemini-pro-latest",
  strong: "gemini-pro-latest",
  medium: "gemini-flash-latest",
  light: "gemini-flash-lite-latest",
  fast: "gemini-flash-lite-latest",
};

const TIER_FAMILY: Readonly<Record<Tier, RegExp>> = {
  max: PRO,
  strong: PRO,
  medium: FLASH,
  light: FLASH_LITE,
  fast: FLASH_LITE,
};

interface Candidate {
  readonly name: string;
  readonly version: number;
  readonly preview: boolean;
}

// The newest stable model of the tier's family, so a retired version never breaks a tier.
export function pickGeminiModel(tier: Tier, names: ReadonlyArray<string>): string | null {
  if (names.includes(TIER_ALIAS[tier])) {
    return TIER_ALIAS[tier];
  }
  let best: Candidate | null = null;
  for (const name of names) {
    const match = TIER_FAMILY[tier].exec(name);
    if (match === null) {
      continue;
    }
    const version = Number(match[1] ?? "0");
    const preview = match[2] !== undefined;
    if (best === null || version > best.version || (version === best.version && best.preview && !preview)) {
      best = { name, version, preview };
    }
  }
  return best === null ? null : best.name;
}

const pickCache = new Map<string, { at: number; model: string }>();

async function autoGeminiModel(call: Call, baseUrl: string, fresh: boolean): Promise<Picked> {
  const cacheKey = `${baseUrl}|${call.row.tier}|${call.key.slice(-6)}`;
  const hit = pickCache.get(cacheKey);
  if (!fresh && hit !== undefined && Date.now() - hit.at < PICK_TTL_MS) {
    return { status: 200, model: hit.model };
  }
  const listing = await listGeminiModels(baseUrl, call.key);
  if (listing.status !== 200) {
    return { status: listing.status, model: "" };
  }
  const picked = pickGeminiModel(call.row.tier, listing.names) ?? pickGeminiModel("medium", listing.names);
  if (picked === null) {
    return { status: 404, model: "" };
  }
  pickCache.set(cacheKey, { at: Date.now(), model: picked });
  return { status: 200, model: picked };
}

const contentPart = z.looseObject({
  type: z.string(),
  text: z.string().optional(),
  image_url: z.union([z.string(), z.looseObject({ url: z.string() })]).optional(),
});
const toolCall = z.looseObject({
  id: z.string().optional(),
  function: z.looseObject({ name: z.string(), arguments: z.string().optional() }),
  extra_content: z
    .looseObject({ google: z.looseObject({ thought_signature: z.string().optional() }).optional() })
    .optional(),
});
const chatMessage = z.looseObject({
  role: z.string(),
  content: z.union([z.string(), z.array(contentPart), z.null()]).optional(),
  tool_calls: z.array(toolCall).optional(),
  tool_call_id: z.string().optional(),
  name: z.string().optional(),
});
const chatTool = z.looseObject({
  function: z.looseObject({ name: z.string(), description: z.string().optional(), parameters: jsonValue.optional() }),
});

interface ContentPart {
  readonly type: string;
  readonly text?: string | undefined;
  readonly image_url?: string | { readonly url: string } | undefined;
}
type MessageContent = string | ReadonlyArray<ContentPart> | null | undefined;

interface TextPart {
  readonly text: string;
}
interface InlinePart {
  readonly inlineData: { readonly mimeType: string; readonly data: string };
}
interface CallPart {
  readonly functionCall: { readonly name: string; readonly args: JsonRecord };
  readonly thoughtSignature?: string;
}
interface ResponsePart {
  readonly functionResponse: { readonly name: string; readonly response: JsonRecord };
}
type GeminiPart = TextPart | InlinePart | CallPart | ResponsePart;
type Role = "user" | "model";

interface GeminiContent {
  readonly role: Role;
  readonly parts: Array<GeminiPart>;
}

interface FunctionDeclaration {
  readonly name: string;
  readonly description: string;
  readonly parametersJsonSchema: JsonValue;
}

interface GenerationConfig {
  thinkingConfig?: { thinkingLevel: string };
  temperature?: number;
  maxOutputTokens?: number;
}

export interface GeminiRequest {
  contents: ReadonlyArray<GeminiContent>;
  systemInstruction?: { readonly parts: ReadonlyArray<TextPart> };
  tools?: ReadonlyArray<{ readonly functionDeclarations: ReadonlyArray<FunctionDeclaration> } | { readonly google_search: Record<string, never> }>;
  generationConfig?: GenerationConfig;
}

function isPlainText(content: string | ReadonlyArray<ContentPart>): content is string {
  return typeof content === "string";
}

function isPlainUrl(value: string | { readonly url: string }): value is string {
  return typeof value === "string";
}

function textOf(content: MessageContent): string {
  if (content === undefined || content === null) {
    return "";
  }
  if (isPlainText(content)) {
    return content;
  }
  let out = "";
  for (const part of content) {
    if (part.type === "text" && part.text !== undefined) {
      out += part.text;
    }
  }
  return out;
}

function imagePart(part: ContentPart): InlinePart | null {
  if (part.type !== "image_url" || part.image_url === undefined) {
    return null;
  }
  const url = isPlainUrl(part.image_url) ? part.image_url : part.image_url.url;
  const match = /^data:([^;,]+);base64,(.+)$/u.exec(url);
  if (match === null) {
    return null;
  }
  return { inlineData: { mimeType: match[1] ?? "image/png", data: match[2] ?? "" } };
}

function userParts(content: MessageContent): Array<GeminiPart> {
  const parts: Array<GeminiPart> = [];
  if (content !== undefined && content !== null && !isPlainText(content)) {
    for (const part of content) {
      if (part.type === "text" && part.text !== undefined && part.text !== "") {
        parts.push({ text: part.text });
      }
      const image = imagePart(part);
      if (image !== null) {
        parts.push(image);
      }
    }
  } else {
    const text = textOf(content);
    if (text !== "") {
      parts.push({ text });
    }
  }
  if (parts.length === 0) {
    parts.push({ text: "." });
  }
  return parts;
}

function parseArgs(raw: string | undefined): JsonRecord {
  if (raw === undefined || raw.trim() === "") {
    return {};
  }
  return decodeJson(raw, jsonRecord) ?? { raw };
}

function toolResponse(text: string): JsonRecord {
  return decodeJson(text, jsonRecord) ?? { result: decodeJson(text, jsonValue) ?? text };
}

function callPart(name: string, args: JsonRecord, signature: string | null): CallPart {
  if (signature === null) {
    return { functionCall: { name, args } };
  }
  return { functionCall: { name, args }, thoughtSignature: signature };
}

export function toGemini(input: ChatInput): GeminiRequest {
  const system: Array<string> = [];
  const contents: Array<GeminiContent> = [];
  const callNames = new Map<string, string>();
  const push = (role: Role, parts: ReadonlyArray<GeminiPart>): void => {
    const last = contents.at(-1);
    if (last !== undefined && last.role === role) {
      last.parts.push(...parts);
    } else {
      contents.push({ role, parts: [...parts] });
    }
  };
  for (const raw of input.messages) {
    const parsed = chatMessage.safeParse(raw);
    if (!parsed.success) {
      continue;
    }
    const msg = parsed.data;
    if (msg.role === "system" || msg.role === "developer") {
      const text = textOf(msg.content);
      if (text !== "") {
        system.push(text);
      }
    } else if (msg.role === "user") {
      push("user", userParts(msg.content));
    } else if (msg.role === "assistant") {
      const parts: Array<GeminiPart> = [];
      const text = textOf(msg.content);
      if (text !== "") {
        parts.push({ text });
      }
      for (const [index, call] of (msg.tool_calls ?? []).entries()) {
        if (call.id !== undefined) {
          callNames.set(call.id, call.function.name);
        }
        const given = call.extra_content?.google?.thought_signature ?? null;
        const signature = given === null && index === 0 ? SKIP_SIGNATURE : given;
        parts.push(callPart(call.function.name, parseArgs(call.function.arguments), signature));
      }
      if (parts.length > 0) {
        push("model", parts);
      }
    } else if (msg.role === "tool") {
      const byId = msg.tool_call_id === undefined ? undefined : callNames.get(msg.tool_call_id);
      const name = byId ?? msg.name ?? "tool";
      push("user", [{ functionResponse: { name, response: toolResponse(textOf(msg.content)) } }]);
    }
  }
  const head = contents[0];
  if (head === undefined || head.role !== "user") {
    contents.unshift({ role: "user", parts: [{ text: "." }] });
  }
  const declarations: Array<FunctionDeclaration> = [];
  for (const tool of input.tools ?? []) {
    const parsed = chatTool.safeParse(tool);
    if (parsed.success) {
      declarations.push({
        name: parsed.data.function.name,
        description: parsed.data.function.description ?? "",
        parametersJsonSchema: parsed.data.function.parameters ?? { type: "object", properties: {} },
      });
    }
  }
  const request: GeminiRequest = { contents };
  if (system.length > 0) {
    request.systemInstruction = { parts: [{ text: system.join("\n\n") }] };
  }
  if (declarations.length > 0) {
    request.tools = [{ functionDeclarations: declarations }];
  }
  if (input.search === true) {
    request.tools = [{ google_search: {} }];   // a search answer: Google Search instead of the page's own tools
  }
  const { temperature, max_tokens: maxTokens, effort } = input;
  if (temperature !== undefined || maxTokens !== undefined || effort !== undefined) {
    const generationConfig: GenerationConfig = {};
    if (temperature !== undefined) {
      generationConfig.temperature = temperature;
    }
    if (maxTokens !== undefined) {
      generationConfig.maxOutputTokens = maxTokens;
    }
    if (effort !== undefined) {
      // Google's thinkingLevel: minimal | low | medium | high (there is no "max": its deepest is "high")
      generationConfig.thinkingConfig = { thinkingLevel: effort === "max" ? "high" : effort };
    }
    request.generationConfig = generationConfig;
  }
  return request;
}

const geminiReply = z.looseObject({
  candidates: z
    .array(
      z.looseObject({
        content: z
          .looseObject({
            parts: z
              .array(
                z.looseObject({
                  text: z.string().optional(),
                  thought: z.boolean().optional(),
                  thoughtSignature: z.string().optional(),
                  functionCall: z.looseObject({ name: z.string(), args: jsonRecord.optional() }).optional(),
                }),
              )
              .optional(),
          })
          .optional(),
        finishReason: z.string().optional(),
        groundingMetadata: z
          .looseObject({
            groundingChunks: z
              .array(z.looseObject({ web: z.looseObject({ uri: z.string().optional(), title: z.string().optional() }).optional() }))
              .optional(),
          })
          .optional(),
      }),
    )
    .optional(),
  usageMetadata: z
    .looseObject({
      promptTokenCount: z.number().optional(),
      candidatesTokenCount: z.number().optional(),
      thoughtsTokenCount: z.number().optional(),
      totalTokenCount: z.number().optional(),
    })
    .optional(),
});

interface ToolCallOut {
  readonly id: string;
  readonly type: "function";
  readonly function: { readonly name: string; readonly arguments: string };
  readonly extra_content?: { readonly google: { readonly thought_signature: string } };
}

function finishOf(reason: string | undefined): string {
  if (reason === "MAX_TOKENS") {
    return "length";
  }
  if (reason === "SAFETY" || reason === "RECITATION" || reason === "BLOCKLIST" || reason === "PROHIBITED_CONTENT") {
    return "content_filter";
  }
  return "stop";
}

function toolCallOut(id: string, fn: ToolCallOut["function"], signature: string | undefined): ToolCallOut {
  if (signature === undefined) {
    return { id, type: "function", function: fn };
  }
  return { id, type: "function", function: fn, extra_content: { google: { thought_signature: signature } } };
}

// Gemini's reply in the OpenAI chat-completion format the page already speaks.
export function fromGemini(raw: string): CompletionBody | null {
  const reply = decodeJson(raw, geminiReply);
  if (reply === null) {
    return null;
  }
  const candidate = reply.candidates?.[0];
  let text = "";
  const toolCalls: Array<ToolCallOut> = [];
  const stamp = Date.now().toString(36);
  for (const part of candidate?.content?.parts ?? []) {
    if (part.functionCall !== undefined) {
      const fn = { name: part.functionCall.name, arguments: JSON.stringify(part.functionCall.args ?? {}) };
      toolCalls.push(toolCallOut(`call_${stamp}_${String(toolCalls.length)}`, fn, part.thoughtSignature));
    } else if (part.text !== undefined && part.thought !== true) {
      text += part.text;
    }
  }
  const blocked = candidate === undefined;
  const hasCalls = toolCalls.length > 0;
  let finish = finishOf(candidate?.finishReason);
  if (blocked) {
    finish = "content_filter";
  }
  if (hasCalls) {
    finish = "tool_calls";
  }
  const sources: Array<string> = [];
  for (const chunk of candidate?.groundingMetadata?.groundingChunks ?? []) {
    const uri = chunk.web?.uri ?? "";
    if (uri !== "" && !sources.some((s) => s.endsWith(uri)) && sources.length < 8) {
      sources.push(`- ${chunk.web?.title ?? "مصدر"}: ${uri}`);
    }
  }
  const withSources = sources.length > 0 ? `${text}\n\nالمصادر:\n${sources.join("\n")}` : text;
  const content = blocked ? "تعذّر الرد على هذا الطلب." : withSources;
  const message = hasCalls
    ? { role: "assistant", content: text === "" ? null : text, tool_calls: toolCalls }
    : { role: "assistant", content };
  const usage = reply.usageMetadata;
  return {
    id: newId(),
    object: "chat.completion",
    created: nowSec(),
    choices: [{ index: 0, message, finish_reason: finish }],
    usage: {
      prompt_tokens: usage?.promptTokenCount ?? 0,
      completion_tokens: (usage?.candidatesTokenCount ?? 0) + (usage?.thoughtsTokenCount ?? 0),
      total_tokens: usage?.totalTokenCount ?? 0,
    },
  };
}

function postGemini(target: GeminiTarget, body: string): Promise<Response> {
  return fetch(`${target.baseUrl}/models/${encodeURIComponent(target.model)}:generateContent`, {
    method: "POST",
    headers: { "x-goog-api-key": target.key, "Content-Type": "application/json" },
    body,
    signal: AbortSignal.timeout(target.timeoutMs ?? TIMEOUT_MS),
  });
}

async function callGemini(call: Call): Promise<ChatOutcome> {
  const baseUrl = call.row.base_url === "" ? DEFAULT_GEMINI_BASE : trimSlash(call.row.base_url);
  const auto = call.row.model === "";
  let model = call.row.model;
  if (auto) {
    const picked = await autoGeminiModel(call, baseUrl, false);
    if (picked.status !== 200) {
      return failure(picked.status, `models_${String(picked.status)}`, { started: call.started, model: "auto" });
    }
    model = picked.model;
  }
  const body = JSON.stringify(toGemini(call.input));
  let res = await postGemini({ baseUrl, model, key: call.key, timeoutMs: call.input.timeoutMs }, body);
  if (res.status === 404 && auto) {
    const repicked = await autoGeminiModel(call, baseUrl, true);
    if (repicked.status !== 200) {
      return failure(repicked.status, `models_${String(repicked.status)}`, { started: call.started, model: "auto" });
    }
    model = repicked.model;
    res = await postGemini({ baseUrl, model, key: call.key, timeoutMs: call.input.timeoutMs }, body);
  }
  const at = { started: call.started, model };
  const text = await res.text();
  if (!res.ok) {
    return failure(res.status, `http_${String(res.status)}`, at);
  }
  const reply = fromGemini(text);
  if (reply === null) {
    return failure(502, "bad_json", at);
  }
  return success(reply, at);
}

const namedError = z.looseObject({ name: z.string() });

const refusedEffort = new Map<string, number>();
const REFUSED_TTL_MS = 6 * 3_600_000;

function effortKey(row: ModelRow, effort: Effort): string {
  return `${row.kind}|${row.base_url}|${row.model}|${effort}`;
}

function wasRefused(row: ModelRow, effort: Effort): boolean {
  const at = refusedEffort.get(effortKey(row, effort));
  return at !== undefined && Date.now() - at < REFUSED_TTL_MS;
}

const cutChoice = z.object({
  finish_reason: z.literal("length"),
  message: z.object({ content: z.string().nullable().optional(), tool_calls: z.array(z.unknown()).optional() }),
});

// True when an answer stopped at its length limit before any text or tool call came out, as happens
// when a long file is written into a tool call: such a request is asked once more with room to finish.
function cutBeforeAnything(out: ChatOutcome): boolean {
  if (!out.ok || !("choices" in out.body)) {
    return false;
  }
  const choice = cutChoice.safeParse(out.body.choices[0]);
  if (!choice.success) {
    return false;
  }
  const { content, tool_calls: calls } = choice.data.message;
  return (content ?? "").trim() === "" && (calls ?? []).length === 0;
}

// One answer at the row's level: its thinking effort and answer length. When the provider refuses an
// effort (HTTP 400/422) the next one is tried, then none; refusals are remembered only once a later
// attempt has answered, so a request that is bad for another reason does not mark the option.
export async function callModel(row: ModelRow, key: string, input: ChatInput): Promise<ChatOutcome> {
  const profile = TIER_PROFILE[row.tier];
  const base: ChatInput = { ...input, max_tokens: input.max_tokens ?? profile.maxTokens };
  const efforts: Array<Effort | undefined> = [...profile.effort.filter((e) => !wasRefused(row, e)), undefined];
  const refused: Array<Effort> = [];
  let out: ChatOutcome | null = null;
  const room = row.kind === "openai" ? 8_000 : 16_000;
  for (const effort of efforts) {
    const asked: ChatInput = effort === undefined ? base : { ...base, effort };
    out = await callOnce(row, key, asked);
    if (out.ok) {
      for (const e of refused) {
        refusedEffort.set(effortKey(row, e), Date.now());
      }
      if (cutBeforeAnything(out) && (asked.max_tokens ?? 0) < room) {
        const again = await callOnce(row, key, { ...asked, max_tokens: room });
        if (again.ok) {
          return again;
        }
      }
      return out;
    }
    // the provider's own status is kept in `error` (http_400); `status` is what the browser gets
    if (effort === undefined || (out.error !== "http_400" && out.error !== "http_422")) {
      return out;
    }
    refused.push(effort);
  }
  return out ?? failure(502, "no_attempt", { started: Date.now(), model: row.model });
}

async function callOnce(row: ModelRow, key: string, input: ChatInput): Promise<ChatOutcome> {
  const call: Call = { row, key, input, started: Date.now() };
  try {
    if (row.kind === "openai") {
      return await callOpenAI(call);
    }
    return await callGemini(call);
  } catch (error) {
    const timeout = namedError.safeParse(error).data?.name === "TimeoutError";
    return failure(timeout ? 504 : 502, timeout ? "timeout" : "network", {
      started: call.started,
      model: row.model === "" ? "auto" : row.model,
    });
  }
}

