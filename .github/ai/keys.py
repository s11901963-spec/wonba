"""Finds the AI keys among this repository's secrets, whatever they are called, and writes the usable ones for the relay.

A key is recognised by its form, or by its name where a service has no form of its own. It is only ever sent to the service
it belongs to. Values are never printed: the log shows names of services and whether they answered.

    ALL='{"NAME": "value"}' python3 -I keys.py keys.json
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

# the name the relay uses: (how a key looks, words in a secret's name, how to ask for the list of models)
FREE = {
    "GOOGLE_API_KEY": (r"(AIza[\w-]{30,}|AQ\.[\w.-]{20,})", r"GOOGLE|GEMINI", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"),
    "GROQ_API_KEY": (r"gsk_\w{20,}", r"GROQ", "https://api.groq.com/openai/v1/models"),
    "CEREBRAS_API_KEY": (r"csk-\w{20,}", r"CEREBRAS", "https://api.cerebras.ai/v1/models"),
    "OPENROUTER_API_KEY": (r"sk-or-[\w-]{20,}", r"OPENROUTER", "https://openrouter.ai/api/v1/key"),
    "NVIDIA_API_KEY": (r"nvapi-[\w-]{20,}", r"NVIDIA|NVAPI", "https://integrate.api.nvidia.com/v1/models"),
}
SERVICE = {"GOOGLE_API_KEY": "Google", "GROQ_API_KEY": "Groq", "CEREBRAS_API_KEY": "Cerebras", "OPENROUTER_API_KEY": "OpenRouter", "NVIDIA_API_KEY": "NVIDIA"}
# Recognised and left alone: these take money for every answer, or are not needed.
OTHER = {r"sk-ant-": "Anthropic", r"sk-(proj|svcacct)-": "OpenAI", r"xai-": "xAI", r"hf_": "Hugging Face", r"fw_": "Fireworks"}
NAMED = r"ORCA|MOONSHOT|KIMI|DEEPSEEK|TOGETHER|SILICONFLOW|NOVITA|COHERE|MISTRAL|SAMBANOVA|ZAI|LLM7|FIREWORKS|OPENAI|ANTHROPIC|HF_TOKEN"
NOT_AI = r"(?i)github_token|CLOUDFLARE|OWNER|SIGN|ACTIONS_|GH_|PROXY|RUNPOD"


def ask(service: str, key: str) -> tuple[int, dict]:
    headers = {"User-Agent": "nexora-ai", **({"x-goog-api-key": key} if service == "GOOGLE_API_KEY" else {"Authorization": f"Bearer {key}"})}
    try:
        with urllib.request.urlopen(urllib.request.Request(FREE[service][2], headers=headers), timeout=30) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, {}
    except Exception:  # noqa: BLE001
        return 0, {}


def main() -> int:
    everything, chosen, others = json.loads(os.environ.get("ALL") or "{}"), {}, set()
    for name, value in sorted(everything.items()):
        value = str(value or "").strip().strip("\"'")
        if not value or re.search(NOT_AI, name):
            continue
        service = next((s for s, (form, _, _) in FREE.items() if re.fullmatch(form, value)), None)
        if service is None:
            word = re.search(NAMED, name.upper())
            others.add(next((who for form, who in OTHER.items() if re.match(form, value)), word[0].title() if word else "a service I do not know"))
            continue
        if service in chosen:
            continue
        started = time.time()
        code, found = ask(service, value)
        models = [str(m.get("id") or m.get("name", "")).removeprefix("models/") for m in found.get("data", found.get("models", [])) if isinstance(m, dict)] if isinstance(found.get("data", found.get("models")), list) else []
        good = [m for m in models if re.search(r"gemini-.*flash|gpt-oss|qwen3|kimi-k3|glm-5|nemotron-3|gemma-4|llama-4", m) and not re.search(r"image|tts|live|audio|embed|guard|safeguard", m)]
        print(f"{service}: {'works' if code == 200 else f'refused (HTTP {code})'} in {time.time() - started:.1f} s{'; models: ' + ', '.join(good[:24]) if good else ''}")
        if code == 200:
            chosen[service] = value
    print("Also there, not used:", ", ".join(sorted(others)) or "nothing")
    with open(os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(chosen, file)
    print("For the relay:", ", ".join(chosen) or "no key, only Cloudflare's own free model")
    with open("expected.json", "w") as file:  # names only, so that the check knows when the keys have arrived
        json.dump([SERVICE[c] for c in chosen], file)
    if os.path.exists("try.json"):  # once, when the models are to be compared
        import subprocess

        sys.stdout.flush()
        subprocess.run([sys.executable, "-I", "trial.py", sys.argv[1]], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
