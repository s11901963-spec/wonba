"""Ask the trained model, running in llama.cpp's server (what the WONBA app uses for local models), a few unseen
steps; checks it answers valid steps. Usage: python scripts/train/test_gguf.py http://127.0.0.1:8080 data/train/test.jsonl out.json"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.control.computer import parse_action  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import judge  # noqa: E402


def main():
    url, data, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    rows = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines() if line.strip()][:12]
    got = []
    for r in rows:
        body = {"messages": r["messages"][:-1], "temperature": 0, "max_tokens": 200,
                "chat_template_kwargs": {"enable_thinking": False}}
        req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        text = json.loads(urllib.request.urlopen(req, timeout=300).read())["choices"][0]["message"]["content"] or ""
        j = judge(parse_action(text), json.loads(r["messages"][-1]["content"]))
        got.append({"scenario": r.get("scenario"), "answer": text[:300], **j})
    res = {"runs_in_llama_cpp": True, "asked": len(got), "valid_json": sum(g["valid"] for g in got),
           "fully_right": sum(g["full"] for g in got), "samples": got[:4]}
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
