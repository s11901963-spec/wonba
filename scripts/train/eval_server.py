"""Does teaching by example help the live model? The same unseen screen steps go to the WONBA server's level
(Kimi on max/strong) twice: without examples, and with the 3 most similar proven examples (exactly what the app sends).

  WONBA_TOKEN=... python scripts/train/eval_server.py --level strong --n 40 --out shots/kimi-eval.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import judge  # noqa: E402
from make_dataset import example  # noqa: E402
from wonba.control.computer import SYSTEM, parse_action, pick_examples, seed_examples  # noqa: E402

UA = "WONBA-eval/1.0 (+https://s11901963-spec.github.io/wonba/)"


def ask(api: str, token: str, level: str, messages: list) -> tuple[str, float]:
    body = json.dumps({"model": f"wonba-{level}", "messages": messages, "temperature": 0.1, "max_tokens": 600}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": UA}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    t0 = time.time()
    for attempt in range(3):
        try:
            req = urllib.request.Request(api + "/api/chat", data=body, headers=headers)
            j = json.loads(urllib.request.urlopen(req, timeout=180).read())
            return (j.get("choices") or [{}])[0].get("message", {}).get("content") or "", time.time() - t0
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode("utf-8", "replace")
            if e.code in (429, 502, 503, 504) and attempt < 2 and "اليومي" not in msg:
                time.sleep(5 * (attempt + 1))
                continue
            return f"HTTP {e.code}: {msg}", time.time() - t0
        except Exception as e:  # noqa: BLE001
            if attempt < 2:
                time.sleep(5)
                continue
            return f"ERROR {e}", time.time() - t0
    return "", time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="")
    ap.add_argument("--level", default="strong")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=2024)
    ap.add_argument("--shots", type=int, default=3)
    ap.add_argument("--out", default="shots/kimi-eval.json")
    args = ap.parse_args()
    api = args.api or json.loads(urllib.request.urlopen(
        "https://raw.githubusercontent.com/s11901963-spec/wonba/main/site/server.json", timeout=20).read())["api"]
    token = os.environ.get("WONBA_TOKEN", "")
    r = random.Random(args.seed)
    items = [example(r) for _ in range(args.n)]
    pool = seed_examples()
    res = {"level": args.level, "n": len(items), "without": [], "with": []}
    for i, e in enumerate(items, 1):
        user = e["messages"][1]["content"]
        gold = json.loads(e["messages"][2]["content"])
        base = [{"role": "system", "content": SYSTEM}]
        shots = []
        for pair in pick_examples(user, pool, args.shots):
            shots += [{"role": "user", "content": "(example)\n" + pair[0]["content"]}, dict(pair[1])]
        for name, msgs in (("without", base + [{"role": "user", "content": user}]),
                           ("with", base + shots + [{"role": "user", "content": user}])):
            text, secs = ask(api, token, args.level, msgs)
            j = judge(parse_action(text), gold)
            res[name].append({"scenario": e["scenario"], "seconds": round(secs, 1), "answer": text[:300], **j})
            time.sleep(1)
        print(f"{i}/{len(items)} without={sum(x['full'] for x in res['without'])} with={sum(x['full'] for x in res['with'])}", flush=True)
    for name in ("without", "with"):
        rows = res[name]
        n = max(1, len(rows))
        res[name + "_score"] = {"valid_json": round(sum(x["valid"] for x in rows) / n, 3),
                                "right_action": round(sum(x["action"] for x in rows) / n, 3),
                                "fully_right": round(sum(x["full"] for x in rows) / n, 3),
                                "errors": sum(1 for x in rows if x["answer"].startswith(("HTTP", "ERROR"))),
                                "avg_seconds": round(sum(x["seconds"] for x in rows) / n, 1)}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"without": res["without_score"], "with": res["with_score"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
