"""Score a model on WONBA screen-control steps it has not seen: does it answer with one valid JSON step, the right
action, and the right target/text/keys? Greedy decoding, the same prompt the app sends.

  python scripts/train/evaluate.py --model Qwen/Qwen3.5-0.8B --data data/train/test.jsonl --out shots/eval-base.json
  python scripts/train/evaluate.py --model Qwen/Qwen3.5-0.8B --adapter out/model/adapter --out shots/eval-tuned.json
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.control.computer import parse_action  # noqa: E402
from wonba.control.desktop import norm_text  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_lora import chat_prompt, load_model  # noqa: E402


def as_id(t):
    if isinstance(t, bool):
        return None
    if isinstance(t, (int, float)):
        return int(t)
    if isinstance(t, str):
        m = re.search(r"\d+", t)
        return int(m.group()) if m else norm_text(t)
    if isinstance(t, dict):
        return as_id(t.get("id")) if "id" in t else (t.get("x"), t.get("y"))
    return None


def keys(k):
    return re.sub(r"\s+", "", str(k or "").lower()).replace("control", "ctrl").replace("return", "enter").replace("esc", "escape").replace("escapeape", "escape")


def judge(pred: dict | None, gold: dict) -> dict:
    if pred is None:
        return {"valid": False, "action": False, "full": False}
    a = pred.get("action") == gold["action"]
    full = a
    g = gold["action"]
    if a and g in ("click", "double_click", "right_click", "move"):
        full = as_id(pred.get("target")) == as_id(gold.get("target"))
    elif a and g == "type":
        full = norm_text(str(pred.get("text", ""))) == norm_text(str(gold.get("text", ""))) and \
            (gold.get("target") is None or as_id(pred.get("target")) == as_id(gold.get("target")))
    elif a and g == "key":
        full = keys(pred.get("keys")) == keys(gold.get("keys"))
    elif a and g == "open_app":
        full = str(gold.get("app", "")).lower() in str(pred.get("app", "")).lower()
    return {"valid": True, "action": a, "full": bool(full)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--data", default="data/train/test.jsonl")
    ap.add_argument("--out", default="shots/eval.json")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-new", type=int, default=200)
    ap.add_argument("--adapter", default="", help="a LoRA adapter folder to put on the model (the trained version)")
    ap.add_argument("--name", default="", help="name in the report")
    ap.add_argument("--save-merged", default="", help="also save the model with the adapter merged into this folder")
    args = ap.parse_args()

    import os

    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu":
        torch.set_num_threads(max(1, os.cpu_count() or 1))
    tok, model, kind = load_model(args.model, torch.bfloat16 if dev == "cuda" else torch.float32, dev)
    if args.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, args.adapter).merge_and_unload()
        if args.save_merged:
            model.save_pretrained(args.save_merged, safe_serialization=True)
            tok.save_pretrained(args.save_merged)
    model.config.use_cache = True
    model.eval()
    rows = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[:args.limit]
    per = collections.defaultdict(lambda: collections.Counter())
    total = collections.Counter()
    samples, t0 = [], time.time()
    for i, r in enumerate(rows, 1):
        msgs = r["messages"]
        prompt = chat_prompt(tok, msgs[:-1])
        if i == 1:
            print("prompt ends with:", repr(prompt[-120:]), flush=True)
        x = tok(prompt, return_tensors="pt", add_special_tokens=False).to(dev)
        with torch.no_grad():
            y = model.generate(**x, max_new_tokens=args.max_new, do_sample=False,
                               pad_token_id=tok.pad_token_id or tok.eos_token_id)
        text = tok.decode(y[0][x["input_ids"].shape[1]:], skip_special_tokens=True)
        gold = json.loads(msgs[-1]["content"])
        j = judge(parse_action(text), gold)
        for k, v in j.items():
            total[k] += int(v)
            per[r.get("scenario", "?")][k] += int(v)
        total["n"] += 1
        per[r.get("scenario", "?")]["n"] += 1
        if len(samples) < 12:
            samples.append({"scenario": r.get("scenario"), "gold": gold, "answer": text[:400], **j})
        if i <= 2:
            print("answer:", repr(text[:300]), "| gold:", json.dumps(gold, ensure_ascii=False)[:200], flush=True)
        if i % 10 == 0:
            print(f"{i}/{len(rows)} full={total['full'] / total['n']:.2f} ({(time.time() - t0) / i:.1f} s each)", flush=True)
    n = max(1, total["n"])
    res = {"model": args.name or (args.model + (" + " + args.adapter if args.adapter else "")), "base": args.model,
           "trained": bool(args.adapter), "kind": kind, "n": total["n"], "valid_json": round(total["valid"] / n, 3),
           "right_action": round(total["action"] / n, 3), "fully_right": round(total["full"] / n, 3),
           "seconds_per_answer": round((time.time() - t0) / n, 1),
           "by_scenario": {k: round(v["full"] / max(1, v["n"]), 2) for k, v in sorted(per.items())}, "samples": samples}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("model", "n", "valid_json", "right_action", "fully_right", "seconds_per_answer")}), flush=True)


if __name__ == "__main__":
    main()
