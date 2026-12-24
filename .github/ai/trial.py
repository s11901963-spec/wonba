"""Which models hold a good conversation in Arabic, and how fast. Runs only when try.json is there. Prints no key.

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
BASE = {"GROQ_API_KEY": "https://api.groq.com/openai/v1", "OPENROUTER_API_KEY": "https://openrouter.ai/api/v1", "NVIDIA_API_KEY": "https://integrate.api.nvidia.com/v1", "CEREBRAS_API_KEY": "https://api.cerebras.ai/v1"}


def words(service: str, key: str, model: str, messages: list, more: dict, patience: float = 60) -> tuple[str, float, float]:
    """The reply as it arrives, with the seconds to its first word and to its end."""
    if service == "GOOGLE_API_KEY":
        url, headers = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse", {"x-goog-api-key": key}
        body = {"systemInstruction": {"parts": [{"text": PLAN["system"]}]}, "contents": [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]} for m in messages], "generationConfig": {"maxOutputTokens": 1800, "temperature": 0.7, **more}}
    else:
        url, headers = BASE[service] + "/chat/completions", {"Authorization": f"Bearer {key}"}
        body = {"model": model, "max_tokens": 1800, "temperature": 0.7, "stream": True, "messages": [{"role": "system", "content": PLAN["system"]}, *messages], **more}
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "nexora-ai", **headers})
    began, first, text = time.time(), 0.0, ""
    try:
        with urllib.request.urlopen(request, timeout=patience) as answer:
            for line in answer:
                if not line.startswith(b"data:") or b"[DONE]" in line:
                    continue
                try:
                    said = json.loads(line[5:])
                except ValueError:
                    continue
                piece = "".join(p.get("text", "") for p in ((said.get("candidates") or [{}])[0].get("content") or {}).get("parts", []) if not p.get("thought")) if service == "GOOGLE_API_KEY" else ((said.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if piece and not first:
                    first = time.time() - began
                text += piece
                if time.time() - began > patience:
                    break
    except urllib.error.HTTPError as error:
        return f"HTTP {error.code} " + re.sub(r"[\w.+-]+@[\w.-]+|org[-_]\w+|user_\w+", "…", error.read().decode(errors="replace"))[:200].replace("\n", " "), 0, time.time() - began
    except Exception as error:  # noqa: BLE001
        text += f" [{type(error).__name__}]"
    return text, first, time.time() - began


def one(job: list) -> str:
    service, model, more = (*job, {})[:3]
    messages, out = [], [f"##### {service[:-8]} {model}"]
    for turn in PLAN["turns"]:
        messages.append({"role": "user", "content": turn})
        text, first, whole = words(service, KEYS[service], model, messages, more)
        out.append(f"<<< {turn[:90]}\n>>> first word {first:.1f} s, all {whole:.1f} s\n{text.strip()[:1700]}")
        if not first:
            break
        messages.append({"role": "assistant", "content": text})
    return "\n".join(out)


jobs = [j for j in PLAN["jobs"] if j[0] in KEYS]
with ThreadPoolExecutor(5) as pool:
    for line in pool.map(one, jobs):
        print(line, flush=True)
