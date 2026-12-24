"""Asks the relay for a real report, as the page does, and shows what came back. Also checks that a stranger is refused.

    python3 -I check.py https://nexora-ai.example.workers.dev https://page.example
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RELAY, PAGE = sys.argv[1].rstrip("/"), sys.argv[2]


def call(path: str, body: dict | None = None, origin: str = PAGE) -> tuple[int, dict]:
    request = urllib.request.Request(RELAY + path, data=json.dumps(body).encode() if body else None, headers={"Origin": origin, "Content-Type": "application/json", "User-Agent": "nexora-check"})
    try:
        with urllib.request.urlopen(request, timeout=110) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        text = error.read().decode(errors="replace")
        return error.code, json.loads(text) if text.startswith("{") else {"error": text[:200]}


expected = Path(__file__).with_name("expected.json")
wanted = set(json.loads(expected.read_text())) if expected.exists() else set()
for _ in range(24):  # a new Worker, and new keys, need a moment before they are everywhere
    try:
        code, status = call("/")
    except OSError as error:
        code, status = 0, {"error": str(error)}
    if code == 200 and wanted <= {c["by"] for c in status.get("choices", [])}:
        break
    time.sleep(5)
time.sleep(10)
print("Ready:", code, status)
code, answer = call("/think", {"prompt": "hello"}, "https://elsewhere.example")
assert code == 403, f"a stranger's page was answered: {code} {answer}"
print("Another page is refused:", code)



def talk(messages: list[dict], system: str) -> str:
    """One turn of a conversation, taken in as it is written."""
    request = urllib.request.Request(RELAY + "/talk", data=json.dumps({"system": system, "messages": messages}).encode(), headers={"Origin": PAGE, "Content-Type": "application/json", "User-Agent": "nexora-check"})
    began, first, text, who, ended = time.time(), 0.0, "", "", False
    try:
        with urllib.request.urlopen(request, timeout=110) as answer:
            for line in answer:
                said = json.loads(line)
                who = f"{said['model']} ({said['by']})" if said.get("model") else who
                first = first or (time.time() - began if said.get("t") else 0.0)
                text, ended = text + said.get("t", ""), ended or bool(said.get("end"))
    except urllib.error.HTTPError as error:
        print("A conversation: HTTP", error.code, error.read().decode(errors="replace")[:300])
        return ""
    print(f"\nA conversation: {who}, first word after {first:.1f} s, all after {time.time() - began:.1f} s, {'finished' if ended else 'broke off'}\n<<< {messages[-1]['content']}\n>>> {text.strip()[:1200]}")
    return text if ended else ""


HOW, TURNS = "You are an industrial engineer who talks like a good colleague. Answer in simple Saudi Arabic, in at most 90 words. Never say that something was measured.", ["عندي مصنع تمور فيه 40 عامل ونطلع 900 كرتون في اليوم والفرز يدوي وبطيء. وش أول شيء أسويه؟", "طيب والعمال يرفضون أي تغيير، كيف أقنعهم؟"]
said: list[dict] = []
for turn in TURNS:
    said.append({"role": "user", "content": turn})
    words = talk(said, HOW)
    assert len(re.findall(r"[\u0600-\u06ff]", words)) > 60, "no conversation in Arabic"
    said.append({"role": "assistant", "content": words})

look = Path(__file__).with_name("look.json")
if look.exists():  # a photo of a circuit board from OpenCV's samples: what does it say it is, and where are the parts?
    import base64

    with urllib.request.urlopen("https://raw.githubusercontent.com/opencv/opencv/4.x/samples/data/board.jpg", timeout=30) as photo:
        image = "data:image/jpeg;base64," + base64.b64encode(photo.read()).decode()
    started = time.time()
    code, answer = call("/see", {**json.loads(look.read_text()), "image": image, "tokens": 4000})
    print(f"\nA picture: HTTP {code} in {time.time() - started:.1f} s from {answer.get('model')} ({answer.get('by')}); not used: {answer.get('tried')}")
    assert code == 200, answer
    seen = json.loads(answer["text"])
    print(json.dumps(seen, ensure_ascii=False, indent=1)[:6000])
    assert seen["found"] and any(p["seen"] and len(p["box"]) == 4 for p in seen["parts"]), "no part was marked"

ask, good = json.loads(Path(__file__).with_name("sample.json").read_text()), 0
for service in ["", *(c["by"] for c in status["choices"])]:
    started = time.time()
    code, answer = call("/think", {**ask, "by": service})
    print(f"\n{service or 'As a visitor'}: HTTP {code} in {time.time() - started:.1f} s from {answer.get('model')} ({answer.get('by')}); not used: {answer.get('tried')}")
    if code != 200:
        continue
    story = json.loads(answer["text"])
    words = " ".join([story["title"], story["summary"]["text"], *(s["text"] for s in story["sections"])])
    assert len(re.findall(r"[\u0600-\u06ff]", words)) > 0.5 * len(re.sub(r"[\s\d.,%()]", "", words)), "the report is not in Arabic"
    good += 1
    print(story["title"], "|", story["summary"]["text"][:500])
sys.exit(0 if good else "No service wrote a report.")
