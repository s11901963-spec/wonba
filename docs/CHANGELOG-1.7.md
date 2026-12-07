# WONBA 1.7.0

- **Server:** every level (fast, light, medium, strong, max) answers with a real model again. Keys are read by their
  format; new routes on OpenRouter: free tool-capable models for every level, real Kimi (K3.1 Pro, K2.6, K2.5) at the
  top of max and strong (paid from the owner's own OpenRouter credit, the free routes stay behind it). Cool-downs are
  reset when keys change.
- **Local models:** max uses the strongest installed local model and strong the second strongest; the setup button
  installs the best two the computer's memory can hold (with approval before every download).
- **Screen control:** checked on a real Windows machine with a live server model choosing every step (Notepad opened,
  text typed, file saved to the Desktop and verified, closed).

## 1.7.1

- **Open source:** MIT `LICENSE` for the project and `THIRD_PARTY_NOTICES.md`.
- **Skills:** 25 engineering skills from `addyosmani/agent-skills` (MIT) added as built-in skills (`os-*`): code review,
  testing, debugging, security, performance, API design, accessibility, CI/CD, planning, and more. Each keeps its
  license and source in its `skill.json`.
- **Server:** nine more backup providers on max and strong (Groq, Cerebras, Hugging Face, SambaNova, Mistral, GitHub
  Models, Together, DeepSeek, Fireworks), 23 routes per level over 13 providers, each used once its key is set.

## 1.7.2

- **Server:** fixed a 500 on every request caused by a long compound SELECT in a migration (the Durable Object's SQLite
  refuses it); the error reason is now a short code in the `x-wonba-error` header; a test guards the shape.
- **Keys:** one box for any provider's key. The provider comes from the key's format (or the person's choice for a
  shared `sk-` format); every candidate model gets one real chat; only the models that answered are linked, and each
  failure is reported with its reason. A key is only sent to the provider it belongs to.
- **Local models:** `models-check` workflow verifies that each catalog file exists on Hugging Face with the expected size.

## 1.7.3

- **Providers:** 20 providers wired in the server (OpenRouter, Groq, Cerebras, SambaNova, Hugging Face, Mistral, GitHub
  Models, Together, DeepSeek, Fireworks, NVIDIA, OrcaRouter, Moonshot, Google, SiliconFlow, Novita, Cohere, Zhipu, LLM7,
  Pollinations) plus the Workers AI backup. Each is used once its key is set; a key is a secret named like the provider
  (`GROQ_API_KEY`, `CEREBRAS_API_KEY`, ..., `LLM7_API_KEY`, `ZAI_API_KEY`).
- **App:** a one-click, opt-in link to a free provider that needs no key (Pollinations), tested with a real chat first;
  a chat-only endpoint without a model list is accepted.
- **Server:** the all-unavailable answer carries `x-wonba-tried` (which routes failed and why).
