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


for turn in range(12):  # a new Worker needs a moment before its address answers
    try:
        code, status = call("/")
    except OSError as error:
        code, status = 0, {"error": str(error)}
    if code == 200:
        break
    time.sleep(5)
print("Ready:", code, status)
code, answer = call("/think", {"prompt": "hello"}, "https://elsewhere.example")
assert code == 403, f"a stranger's page was answered: {code} {answer}"
print("Another page is refused:", code)
started = time.time()
code, answer = call("/think", json.loads(Path(__file__).with_name("sample.json").read_text()))
print(f"A report: HTTP {code} in {time.time() - started:.1f} s from {answer.get('model')} ({answer.get('by')}); left today: {answer.get('left')}")
if code != 200:
    sys.exit(f"No report: {answer}")
story = json.loads(answer["text"])
words = " ".join([story["title"], story["summary"]["text"], *(s["text"] for s in story["sections"])])
assert len(re.findall(r"[\u0600-\u06ff]", words)) > 0.5 * len(re.sub(r"[\s\d.,%()]", "", words)), "the report is not in Arabic"
print(json.dumps(story, ensure_ascii=False, indent=1))
