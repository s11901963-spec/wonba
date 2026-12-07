"""Daily score of all five levels on the live server: the same unseen screen steps (new each day) to every level;
appends today's numbers to the history and draws the day-by-day chart.

  WONBA_TOKEN=... python scripts/train/levels_daily.py --history shots/levels-history.json --n 15
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_server import ask, judge  # noqa: E402
from make_dataset import example  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.control.computer import SYSTEM, parse_action  # noqa: E402

LEVELS = ["max", "strong", "medium", "light", "fast"]
AR = {"max": "Max", "strong": "Strong", "medium": "Medium", "light": "Light", "fast": "Fast"}


def main():
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default="shots/levels-history.json")
    ap.add_argument("--n", type=int, default=15)
    args = ap.parse_args()
    api = json.loads(urllib.request.urlopen(
        "https://raw.githubusercontent.com/s11901963-spec/wonba/main/site/server.json", timeout=20).read())["api"]
    token = os.environ.get("WONBA_TOKEN", "")
    day = time.strftime("%Y-%m-%d", time.gmtime())
    r = random.Random(day)                              # new steps every day, the same for every level
    items = [example(r) for _ in range(args.n)]
    today = {"day": day, "n": len(items), "levels": {}}
    for lv in LEVELS:
        full = action = valid = errors = 0
        secs = []
        for e in items:
            text, s = ask(api, token, lv, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": e["messages"][1]["content"]}])
            j = judge(parse_action(text), json.loads(e["messages"][2]["content"]))
            full, action, valid = full + j["full"], action + j["action"], valid + j["valid"]
            errors += text.startswith(("HTTP", "ERROR", "BACKUP"))
            secs.append(s)
            time.sleep(0.5)
        n = max(1, len(items))
        today["levels"][lv] = {"fully_right": round(100 * full / n, 1), "right_action": round(100 * action / n, 1),
                               "valid": round(100 * valid / n, 1), "errors": errors, "avg_seconds": round(sum(secs) / n, 1),
                               "working": errors < n}
        print(lv, today["levels"][lv], flush=True)
    hist_p = Path(args.history)
    hist = json.loads(hist_p.read_text(encoding="utf-8")) if hist_p.exists() else []
    hist = [h for h in hist if h.get("day") != day] + [today]
    hist_p.parent.mkdir(parents=True, exist_ok=True)
    hist_p.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(9, 4.5), dpi=120)
    days = [h["day"][5:] for h in hist]
    for lv in LEVELS:
        ax.plot(days, [h["levels"].get(lv, {}).get("fully_right") for h in hist], marker="o", label=AR[lv])
    ax.set_ylim(0, 105)
    ax.set_ylabel("% fully right (unseen screen steps)")
    ax.set_title("WONBA levels, day by day")
    ax.legend(frameon=False, ncol=5, loc="lower center")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(hist_p.with_name("levels-chart.png"))
    print(json.dumps(today, indent=1))


if __name__ == "__main__":
    main()
