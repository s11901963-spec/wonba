"""Score an open model (the original weights, or with a trained adapter) on the SAME fixed items, for the model pipeline.

Suites (each item scored 0 or 1, or a fraction for code tests):
  tools      WONBA's frozen tool-choice suite (wonba/evolution/suites/tools.jsonl, all 24 items) with WONBA's real tool
             definitions: is the first tool the model calls one of the right ones?
  heldout    the held-out test split of the training data (never trained on): right first tool, and exact arguments
  reasoning  the frozen reasoning suite: the last number equals the answer
  coding     the frozen coding suite: the code passes the fixed unit tests in a separate, secret-free Python
Every item records its time and generated tokens; the run records peak memory. Greedy decoding.

  python scripts/train/eval_suites.py --model Qwen/Qwen3.5-0.8B --revision <sha> --tools-schema data/wonba_tools.json \
      --heldout data/test.jsonl --out results/eval-base.json
  ... --adapter adapter/  (the trained version)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.evolution.data_engine import TOOL_SYSTEM  # noqa: E402
from wonba.evolution.lab import _last_number, _run_python_tests, load_suite  # noqa: E402
from wonba.evolution.trainer import chat_prompt, load_model, parse_tool_call  # noqa: E402

REASONING_SYSTEM = "Solve the problem step by step, briefly. End with a last line 'ANSWER: <number>'."
CODING_SYSTEM = "You are a careful Python engineer."


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--revision", default="")
    ap.add_argument("--adapter", default="")
    ap.add_argument("--tools-schema", default="", help="WONBA's tool definitions (JSON list) for the tools suite")
    ap.add_argument("--heldout", default="", help="held-out test rows of the training data")
    ap.add_argument("--suites", default="tools,heldout,reasoning,coding")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu":
        torch.set_num_threads(max(1, os.cpu_count() or 1))
    t_load = time.time()
    tok, model, kind = load_model(args.model, torch.bfloat16 if dev == "cuda" else torch.float32, dev, args.revision or None)
    if args.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, args.adapter).merge_and_unload()
    model.config.use_cache = True
    model.eval()
    load_s = round(time.time() - t_load, 1)

    def generate(messages, tools=None, max_new=256):
        prompt = chat_prompt(tok, messages, tools)
        x = tok(prompt, return_tensors="pt", add_special_tokens=False).to(dev)
        t0 = time.time()
        with torch.no_grad():
            y = model.generate(**x, max_new_tokens=max_new, do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id)
        new = y[0][x["input_ids"].shape[1]:]
        return tok.decode(new, skip_special_tokens=False), round(time.time() - t0, 2), int(new.shape[0]), int(x["input_ids"].shape[1])

    def clean(text):
        return re.sub(r"<\|im_end\|>.*$|<\|endoftext\|>.*$", "", text, flags=re.S).strip()

    wonba_tools = json.loads(Path(args.tools_schema).read_text(encoding="utf-8")) if args.tools_schema else []
    wanted = [s.strip() for s in args.suites.split(",") if s.strip()]
    res = {"model": args.model, "revision": args.revision, "adapter": bool(args.adapter), "kind": kind, "device": dev,
           "load_seconds": load_s, "suites": {}}
    for suite in wanted:
        items = []
        if suite == "heldout":
            if not args.heldout:
                continue
            rows = [json.loads(x) for x in Path(args.heldout).read_text(encoding="utf-8").splitlines() if x.strip()]
            src = [{"id": r["id"], "row": r} for r in rows]
            sha = ""
        else:
            raw, sha = load_suite(suite)
            src = [{"id": it["id"], "it": it} for it in raw]
        if args.limit:
            src = src[:args.limit]
        t_suite = time.time()
        for k, s in enumerate(src, 1):
            note, extra = "", {}
            if suite == "tools":
                it = s["it"]
                text, sec, ntok, ptok = generate([{"role": "system", "content": TOOL_SYSTEM}, {"role": "user", "content": it["input"]}],
                                                 wonba_tools, 160)
                name, _ = parse_tool_call(clean(text))
                score = 1.0 if name in it["expect"]["tools"] else 0.0
                note = f"called {name or 'no tool'}; expected {'/'.join(it['expect']['tools'])}"
                extra = {"tag": it.get("tag", ""), "lang": it.get("lang", "")}
            elif suite == "heldout":
                r = s["row"]
                text, sec, ntok, ptok = generate(r["messages"], r["tools"], 200)
                name, a = parse_tool_call(clean(text))
                score = 1.0 if name == r["call"]["name"] else 0.0
                extra = {"args_exact": bool(score and json.dumps(a, sort_keys=True) == json.dumps(r["call"]["arguments"], sort_keys=True))}
                note = f"called {name or 'no tool'}; expected {r['call']['name']}"
            elif suite == "reasoning":
                it = s["it"]
                text, sec, ntok, ptok = generate([{"role": "system", "content": REASONING_SYSTEM}, {"role": "user", "content": it["input"]}],
                                                 None, 384)
                got = _last_number(clean(text))
                score = 1.0 if got is not None and float(got) == float(it["expect"]["number"]) else 0.0
                note = f"got {got}, expected {it['expect']['number']}"
            elif suite == "coding":
                it = s["it"]
                text, sec, ntok, ptok = generate([{"role": "system", "content": CODING_SYSTEM}, {"role": "user", "content": it["input"]}],
                                                 None, 512)
                body = clean(text)
                m = re.search(r"```(?:python)?\s*\n(.*?)```", body, re.S)
                score, note = _run_python_tests(m.group(1) if m else body, it["expect"]["tests"])
            else:
                raise SystemExit(f"unknown suite {suite}")
            items.append({"id": s["id"], "score": round(float(score), 3), "seconds": sec, "new_tokens": ntok, "prompt_tokens": ptok,
                          "answer": clean(text)[:300], "note": note, **extra})
            if k <= 2 or k % 10 == 0:
                print(f"{suite} {k}/{len(src)} score={score} {sec}s {ntok} tokens | {clean(text)[:160]!r}", flush=True)
        n = max(1, len(items))
        res["suites"][suite] = {"score": round(100 * sum(i["score"] for i in items) / n, 1), "n": len(items), "dataset_sha": sha,
                                "seconds": round(time.time() - t_suite, 1),
                                "avg_seconds": round(sum(i["seconds"] for i in items) / n, 2),
                                "new_tokens": sum(i["new_tokens"] for i in items),
                                "prompt_tokens": sum(i["prompt_tokens"] for i in items), "items": items}
        if suite == "heldout":
            res["suites"][suite]["args_exact"] = round(100 * sum(1 for i in items if i.get("args_exact")) / n, 1)
        print(json.dumps({suite: {k: v for k, v in res["suites"][suite].items() if k != "items"}}), flush=True)
    res["peak_memory_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024, 2)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
