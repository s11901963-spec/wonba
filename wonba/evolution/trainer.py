"""(Packaged copy used by the Evolution lab.) LoRA training of an open model on WONBA's screen-control steps (works on CPU; uses a GPU when there is one).
Only the answer tokens are learned (the screen text is context). Saves the adapter and a merged model.

  python scripts/train/train_lora.py --base Qwen/Qwen3-0.6B --data data/train/train.jsonl --out out/model
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import time
from pathlib import Path


def chat_prompt(tok, messages) -> str:
    try:
        return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError:
        return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen3-0.6B")
    ap.add_argument("--data", default="data/train/train.jsonl")
    ap.add_argument("--out", default="out/model")
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=1024)
    ap.add_argument("--budget", type=float, default=150, help="minutes of training at most (stops early, keeps the result)")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(args.seed)
    random.seed(args.seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu":
        torch.set_num_threads(max(1, os.cpu_count() or 1))
    dtype = torch.bfloat16 if dev == "cuda" else torch.float32
    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForCausalLM.from_pretrained(args.base, torch_dtype=dtype).to(dev)
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(r=args.rank, lora_alpha=2 * args.rank, lora_dropout=0.05, task_type="CAUSAL_LM",
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())

    rows = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    data = []
    eos = tok.eos_token or "<|im_end|>"
    for r in rows:
        msgs = r["messages"]
        p_ids = tok(chat_prompt(tok, msgs[:-1]), add_special_tokens=False).input_ids
        t_ids = tok(msgs[-1]["content"] + eos, add_special_tokens=False).input_ids
        ids = (p_ids + t_ids)[-args.max_len:]
        labels = ([-100] * len(p_ids) + t_ids)[-args.max_len:]
        data.append((ids, labels))
    steps_total = math.ceil(len(data) * args.epochs)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.0)
    updates = max(1, steps_total // args.accum)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda u: min(1.0, (u + 1) / 10) * max(0.05, 1 - u / updates))
    print(json.dumps({"base": args.base, "device": dev, "examples": len(data), "steps": steps_total,
                      "trainable": trainable, "total": total, "avg_tokens": sum(len(d[0]) for d in data) // max(1, len(data))}),
          flush=True)

    model.train()
    t0, done, run_loss, log = time.time(), 0, 0.0, []
    order = []
    while len(order) < steps_total:
        ep = list(range(len(data)))
        random.shuffle(ep)
        order += ep
    order = order[:steps_total]
    stopped_early = False
    for i, k in enumerate(order, 1):
        ids, labels = data[k]
        x = torch.tensor([ids], device=dev)
        y = torch.tensor([labels], device=dev)
        loss = model(input_ids=x, labels=y).loss / args.accum
        loss.backward()
        run_loss += loss.item() * args.accum
        if i % args.accum == 0 or i == len(order):
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
        done = i
        if i % 20 == 0 or i == len(order):
            el = time.time() - t0
            log.append({"step": i, "loss": round(run_loss / 20 if i % 20 == 0 else run_loss / (i % 20 or 20), 4),
                        "minutes": round(el / 60, 1)})
            print(f"step {i}/{len(order)} loss {log[-1]['loss']} ({el / 60:.1f} min, {el / i:.1f} s/example)", flush=True)
            run_loss = 0.0
        if (time.time() - t0) / 60 > args.budget:
            print(f"time budget of {args.budget} min reached after {i} examples: stopping and keeping the result", flush=True)
            stopped_early = True
            break

    out = Path(args.out)
    (out / "adapter").mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out / "adapter")
    merged = model.merge_and_unload()
    merged.config.use_cache = True
    merged.save_pretrained(out / "merged", safe_serialization=True)
    tok.save_pretrained(out / "merged")
    info = {"base": args.base, "examples_seen": done, "examples": len(data), "epochs": args.epochs, "lr": args.lr,
            "rank": args.rank, "minutes": round((time.time() - t0) / 60, 1), "stopped_early": stopped_early,
            "device": dev, "trainable_params": trainable, "loss_log": log}
    (out / "train-info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in info.items() if k != "loss_log"}), flush=True)


if __name__ == "__main__":
    main()
