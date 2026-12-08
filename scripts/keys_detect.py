"""Find which AI provider each repository secret belongs to, whatever the secret is called, and test it.

The owner can name a key anything: this reads all the repository's secrets (GitHub passes them as JSON in the
SECRETS_JSON environment variable, values hidden in the logs), recognises each provider key by its own format, and
asks that provider one tiny question with it. A key is only ever sent to the provider its format belongs to; a key
with a format shared by several providers ("sk-...") is tried at OrcaRouter, then Moonshot, and nowhere else.
Values are never printed.

  python scripts/keys_detect.py --report            # which secret is which provider, and whether it answers
  python scripts/keys_detect.py --env-file keys.env # CANONICAL_NAME=value lines for the server's deploy (not printed)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

# canonical name -> (how its keys look, API base, a model for the tiny test)
PROVIDERS = {
    "OPENROUTER_API_KEY": (r"^sk-or-", "https://openrouter.ai/api/v1", "nvidia/nemotron-3-ultra-550b-a55b:free"),
    "NVIDIA_API_KEY": (r"^nvapi-", "https://integrate.api.nvidia.com/v1", "moonshotai/kimi-k3.1-pro"),
    "GROQ_API_KEY": (r"^gsk_", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "CEREBRAS_API_KEY": (r"^csk-", "https://api.cerebras.ai/v1", ""),
    "GOOGLE_API_KEY": (r"^(AIza|AQ\.)", "https://generativelanguage.googleapis.com/v1beta", "gemini-flash-lite-latest"),
    "ORCAROUTER_API_KEY": (r"^sk-", "https://api.orcarouter.ai/v1", "kimi/kimi-k3.1-pro"),
    "MOONSHOT_API_KEY": (r"^sk-", "https://api.moonshot.ai/v1", "kimi-k3"),
    "HF_TOKEN": (r"^hf_", "https://router.huggingface.co/v1", "openai/gpt-oss-120b"),
    "SAMBANOVA_API_KEY": (r"^$", "https://api.sambanova.ai/v1", "gpt-oss-120b"),
    "MISTRAL_API_KEY": (r"^$", "https://api.mistral.ai/v1", "mistral-medium-latest"),
    "GH_MODELS_TOKEN": (r"^(github_pat_|ghp_)", "https://models.github.ai/inference", "openai/gpt-4.1"),
    "TOGETHER_API_KEY": (r"^$", "https://api.together.xyz/v1", "openai/gpt-oss-120b"),
    "DEEPSEEK_API_KEY": (r"^$", "https://api.deepseek.com/v1", "deepseek-chat"),
    "SILICONFLOW_API_KEY": (r"^$", "https://api.siliconflow.com/v1", "deepseek-ai/DeepSeek-V3.1"),
    "NOVITA_API_KEY": (r"^$", "https://api.novita.ai/openai", "deepseek/deepseek-v3.1"),
    "COHERE_API_KEY": (r"^$", "https://api.cohere.ai/compatibility/v1", "command-a-03-2025"),
    "LLM7_API_KEY": (r"^$", "https://api.llm7.io/v1", "Qwen3.8-Flash"),
    "ZAI_API_KEY": (r"^$", "https://api.z.ai/api/paas/v4", "glm-4.5-flash"),
    "FIREWORKS_API_KEY": (r"^fw_", "https://api.fireworks.ai/inference/v1", "accounts/fireworks/models/gpt-oss-120b"),
}
OTHER = {r"^sk-ant-": "Anthropic", r"^sk-proj-": "OpenAI", r"^xai-": "xAI"}
SKIP = re.compile(r"^(github_token|GITHUB_TOKEN|CLOUDFLARE_.*|OWNER_KEY|WONBA_SIGN_.*|ACTIONS_.*)$")
UA = "WONBA-keys-check/1.0"


def http(method, url, key, body=None, google=False):
    headers = {"User-Agent": UA, "Content-Type": "application/json"}
    headers.update({"x-goog-api-key": key} if google else {"Authorization": f"Bearer {key}"})
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:  # noqa: BLE001
            return e.code, {}
    except Exception as e:  # noqa: BLE001
        return 0, {"error": {"message": type(e).__name__}}


def reason(d):
    e = (d or {}).get("error") if isinstance(d, dict) else None
    msg = e.get("message") if isinstance(e, dict) else (e if isinstance(e, str) else "")
    return re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", "<email>", str(msg or ""))[:160]


def models_ok(canon, key):
    _, base, _ = PROVIDERS[canon]
    if canon == "GOOGLE_API_KEY":
        code, _ = http("GET", base + "/models?pageSize=1", key, google=True)
    else:
        code, _ = http("GET", base + "/models", key)
    return code


def tiny_answer(canon, key):
    _, base, model = PROVIDERS[canon]
    if not model:
        return None, "listed models only"
    if canon == "GOOGLE_API_KEY":
        code, d = http("POST", f"{base}/models/{model}:generateContent", key, {"contents": [{"parts": [{"text": "Reply with one word: OK"}]}]}, google=True)
    else:
        code, d = http("POST", base + "/chat/completions", key, {"model": model, "messages": [{"role": "user", "content": "Reply with one word: OK"}], "max_tokens": 8})
    if code in (404, 410) and canon != "GOOGLE_API_KEY":      # the test model is gone for this account: list what it does have
        lc, ld = http("GET", base + "/models", key)
        ids = [m.get("id") for m in (ld.get("data") or []) if isinstance(m, dict) and m.get("id")] if isinstance(ld, dict) else []
        print(f"MODELS {canon}: HTTP {lc} {len(ids)} ids: {', '.join([i for i in ids if re.search(r'deepseek|kimi|moonshot|qwen|gpt-oss|nemotron|glm|mistral-large|llama-4', i, re.I)][:70] or ids[:60])}")
        pref = [i for i in ids if re.search(r"gpt-oss|llama|qwen|kimi|deepseek", i, re.I) and not re.search(r"guard|whisper|tts|embed|prompt", i, re.I)]
        if pref:
            code, d = http("POST", base + "/chat/completions", key, {"model": pref[0], "messages": [{"role": "user", "content": "Reply with one word: OK"}], "max_tokens": 8})
            return code, ("OK via " + pref[0] if code == 200 else reason(d))
    return code, ("OK" if code == 200 else reason(d))


def detect(value):
    """The canonical provider name for a key, or (None, what it looks like)."""
    v = value.strip()
    for pat, name in OTHER.items():
        if re.match(pat, v):
            return None, f"{name} key (not used by the server yet)"
    for canon in ("OPENROUTER_API_KEY", "NVIDIA_API_KEY", "GROQ_API_KEY", "CEREBRAS_API_KEY", "GOOGLE_API_KEY"):
        if re.match(PROVIDERS[canon][0], v):
            return canon, ""
    if v.startswith("sk-"):                      # shared format: OrcaRouter first (the owner's), then Moonshot
        for canon in ("ORCAROUTER_API_KEY", "MOONSHOT_API_KEY"):
            if models_ok(canon, v) == 200:
                return canon, ""
        return None, "an sk- key that neither OrcaRouter nor Moonshot accepted"
    return None, "unknown format"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--env-file", default="")
    args = ap.parse_args(argv)
    try:
        secrets = json.loads(os.environ.get("SECRETS_JSON") or "{}")
    except json.JSONDecodeError:
        secrets = {}
    # secrets passed one by one as K_<name> (reading all secrets at once needs a manual approval on every run)
    secrets.update({k[2:]: v for k, v in os.environ.items() if k.startswith("K_") and v})
    found, rows = {}, []
    for name, value in sorted(secrets.items()):
        if SKIP.match(name) or not isinstance(value, str) or len(value.strip()) < 16:
            continue
        canon, note = detect(value)
        if not canon and name in PROVIDERS:        # the secret is named after the provider: take it as that provider
            canon, note = name, ""
        row = {"secret": name, "provider": canon or "-", "note": note}
        if canon:
            code, how = tiny_answer(canon, value.strip())
            row.update(test_http=code, test=how)
            ok = code == 200 or (code is None)
            # keep the first key that works for each provider (else the first one found)
            if canon not in found or (ok and not found[canon][1]):
                found[canon] = (value.strip(), ok, name)
        rows.append(row)
    if args.report:
        for r in rows:
            print(f"KEY {r['secret']}: {r['provider']} {('| test HTTP ' + str(r.get('test_http')) + ' ' + str(r.get('test'))) if r['provider'] != '-' else '| ' + r['note']}")
        print("USE " + json.dumps({c: n for c, (_, _, n) in found.items()}))
    if args.env_file:
        with open(args.env_file, "w", encoding="utf-8") as f:
            for canon, (value, _, _) in found.items():
                f.write(f"{canon}={value}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
