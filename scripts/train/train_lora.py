"""LoRA training of an open model on WONBA's screen-control steps. The trainer itself lives in the app
(wonba/evolution/trainer.py) so the Evolution lab and this script train the same way.

  python scripts/train/train_lora.py --base Qwen/Qwen3.5-0.8B --data data/train/train.jsonl --out out/model --budget 280
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wonba.evolution.trainer import chat_prompt, load_model, lora_targets, main  # noqa: E402,F401

if __name__ == "__main__":
    main()
