// Facts about the model families WONBA uses (the same list as wonba/evolution/model_facts.json; a test keeps the two
// equal). First match wins (case-insensitive regex on the model id). "unknown" means not verified here.
export interface Family {
  readonly match: string; readonly family: string; readonly provider: string; readonly open_weight: boolean | null;
  readonly license: string; readonly architecture: string; readonly context: string;
  readonly training: "lora" | "not-here" | "none"; readonly why: string;
}

export const FAMILIES: ReadonlyArray<Family> = [
 {
  "match": "^(models/)?gemini",
  "family": "Gemini",
  "provider": "Google",
  "open_weight": false,
  "license": "proprietary (Google API terms)",
  "architecture": "not published",
  "context": "1,048,576 tokens (Google's published limit for Gemini Flash and Pro)",
  "training": "none",
  "why": "API only: Google does not give out the weights; a provider-side tuning service would be paid cloud and needs the owner's permission"
 },
 {
  "match": "gemma",
  "family": "Gemma",
  "provider": "Google (open weights)",
  "open_weight": true,
  "license": "Gemma terms of use (per the model card)",
  "architecture": "from the name 26b-a4b: mixture of experts, 26B total, about 4B active",
  "context": "unknown",
  "training": "not-here",
  "why": "open weights, but about 26 billion parameters need GPU memory far beyond the free CPU runners (16 GB RAM)"
 },
 {
  "match": "glm",
  "family": "GLM",
  "provider": "Z.ai (open weights)",
  "open_weight": true,
  "license": "MIT for GLM-4.5 and 4.6; 4.7 Flash per its model card",
  "architecture": "mixture of experts",
  "context": "unknown",
  "training": "not-here",
  "why": "open weights, but the size needs GPUs; served remotely (Workers AI or API), so WONBA cannot change its weights there"
 },
 {
  "match": "kimi|moonshot",
  "family": "Kimi",
  "provider": "Moonshot AI",
  "open_weight": true,
  "license": "modified MIT for the Kimi K2 family; later versions per their model card",
  "architecture": "Kimi K2 family: mixture of experts, about 1 trillion total, 32B active; newer versions not verified here",
  "context": "unknown",
  "training": "not-here",
  "why": "about a trillion parameters: needs a GPU cluster; reached through a paid API key, whose weights WONBA cannot change"
 },
 {
  "match": "deepseek",
  "family": "DeepSeek",
  "provider": "DeepSeek",
  "open_weight": true,
  "license": "MIT (DeepSeek-V3 family weights)",
  "architecture": "DeepSeek-V3 family: mixture of experts, 671B total, 37B active",
  "context": "128K tokens",
  "training": "not-here",
  "why": "671 billion parameters: far beyond WONBA's hardware; reached through an API, whose weights WONBA cannot change"
 },
 {
  "match": "^qwen-(max|plus|turbo|vl)|qwen3-coder-plus",
  "family": "Qwen (API)",
  "provider": "Alibaba Cloud",
  "open_weight": false,
  "license": "proprietary (API)",
  "architecture": "not published",
  "context": "unknown",
  "training": "none",
  "why": "API only: the weights are not published"
 },
 {
  "match": "qwen",
  "family": "Qwen (open)",
  "provider": "Alibaba Qwen (open weights)",
  "open_weight": true,
  "license": "Apache-2.0",
  "architecture": "transformer; Qwen3.6-35B-A3B is a mixture of experts (3B active)",
  "context": "see the size",
  "training": "lora",
  "why": "open weights under Apache-2.0: LoRA on the free CI runners for models up to about 2B parameters; bigger ones need more memory than the runners have"
 },
 {
  "match": "^gpt-|^o[0-9]",
  "family": "OpenAI",
  "provider": "OpenAI",
  "open_weight": false,
  "license": "proprietary (API)",
  "architecture": "not published",
  "context": "unknown",
  "training": "none",
  "why": "API only: the weights are not published"
 },
 {
  "match": "minimax",
  "family": "MiniMax",
  "provider": "MiniMax",
  "open_weight": null,
  "license": "unknown",
  "architecture": "unknown",
  "context": "unknown",
  "training": "none",
  "why": "used through an API: WONBA cannot change those weights"
 }
];
