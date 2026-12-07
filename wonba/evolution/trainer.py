"""LoRA training of an open model on WONBA's screen-control steps: real weight training (works on CPU, uses a GPU when
there is one). Only the answer tokens are learned (the screen text is context). Saves the adapter, and a merged model
unless --no-merge.

Works with text models (Qwen3, ...) and with the newer multimodal ones used as text models (Qwen3.5, Gemma 4): they load
through the image-text class and are trained on text only; LoRA goes on every linear layer of the language part.
The learning-rate schedule fits the time budget: after the first steps the speed is measured and the run is sized so
it ends inside the budget with a finished schedule instead of being cut in the middle.

  python scripts/train/train_lora.py --base Qwen/Qwen3.5-0.8B --data data/train/train.jsonl --out out/model --budget 280
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import time
from pathlib import Path

SKIP_PARTS = ("visual", "vision", "audio", "speech", "lm_head", "embed", "mm_projector", "multi_modal")


def chat_prompt(tok, messages) -> str:
    try:
        return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError:
        return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def _load(cls, name: str, dtype):
    try:
        return cls.from_pretrained(name, dtype=dtype)
    except TypeError:
        return cls.from_pretrained(name, torch_dtype=dtype)      # older transformers


def billions(name: str) -> float:
    """Model size from its name ("Qwen/Qwen3.5-2B" -> 2.0); 0 when the name does not say."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])", str(name).split("/")[-1])
    return float(m.group(1)) if m else 0.0


def load_model(name: str, dtype=None, device: str = "cpu"):
    """(tokenizer, model, kind) for a text model or a multimodal model used for text only."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    dtype = dtype or torch.float32
    try:
        tok = AutoTokenizer.from_pretrained(name)
    except Exception:  # noqa: BLE001
        from transformers import AutoProcessor
        tok = AutoProcessor.from_pretrained(name).tokenizer
    try:
        model = _load(AutoModelForCausalLM, name, dtype)
        kind = "causal"
    except (ValueError, KeyError, TypeError) as first:
        model = None
        for cls_name in ("AutoModelForImageTextToText", "AutoModelForMultimodalLM", "AutoModelForVision2Seq"):
            try:
                import transformers
                cls = getattr(transformers, cls_name, None)
                if cls is None:
                    continue
                model = _load(cls, name, dtype)
                kind = "multimodal"
                break
            except (ValueError, KeyError, TypeError):
                continue
        if model is None:
            raise first
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    return tok, model.to(device), kind


def lora_targets(model) -> str:
    """A regex for every linear layer of the language part (attention, linear attention and MLP), never the vision or
    audio towers, the embeddings or the output head."""
    import torch
    leaves = set()
    for name, mod in model.named_modules():
        if isinstance(mod, torch.nn.Linear) and not any(p in name.lower() for p in SKIP_PARTS):
            leaves.add(name.split(".")[-1])
    if not leaves:
        raise RuntimeError("no linear layers found to train")
    skip = "|".join(SKIP_PARTS)
    return rf"^(?!.*({skip})).*\.({'|'.join(sorted(map(re.escape, leaves)))})$"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen3.5-0.8B")
    ap.add_argument("--data", default="data/train/train.jsonl")
    ap.add_argument("--out", default="out/model")
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=1024)
    ap.add_argument("--budget", type=float, default=150, help="minutes of training at most; the run is sized to end inside it")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-merge", action="store_true", help="save only the adapter (smaller, faster)")
    ap.add_argument("--init-adapter", default="", help="continue training this LoRA adapter (a previous round) instead of a new one")
    ap.add_argument("--low-memory", choices=["auto", "on", "off"], default="auto",
                    help="bfloat16 weights and gradient checkpointing, so a bigger model fits a 16 GB CPU machine "
                         "(auto: on a CPU from 1.5B parameters)")
    args = ap.parse_args(argv)

    import torch
    from peft import LoraConfig, get_peft_model

    torch.manual_seed(args.seed)
    random.seed(args.seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu":
        torch.set_num_threads(max(1, os.cpu_count() or 1))
    low = args.low_memory == "on" or (args.low_memory == "auto" and dev == "cpu" and billions(args.base) >= 1.5)
    dtype = torch.bfloat16 if (dev == "cuda" or low) else torch.float32
    tok, model, kind = load_model(args.base, dtype, dev)
    model.config.use_cache = False
    if low:       # activations are recomputed in the backward pass instead of kept: far less memory, ~30% slower
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        if hasattr(model, "enable_input_require_grads"):
            model.enable_input_require_grads()
    targets = lora_targets(model)
    if args.init_adapter:            # another round on top of the last one: the same adapter keeps learning
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, args.init_adapter, is_trainable=True)
    else:
        model = get_peft_model(model, LoraConfig(r=args.rank, lora_alpha=2 * args.rank, lora_dropout=0.05, task_type="CAUSAL_LM",
                                                 target_modules=targets))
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
        data.append((ids, min(len(t_ids), len(ids) - 1)))      # (tokens, how many at the end are the answer)
    planned = math.ceil(len(data) * args.epochs)
    order = []
    while len(order) < planned:
        ep = list(range(len(data)))
        random.shuffle(ep)
        order += ep
    order = order[:planned]
    plan = {"steps": planned}                           # resized once the speed is known

    def lr_at(u):
        updates = max(1, plan["steps"] // args.accum)
        return min(1.0, (u + 1) / 10) * max(0.05, 1 - u / updates)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_at)
    print(json.dumps({"base": args.base, "kind": kind, "device": dev, "dtype": str(dtype).split(".")[-1], "low_memory": low,
                      "examples": len(data), "planned_steps": planned,
                      "trainable": trainable, "total": total, "avg_tokens": sum(len(d[0]) for d in data) // max(1, len(data))}),
          flush=True)

    import torch.nn.functional as F

    def answer_loss(ids, n_ans):
        """Loss on the answer tokens only. The output layer runs only where answers are predicted (a 250k-word
        vocabulary over the whole screen text would take most of the memory and a third of the time)."""
        x = torch.tensor([ids], device=dev)
        try:
            logits = model(input_ids=x, logits_to_keep=n_ans + 1).logits[:, :-1, :]
        except TypeError:                                   # a model without logits_to_keep: whole sequence
            logits = model(input_ids=x).logits[:, -n_ans - 1:-1, :]
        return F.cross_entropy(logits.reshape(-1, logits.shape[-1]).float(), x[:, -n_ans:].reshape(-1))

    model.train()
    t0, done, run_loss, log = time.time(), 0, 0.0, []
    budget_s = args.budget * 60
    stopped_early = False
    i = 0
    while i < plan["steps"]:
        k = order[i]
        i += 1
        ids, n_ans = data[k]
        loss = answer_loss(ids, n_ans) / args.accum
        loss.backward()
        run_loss += loss.item() * args.accum
        if i % args.accum == 0 or i == plan["steps"]:
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
        done = i
        if i == 2 * args.accum and plan["steps"] > i:      # speed known: size the run to the budget
            rate = (time.time() - t0) / i
            fit = int(budget_s * 0.97 / rate)
            if fit < plan["steps"]:
                plan["steps"] = max(i + args.accum, fit - fit % args.accum)
                print(f"{rate:.1f} s/example: {plan['steps']} of {planned} examples fit in {args.budget} min", flush=True)
        if i % 20 == 0 or i == plan["steps"]:
            el = time.time() - t0
            log.append({"step": i, "loss": round(run_loss / 20 if i % 20 == 0 else run_loss / (i % 20 or 20), 4),
                        "minutes": round(el / 60, 1)})
            print(f"step {i}/{plan['steps']} loss {log[-1]['loss']} ({el / 60:.1f} min, {el / i:.1f} s/example)", flush=True)
            run_loss = 0.0
        if time.time() - t0 > budget_s:
            print(f"time budget of {args.budget} min reached after {i} examples: stopping and keeping the result", flush=True)
            stopped_early = True
            break

    out = Path(args.out)
    (out / "adapter").mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out / "adapter")
    tok.save_pretrained(out / "adapter")
    if not args.no_merge:
        merged = model.merge_and_unload()
        merged.config.use_cache = True
        merged.save_pretrained(out / "merged", safe_serialization=True)
        tok.save_pretrained(out / "merged")
    info = {"base": args.base, "kind": kind, "examples_seen": done, "examples": len(data), "planned": planned,
            "epochs_done": round(done / max(1, len(data)), 2), "lr": args.lr, "rank": args.rank,
            "minutes": round((time.time() - t0) / 60, 1), "stopped_early": stopped_early, "device": dev,
            "trainable_params": trainable, "total_params": total, "loss_log": log}
    (out / "train-info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in info.items() if k != "loss_log"}), flush=True)


if __name__ == "__main__":
    main()
