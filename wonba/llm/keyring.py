"""Link any provider's API key in one step, and say honestly what works.

The provider comes from the key's format (or from the one the person picked when the format is shared, like `sk-`).
A key is only ever sent to the provider it belongs to. Each candidate model gets one real tiny chat; only the ones
that answer are linked to the five levels, and every failure is reported with its reason.
"""
from __future__ import annotations

import re

# key format -> provider (a format shared by several providers is left to the person's choice)
FORMATS = [
    (r"^sk-or-", "openrouter"), (r"^nvapi-", "nvidia"), (r"^gsk_", "groq"), (r"^csk-", "cerebras"),
    (r"^(AIza|AQ\.)", "gemini"), (r"^hf_", "huggingface"), (r"^(github_pat_|ghp_)", "github"), (r"^fw_", "fireworks"),
]
# best model first; each one is tested for real
CANDIDATES = {
    "openrouter": ["nvidia/nemotron-3-ultra-550b-a55b:free", "google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free", "openrouter/free"],
    "nvidia": ["moonshotai/kimi-k2.6", "z-ai/glm-5.3", "deepseek-ai/deepseek-v4.1-flash"],
    "groq": ["moonshotai/kimi-k2-instruct-0905", "openai/gpt-oss-120b", "llama-3.3-70b-versatile"],
    "cerebras": ["qwen-3-235b-a22b-instruct-2507", "gpt-oss-120b"],
    "huggingface": ["moonshotai/Kimi-K2-Instruct", "openai/gpt-oss-120b"],
    "github": ["openai/gpt-4.1", "deepseek/DeepSeek-V3-0324"],
    "fireworks": ["accounts/fireworks/models/kimi-k2-instruct", "accounts/fireworks/models/gpt-oss-120b"],
    "mistral": ["mistral-large-latest", "mistral-medium-latest"],
    "sambanova": ["DeepSeek-V3.1", "gpt-oss-120b"],
    "together": ["moonshotai/Kimi-K2-Instruct", "openai/gpt-oss-120b"],
    "llm7": ["kimi-k3.1-pro", "kimi-k2.6", "gpt-oss:120b", "Qwen3.8-Flash"],
    "siliconflow": ["deepseek-ai/DeepSeek-V3.1", "Qwen/Qwen3-235B-A22B-Instruct-2507"],
    "novita": ["deepseek/deepseek-v3.1", "qwen/qwen3-235b-a22b-instruct-2507"],
    "cohere": ["command-a-03-2025", "command-r-plus"],
    "glm": ["glm-4.6", "glm-4.5-flash"],
    "orcarouter": ["kimi/kimi-k3.1-pro", "deepseek/deepseek-chat", "kimi/kimi-k3"],
    "kimi": ["kimi-k2-turbo-preview", "kimi-k2-0905-preview", "moonshot-v1-128k"],
    "deepseek": ["deepseek-chat", "deepseek-reasoner"],
    "openai": ["gpt-4.1", "gpt-4.1-mini"],
    "gemini": ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"],
}
SHARED_SK = ("orcarouter", "kimi", "deepseek", "openai", "siliconflow")      # `sk-` keys: the person says which
LABEL = {"openrouter": "OpenRouter", "nvidia": "NVIDIA", "groq": "Groq", "cerebras": "Cerebras", "huggingface": "Hugging Face",
         "github": "GitHub Models", "fireworks": "Fireworks", "mistral": "Mistral", "sambanova": "SambaNova",
         "together": "Together", "orcarouter": "OrcaRouter", "kimi": "Moonshot (Kimi)", "deepseek": "DeepSeek",
         "openai": "OpenAI", "gemini": "Google", "siliconflow": "SiliconFlow", "novita": "Novita AI", "cohere": "Cohere",
         "glm": "Zhipu (GLM)", "llm7": "LLM7"}


def detect(key: str, chosen: str = "") -> tuple[str, str]:
    """(provider, error). A chosen provider must be one we know; a shared `sk-` format needs the choice."""
    key = (key or "").strip()
    if chosen:
        return (chosen, "") if chosen in CANDIDATES else ("", f"unknown provider '{chosen}'")
    for rx, prov in FORMATS:
        if re.match(rx, key):
            return prov, ""
    if key.startswith("sk-"):
        return "", "this key format is shared by several providers: pick the provider (" + ", ".join(SHARED_SK) + ")"
    return "", "unknown key format: pick the provider it belongs to"


def _kind(prov: str) -> str:
    return prov


def _assign(models: list[str]) -> dict:
    """Spread the models that answered over the five levels: the best on max, then strong, the lightest on the rest."""
    n = len(models)
    if not n:
        return {}
    return {"max": models[0], "strong": models[1] if n > 1 else models[0], "medium": models[min(2, n - 1)],
            "light": models[-1], "fast": models[-1]}


def connect_key(mgr, key: str, chosen: str = "") -> dict:
    key = (key or "").strip()
    prov, err = detect(key, chosen)
    if err:
        return {"ok": False, "error": err}
    tested, working, auth_fail, quota_fail = [], [], False, False
    first = ""
    for i, model in enumerate(CANDIDATES[prov]):
        pid = f"{prov}-t{i}"
        r = mgr.add(pid, prov, model=model, key_from=first) if first else mgr.add(pid, prov, model=model)
        if not r.get("ok"):
            mgr.remove(pid)
            return {"ok": False, "error": r.get("error", "could not add the provider")}
        if not first:
            mgr.set_key(pid, key)
            first = pid
        p = mgr.ping(pid)
        tested.append({"model": model, "ok": bool(p.get("ok")), "error": "" if p.get("ok") else str(p.get("error", ""))[:200]})
        if p.get("ok"):
            working.append(model)
        else:
            e = str(p.get("error", ""))
            if re.search(r"\b(401|403)\b|unauthori[sz]ed|invalid.{0,20}key|incorrect api key", e, re.I):
                auth_fail = True
                break                                   # the key itself is refused: stop, do not try the other models
            if re.search(r"\b(402|429)\b|quota|credit|rate", e, re.I):
                quota_fail = True
                break                                   # out of quota or credit: report it, do not hammer
    for i in range(len(CANDIDATES[prov])):             # the temporary test entries; the real ones are added below
        mgr.remove(f"{prov}-t{i}")
    if not working:
        why = ("the provider refused this key" if auth_fail else "no free quota or credit left on this key"
               if quota_fail else "none of the models answered")
        return {"ok": False, "provider": prov, "label": LABEL.get(prov, prov), "error": why, "tested": tested}
    plan = _assign(working)
    linked, base = [], ""
    for lv, model in plan.items():
        pid = f"{prov}-{lv}"
        r = mgr.add(pid, prov, model=model, tier=lv, key_from=base) if base else mgr.add(pid, prov, model=model, tier=lv)
        if not r.get("ok"):
            continue
        if not base:
            mgr.set_key(pid, key)
            base = pid
        linked.append({"id": pid, "level": lv, "model": model})
    if linked:
        mgr.set_default(linked[0]["id"])
        mgr.set_fallback([x["id"] for x in linked[1:]])
    return {"ok": bool(linked), "provider": prov, "label": LABEL.get(prov, prov), "linked": linked, "tested": tested}
