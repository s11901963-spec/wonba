"""Which models of each service write a good Arabic report, and how fast. Runs only when try.json is there. Prints no key.

    python3 -I trial.py keys.json
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
KEYS, PLAN = json.loads(Path(sys.argv[1]).read_text()), json.loads((HERE / "try.json").read_text())
ASK = json.loads((HERE / "sample.json").read_text())
BASE = {"GROQ_API_KEY": "https://api.groq.com/openai/v1", "OPENROUTER_API_KEY": "https://openrouter.ai/api/v1", "NVIDIA_API_KEY": "https://integrate.api.nvidia.com/v1", "CEREBRAS_API_KEY": "https://api.cerebras.ai/v1"}


def call(url: str, headers: dict, body: dict | None = None, patience: float = 75) -> tuple[int, dict | str]:
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json", "User-Agent": "nexora-ai", **headers})
    try:
        with urllib.request.urlopen(request, timeout=patience) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        return error.code, re.sub(r"[\w.+-]+@[\w.-]+|org[-_]\w+|user_\w+", "…", error.read().decode(errors="replace"))[:260].replace("\n", " ")
    except Exception as error:  # noqa: BLE001
        return 0, type(error).__name__


def one(job: tuple[str, str]) -> str:
    service, model = job
    key, started = KEYS[service], time.time()
    if service == "GOOGLE_API_KEY":
        body = {"systemInstruction": {"parts": [{"text": ASK["system"]}]}, "contents": [{"role": "user", "parts": [{"text": ASK["prompt"]}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": ASK["schema"], "maxOutputTokens": 4000, "thinkingConfig": {"thinkingLevel": "low"}}}  # fmt: skip
        code, said = call(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key}, body)
        text = "".join(p.get("text", "") for p in (said.get("candidates") or [{}])[0].get("content", {}).get("parts", []) if not p.get("thought")) if isinstance(said, dict) else ""
    else:
        hint = f"{ASK['system']}\n\nAnswer with one JSON object that follows this schema, and nothing else:\n{json.dumps(ASK['schema'])}"
        body = {"model": model, "max_tokens": 4000, "messages": [{"role": "system", "content": hint}, {"role": "user", "content": ASK["prompt"]}]}
        code, said = call(BASE[service] + "/chat/completions", {"Authorization": f"Bearer {key}"}, body)
        text = ((said.get("choices") or [{}])[0].get("message") or {}).get("content") or "" if isinstance(said, dict) else ""
    took = f"{time.time() - started:.1f} s"
    try:
        story = json.loads(text[text.index("{") : text.rindex("}") + 1])
        return f"OK   {service[:-8]} {model}: {took}\n     {story['title']} | {story['summary']['text'][:330]}"
    except (ValueError, KeyError, TypeError):
        return f"FAIL {service[:-8]} {model}: HTTP {code} in {took} {said if isinstance(said, str) else text[:120]!r}"


if "OPENROUTER_API_KEY" in KEYS:
    code, listed = call("https://openrouter.ai/api/v1/models", {})
    free = [m["id"] for m in listed.get("data", []) if m["id"].endswith(":free")] if isinstance(listed, dict) else []
    print("Free on OpenRouter:", ", ".join(free) or code)
    PLAN += [["OPENROUTER_API_KEY", m] for m in free if re.search(r"gpt-oss-120b|gemma-4-31b|nemotron-3\.5|nemotron-3-super|qwen3\.[5-9]|llama-3\.3-70b|glm-|deepseek|kimi", m)][:7]
jobs = [(s, m) for s, m in PLAN if s in KEYS]
with ThreadPoolExecutor(6) as pool:
    for line in pool.map(one, jobs):
        print(line, flush=True)
