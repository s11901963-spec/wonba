"""Before/after report of a training run: a JSON summary and a bar chart picture (shots/train-*.{json,png})."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main():
    base, tuned, info, gguf, out = (Path(p) for p in sys.argv[1:6])
    b, t = json.loads(base.read_text(encoding="utf-8")), json.loads(tuned.read_text(encoding="utf-8"))
    i = json.loads(info.read_text(encoding="utf-8")) if info.exists() else {}
    g = json.loads(gguf.read_text(encoding="utf-8")) if gguf.exists() else {}
    rep = {"base_model": i.get("base") or b.get("model"), "trained_examples": i.get("examples_seen"),
           "training_minutes": i.get("minutes"), "device": i.get("device"), "stopped_early": i.get("stopped_early"),
           "test_steps": t.get("n"),
           "before": {k: b.get(k) for k in ("valid_json", "right_action", "fully_right", "seconds_per_answer")},
           "after": {k: t.get(k) for k in ("valid_json", "right_action", "fully_right", "seconds_per_answer")},
           "after_by_scenario": t.get("by_scenario"), "before_by_scenario": b.get("by_scenario"),
           "gguf": g, "loss_first_last": [i["loss_log"][0]["loss"], i["loss_log"][-1]["loss"]] if i.get("loss_log") else None}
    out.mkdir(parents=True, exist_ok=True)
    (out / "train-report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = ["Valid JSON step", "Right action", "Fully right"]
    keys = ["valid_json", "right_action", "fully_right"]
    bv = [100 * (rep["before"][k] or 0) for k in keys]
    av = [100 * (rep["after"][k] or 0) for k in keys]
    fig, ax = plt.subplots(figsize=(8, 4.2), dpi=120)
    x = range(len(labels))
    ax.bar([p - 0.2 for p in x], bv, width=0.4, label="before", color="#9aa3ad")
    ax.bar([p + 0.2 for p in x], av, width=0.4, label="after training", color="#1f5fbf")
    for p, v in zip(x, bv):
        ax.text(p - 0.2, v + 1, f"{v:.0f}%", ha="center", fontsize=9)
    for p, v in zip(x, av):
        ax.text(p + 0.2, v + 1, f"{v:.0f}%", ha="center", fontsize=9, fontweight="bold")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 110)
    ax.set_ylabel("% of unseen screen steps")
    ax.set_title(f"WONBA screen control - {rep['base_model']} ({rep['test_steps']} unseen steps)")
    ax.legend(frameon=False)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "train-chart.png")
    print(json.dumps(rep, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
