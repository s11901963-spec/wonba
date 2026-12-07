"""Average LoRA adapters that were trained in parallel from the same starting point, each on its own share of the
data (federated averaging). The result is one adapter that learned from all the shares; the next round can start
from it, so many free machines train one model together.

  python scripts/train/merge_adapters.py --out adapter-avg adapters/adapter-0 adapters/adapter-1 ...
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("adapters", nargs="+")
    args = ap.parse_args(argv)
    from safetensors.torch import load_file, save_file

    dirs = [Path(a) for a in args.adapters if (Path(a) / "adapter_model.safetensors").exists()]
    if not dirs:
        raise SystemExit("no adapter_model.safetensors found")
    total, n = None, 0
    for d in dirs:
        w = load_file(str(d / "adapter_model.safetensors"))
        if total is None:
            total = {k: v.float().clone() for k, v in w.items()}
        else:
            if set(w) != set(total):
                raise SystemExit(f"{d} has different layers: adapters must come from the same starting point")
            for k, v in w.items():
                total[k] += v.float()
        n += 1
    avg = {k: (v / n).contiguous() for k, v in total.items()}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in dirs[0].iterdir():                       # config and tokenizer files from the first adapter
        if f.is_file() and f.name != "adapter_model.safetensors":
            shutil.copy2(f, out / f.name)
    save_file(avg, str(out / "adapter_model.safetensors"))
    print(json.dumps({"averaged": n, "tensors": len(avg), "out": str(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
