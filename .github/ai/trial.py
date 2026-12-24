"""Which models recognise things in pictures, and how well. Runs only when try.json is there. Prints no key.

    python3 -I trial.py keys.json
"""

import base64
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
KEYS, PLAN = json.loads(Path(sys.argv[1]).read_text()), json.loads((HERE / "try.json").read_text())
BASE = {"GROQ_API_KEY": "https://api.groq.com/openai/v1", "OPENROUTER_API_KEY": "https://openrouter.ai/api/v1", "NVIDIA_API_KEY": "https://integrate.api.nvidia.com/v1"}
AGENT = {"User-Agent": "nexora-check/1.0 (https://github.com/s11901963-spec/wonba)"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=40) as answer:
        return answer.read()


def picture(wanted: str) -> tuple[str, str]:
    """A photo from an address, or the first one Wikimedia Commons has for some words. It is only looked at here, not kept."""
    if not wanted.startswith("https://"):
        q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 6, "gsrsearch": f"{wanted} filetype:bitmap", "prop": "imageinfo", "iiprop": "url|mime", "iiurlwidth": 1000})
        pages = sorted(json.loads(get(f"https://commons.wikimedia.org/w/api.php?{q}"))["query"]["pages"].values(), key=lambda p: p["index"])
        wanted = next(p["imageinfo"][0]["thumburl"] for p in pages if p["imageinfo"][0]["mime"] == "image/jpeg")
    return wanted, "data:image/jpeg;base64," + base64.b64encode(get(wanted)).decode()


def ask(job: tuple) -> str:
    service, model, more, name, image = job
    if service == "GOOGLE_API_KEY":
        url, headers = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": KEYS[service]}
        body = {"systemInstruction": {"parts": [{"text": PLAN["system"]}]}, "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": image.split(",")[1]}}, {"text": PLAN["prompt"]}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": PLAN["schema"], "maxOutputTokens": 6000, **more}}
    else:
        url, headers = BASE[service] + "/chat/completions", {"Authorization": f"Bearer {KEYS[service]}"}
        body = {"model": model, "max_tokens": 5000, "messages": [{"role": "system", "content": PLAN["system"] + "\n\nAnswer with one JSON object that follows this schema:\n" + json.dumps(PLAN["schema"])}, {"role": "user", "content": [{"type": "image_url", "image_url": {"url": image}}, {"type": "text", "text": PLAN["prompt"]}]}], **more}
    head, began = f"##### {name} | {service[:-8]} {model} {json.dumps(more)[:60]}", time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **AGENT, **headers}), timeout=100) as answer:
            said = json.loads(answer.read())
    except urllib.error.HTTPError as error:
        return f"{head}\nHTTP {error.code} after {time.time() - began:.1f} s " + re.sub(r"[\w.+-]+@[\w.-]+|org[-_]\w+|user_\w+", "…", error.read().decode(errors="replace"))[:240].replace("\n", " ")
    except Exception as error:  # noqa: BLE001
        return f"{head}\n{type(error).__name__} after {time.time() - began:.1f} s"
    text = "".join(p.get("text", "") for p in ((said.get("candidates") or [{}])[0].get("content") or {}).get("parts", []) if not p.get("thought")) if service == "GOOGLE_API_KEY" else ((said.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    try:
        t = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return f"{head}\nnot readable after {time.time() - began:.1f} s: {text[:200]}"
    words = json.dumps([t.get(k) for k in ("name", "why", "use", "parts", "works", "fails", "improve", "careful", "say", "next")], ensure_ascii=False)
    share = len(re.findall(r"[\u0600-\u06ff]", words)) / max(1, len(re.findall(r"[A-Za-z\u0600-\u06ff]", re.sub(r'"(?:name|does|seen|box|state|what|sign|check)":|true|false', "", words))))
    parts = "; ".join(f"{p.get('name')}{p.get('box') or ''}{'' if p.get('seen') else ' (inside)'}" for p in t.get("parts", []))
    return f"{head}\n{time.time() - began:.1f} s, Arabic {share:.0%}\n{t.get('name')} | {t.get('english')} | {t.get('sure')} | read {t.get('read')}\nwhy: {t.get('why')}\nparts: {parts}\nsay: {t.get('say')}\nconnect: {json.dumps(t.get('connect'), ensure_ascii=False)}\nfails: {json.dumps(t.get('fails'), ensure_ascii=False)[:500]}"


pictures = {}
for wanted in PLAN["pictures"]:
    try:
        pictures[wanted[-60:]] = picture(wanted)
        print("Picture:", wanted[-60:], "=", pictures[wanted[-60:]][0], flush=True)
    except Exception as error:  # noqa: BLE001
        print("No picture for", wanted, type(error).__name__, error, flush=True)
jobs = [(s, m, (more or [{}])[0], name, image) for s, m, *more in PLAN["models"] if s in KEYS for name, (_, image) in pictures.items()]
with ThreadPoolExecutor(4) as pool:
    for line in pool.map(ask, jobs):
        print(line, "\n", flush=True)
