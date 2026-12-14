"""A real, open dataset of website requests, added to the 6 hand-written daily self-test tasks: WebGen-Bench
(https://github.com/mnluzimu/WebGen-Bench, MIT licensed), pinned to one commit and verified by the hash of the file
it is read from, so the set is frozen even if the source repository changes later.

Only the dataset's own test split is used (it was never shown to WebGen-Bench's own models while training). Each
request is matched, by a plain keyword rule (not by hand per task), to one of the studio's own checks (studio_eval.CHECKS
and pages_form): the same objective, run-it-in-a-browser measurement the 6 hand tasks use, not a hand-written answer key.
A request that matches no rule is left out: there is no reliable automatic check for it yet. Two requests per check are
kept, the first (by the dataset's own id order, so the choice is not ours to tune) a "dev" task used only to find
problems for the day's lessons, the second a held-out "test" task used, together with the hand tasks, to decide whether
the day's candidate lessons are really better (studio_evolve.py)."""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "webgen-bench-test.jsonl"

MANIFEST = {
    "source": "https://github.com/mnluzimu/WebGen-Bench",
    "license": "MIT",
    "revision": "c89e0743438e458d617cebaf7a682e0e66e41049",
    "file": "data/test.jsonl",
    "sha256": "e6451c1c5aed85ab01a15ab7c6be2bc737d4df28ca8b9ae15805a237878dee29",
    "rows": 101,
}
RAW_URL = f"https://raw.githubusercontent.com/mnluzimu/WebGen-Bench/{MANIFEST['revision']}/{MANIFEST['file']}"

# each rule tried in this order (the first match wins); word boundaries so "submit" never matches "bmi"
RULES: list[tuple[str, re.Pattern]] = [
    ("add_persist", re.compile(r"\b(to-?do|task list|checklist|bookmark|wish ?list|reading list|watch ?list|habit tracker|note-?taking|shopping list|call logging)\b", re.I)),
    ("click_changes", re.compile(r"shopping cart|add to cart|wheel of fortune|voting|cast (their|a) vote|\bpoll\b|like button|favorite|upvote|point system|score (counter|tracker)", re.I)),
    ("moves", re.compile(r"\b(2048|snake|tetris|tile[- ]based|platformer|arcade|puzzle game|simulation game|strategy game|trivia|quiz game)\b", re.I)),
    ("fill_compute", re.compile(r"\b(calculat\w*|computing task|performing calculations|budget planner|bmi calculator|tax calculator|tax estimator|cost estimator|converter|unit conversion|calculate (?:their|the) \w+ value)\b", re.I)),
    ("canvas_sort", re.compile(r"\bdashboard\b|\banalytics\b|\bchart(s)?\b|visuali[sz]ation|data visualization|compare data|sales report|sortable table", re.I)),
    ("pages_form", re.compile(r"contact form|\binquir(y|ies)\b|lead(s)? (form|generation)|subscri(be|ption) form|sign ?up form|application form|request a quote|\bbrochure\b|\bportfolio\b", re.I)),
]
PER_CHECK = 2   # dev + test, one each


def classify(row: dict) -> str | None:
    text = row.get("instruction", "") + " " + row.get("application_type", "")
    for check, rx in RULES:
        if rx.search(text):
            return check
    return None


def fetch_rows(cache: Path = CACHE, timeout: int = 30) -> list[dict]:
    """The dataset's test split, verified against the pinned hash. An empty list, and no exception, when it cannot be
    reached (offline tests, a sandbox with no access to raw.githubusercontent.com): the dataset tasks are then simply
    not added, and the 6 hand tasks still run."""
    try:
        if cache.exists():
            raw = cache.read_bytes()
        else:
            with urllib.request.urlopen(RAW_URL, timeout=timeout) as r:  # noqa: S310 - a fixed, pinned raw.githubusercontent.com URL
                raw = r.read()
        if hashlib.sha256(raw).hexdigest() != MANIFEST["sha256"]:
            print(f"studio_dataset: {RAW_URL} did not match the frozen hash; skipping the dataset tasks")
            return []
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(raw)
        return [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    except Exception as e:  # noqa: BLE001 - offline or blocked: go on without the dataset tasks
        print(f"studio_dataset: could not fetch {RAW_URL} ({e}); skipping the dataset tasks")
        return []


def build_tasks(cache: Path = CACHE) -> list[dict]:
    rows = fetch_rows(cache)
    by_check: dict[str, list[dict]] = {}
    for row in rows:
        check = classify(row)
        if check:
            by_check.setdefault(check, []).append(row)
    tasks = []
    for check in sorted(by_check):
        chosen = sorted(by_check[check], key=lambda r: r["id"])[:PER_CHECK]
        for i, row in enumerate(chosen):
            tasks.append({"id": f"wg-{row['id']}", "ask": row["instruction"], "check": check,
                          "split": "dev" if i == 0 else "test", "source": "webgen-bench"})
    return tasks


if __name__ == "__main__":
    for t in build_tasks():
        print(t["id"], t["check"], t["split"], "|", t["ask"][:90])
