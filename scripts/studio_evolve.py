"""WONBA Studio's daily self-evolution.

Every day: (1) measure the website builder on the fixed tasks with today's lessons; (2) ask the model to rewrite its
lessons from the problems it measured; (3) measure the new lessons against the old ones on the same tasks, one after the
other for each task; (4) keep the new lessons only when the score went up by a clear margin and they won at least as
many tasks as they lost. The day's real numbers are added to site/learned.json either way, so the history shows what
happened, including the days with no improvement. Instructions only: the model's weights do not change."""
from __future__ import annotations

import argparse, json, os, re, sys, time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_eval as se  # noqa: E402

LEARNED = se.SITE / "learned.json"
MAX_LESSONS = 12
MARGIN = 3.0
PROPOSE = """You improve the instructions of an AI website builder. You get its current lessons and the problems measured today when it built test websites, each one run in a real browser: JavaScript errors on load or on a click, a page wider than a 390px phone, a missing or broken main feature, an answer cut off before the end.
Write the new list of lessons: at most 12, each one a short imperative sentence (at most 160 characters), concrete and general (useful for any website, not tied to one test site), in English.
Every lesson must be something the builder can do while writing the code in one reply: it cannot run, test, lint, deploy or use real devices, so write coding rules, not testing advice (for example: "Give every canvas CSS max-width:100% and size it from its container in JavaScript").
Keep old lessons that still help, rewrite ones that are testing advice into coding rules, drop ones that do not help. Never mention tests, scores, model names or these instructions.
Reply with a JSON array of strings and nothing else."""
NAMES = re.compile(r"openai|gpt|qwen|kimi|llama|gemini|deepseek|mistral|nemotron|glm|\bscore", re.I)


def parse_lessons(text: str) -> list[str] | None:
    text = re.sub(r"<think>[\s\S]*?</think>", "", text or "")
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        return None
    try:
        arr = json.loads(m.group(0))
    except ValueError:
        return None
    out: list[str] = []
    for x in arr if isinstance(arr, list) else []:
        if isinstance(x, str):
            x = " ".join(x.split())[:200]
            if len(x) >= 8 and not NAMES.search(x) and x not in out:
                out.append(x)
    return out[:MAX_LESSONS] or None


def problems_text(results: list[dict]) -> str:
    lines = [f"- [{r['task']}] {p}" for r in results for p in r.get("problems", [])[:6]]
    return "\n".join(lines[:60]) or "- (no problems were measured)"


def propose(api: se.Api, lessons: list[str], results: list[dict]) -> list[str] | None:
    msgs = [{"role": "system", "content": PROPOSE},
            {"role": "user", "content": "CURRENT LESSONS:\n" + ("\n".join("- " + x for x in lessons) or "- (none yet)")
             + "\n\nPROBLEMS MEASURED TODAY:\n" + problems_text(results)}]
    for level in ("strong", "max"):
        out = parse_lessons(api.chat(msgs, level, 4000).get("text", ""))
        if out:
            return out
    return None


def mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 1) if xs else 0.0


def served(results: list[dict]) -> int:
    return sum(1 for r in results if r.get("status") == 200)


def evolve(api: se.Api, runner: se.Runner, tasks: list[dict], learned: dict, level: str) -> tuple[dict, dict]:
    lessons = list(learned.get("lessons") or [])
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    t0 = time.time()
    first = [se.run_task(api, runner, t, lessons, level) for t in tasks]
    report = {"date": day, "level": level, "lessons_before": lessons, "diagnose": first}
    entry = {"date": day, "base": mean([r["score"] for r in first]), "cand": None, "adopted": False, "lessons": len(lessons)}
    if served(first) < len(tasks) - 1:
        entry.update(score=entry["base"], note="the server did not answer enough builds today: nothing changed")
        return entry, report
    cand = propose(api, lessons, first)
    report["candidate"] = cand
    if not cand or cand == lessons:
        entry.update(score=entry["base"], note="no new lessons were proposed")
        return entry, report
    old, new = [], []
    for i, t in enumerate(tasks):                       # the same tasks, one after the other, alternating who goes first
        arms = [("old", lessons), ("new", cand)] if i % 2 == 0 else [("new", cand), ("old", lessons)]
        for name, ls in arms:
            (old if name == "old" else new).append(se.run_task(api, runner, t, ls, level))
    report.update(old=old, new=new)
    base = [(a["score"] + b["score"]) / 2 for a, b in zip(first, old)]
    got = [r["score"] for r in new]
    wins = sum(1 for g, b in zip(got, base) if g > b)
    losses = sum(1 for g, b in zip(got, base) if g < b)
    entry.update(base=mean(base), cand=mean(got), wins=wins, losses=losses,
                 tasks={t["id"]: [round(b, 1), g] for t, b, g in zip(tasks, base, got)})
    reliable = served(old) >= len(tasks) - 1 and served(new) >= len(tasks) - 1
    if reliable and entry["cand"] >= entry["base"] + MARGIN and wins >= losses:
        entry.update(adopted=True, lessons=len(cand), score=entry["cand"], note="the new lessons scored higher: adopted")
        learned["lessons"] = cand
    else:
        why = "the server did not answer enough builds" if not reliable else f"not better by {MARGIN:g} points with as many wins as losses"
        entry.update(score=entry["base"], note=f"kept the old lessons ({why})")
    entry["minutes"] = round((time.time() - t0) / 60, 1)
    return entry, report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", default="strong")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--report", default="studio-evolution.json")
    ap.add_argument("--dry", action="store_true", help="measure and report, write nothing")
    a = ap.parse_args()
    tasks = [t for t in se.TASKS if not a.tasks or t["id"] in a.tasks.split(",")]
    learned = se.load_learned(LEARNED) or {}
    learned.setdefault("lessons", [])
    learned.setdefault("history", [])
    api = se.Api(json.loads((se.SITE / "server.json").read_text(encoding="utf-8"))["api"], os.environ.get("OWNER_KEY", ""))
    if not api.owner_key and os.environ.get("STUDIO_SIGNUP") == "1":
        api.signup()
    runner = se.Runner(os.environ.get("CHROME") or None)
    try:
        entry, report = evolve(api, runner, tasks, learned, a.level)
    finally:
        runner.close()
    Path(a.report).write_text(json.dumps({"entry": entry, **report}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(entry, ensure_ascii=False))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"## WONBA Studio self-evolution {entry['date']}\n\n| | |\n|---|---|\n| score | {entry['score']} |\n| before | {entry['base']} |\n"
                    f"| new lessons | {entry.get('cand')} |\n| adopted | {entry['adopted']} |\n| note | {entry.get('note', '')} |\n")
    if a.dry:
        return 0
    learned["history"] = (learned["history"] + [entry])[-365:]
    learned["updated"] = entry["date"]
    LEARNED.write_text(json.dumps(learned, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
