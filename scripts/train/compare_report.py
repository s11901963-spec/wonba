"""One report for a training round: every open model before and after training, and the WONBA server's level, all on
the same unseen screen steps. Writes train-compare.json / .md / .png.

  python scripts/train/compare_report.py results/ shots/
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ratio(a: float, b: float):
    return None if b <= 0 else round(a / b, 1)


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    models = sorted({p.name[len("eval-base-"):-5] for p in src.rglob("eval-base-*.json")} |
                    {p.name[len("eval-tuned-"):-5] for p in src.rglob("eval-tuned-*.json")})
    find = lambda name: next(iter(src.rglob(name)), None)  # noqa: E731
    rows = []
    for m in models:
        b = load(find(f"eval-base-{m}.json")) if find(f"eval-base-{m}.json") else None
        t = load(find(f"eval-tuned-{m}.json")) if find(f"eval-tuned-{m}.json") else None
        info = load(find(f"train-info-{m}.json")) if find(f"train-info-{m}.json") else None
        r = {"model": (b or t or {}).get("base", m), "slug": m,
             "before": b and b["fully_right"], "after": t and t["fully_right"],
             "before_action": b and b["right_action"], "after_action": t and t["right_action"],
             "before_valid": b and b["valid_json"], "after_valid": t and t["valid_json"],
             "n": (t or b or {}).get("n"), "seconds_after": t and t["seconds_per_answer"],
             "trained_examples": info and info.get("examples_seen"), "train_minutes": info and info.get("minutes"),
             "trainable_params": info and info.get("trainable_params"), "by_scenario_after": t and t.get("by_scenario")}
        if r["before"] is not None and r["after"] is not None:
            r["times_more_right"] = ratio(r["after"], r["before"])
            r["times_fewer_errors"] = ratio(1 - r["before"], 1 - r["after"])
            r["ten_times"] = bool((r["times_more_right"] or 0) >= 10 or (r["times_fewer_errors"] or 0) >= 10)
        rows.append(r)
    srv = [load(p) for p in sorted(src.rglob("eval-server-*.json"))]
    srv = [s for s in srv if s]
    for s_ in srv:                     # the server's "busy" refusals are not wrong answers: score what it answered
        n, err = s_.get("n") or 0, s_.get("errors") or 0
        s_["answered"] = n - err
        for k in ("fully_right", "right_action", "valid_json"):
            s_[k] = round(s_[k] * n / (n - err), 3) if n - err > 0 else None
    best = max((r for r in rows if r.get("after") is not None), key=lambda r: r["after"], default=None)
    res = {"day": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "models": rows, "server": [
        {k: s.get(k) for k in ("model", "n", "errors", "answered", "fully_right", "right_action", "valid_json", "seconds_per_answer", "shots")}
        for s in srv], "best": best and best["slug"]}
    (out / "train-compare.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    pct = lambda v: "—" if v is None else f"{100 * v:.1f}%"  # noqa: E731
    lines = [f"# تدريب نماذج مفتوحة على مهام WONBA ({res['day']})", "",
             "نفس الخطوات الجديدة (ما شافها أي نموذج أثناء التدريب) لكل النماذج. «صحيحة بالكامل» = نفس الإجراء ونفس الهدف/النص/المفاتيح.", "",
             "| النموذج | قبل التدريب | بعد التدريب | × خطوات صحيحة | ÷ أخطاء | أمثلة التدريب | دقائق |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['model']} | {pct(r['before'])} | **{pct(r['after'])}** | {r.get('times_more_right') if r.get('times_more_right') is not None else ('من صفر' if r['before'] == 0 else '—')} | "
                     f"{r.get('times_fewer_errors') or '—'} | {r['trained_examples'] or '—'} | {r['train_minutes'] or '—'} |")
    for s in srv:
        note = (f"، جاوب على {s['answered']} من {s['n']}" if s.get("errors") else "")
        lines.append(f"| {s['model']} (بدون تدريب، مع {s.get('shots', 0)} أمثلة{note}) | "
                     f"{pct(s['fully_right']) if s['fully_right'] is not None else 'تعذّر: الخادم كان مشغولاً'} | — | — | — | — | — |")
    lines += ["", "**ملاحظة صادقة:** هذا تدريب أوزان حقيقي (LoRA). القياس على خطوات تحكم بالشاشة من نفس نوع بيانات التدريب "
              "(مولّدة، غير مكررة)؛ القوة هنا في هذه المهمة فقط، وليست قوة عامة في كل شيء."]
    if best:
        lines += ["", f"**الأفضل:** {best['model']} بعد التدريب: {pct(best['after'])}"
                  + (" — حقق هدف «10 أضعاف»" if best.get("ten_times") else " — لم يحقق «10 أضعاف» بعد")]
    (out / "train-compare.md").write_text("\n".join(lines), encoding="utf-8")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        names, before, after = [], [], []
        for r in rows:
            names.append(r["model"].split("/")[-1])
            before.append(100 * (r["before"] or 0))
            after.append(100 * (r["after"] or 0))
        for s in srv:
            if s["fully_right"] is None:
                continue                                   # no answers to show
            names.append("server " + s["model"].split()[-1])
            before.append(100 * s["fully_right"])
            after.append(0)
        fig, ax = plt.subplots(figsize=(9, 4.5), dpi=120)
        x = range(len(names))
        ax.bar([i - 0.2 for i in x], before, width=0.4, label="before training / as is", color="#8b949e")
        ax.bar([i + 0.2 for i in x], after, width=0.4, label="after training", color="#2f81f7")
        for i, (b_, a_) in enumerate(zip(before, after)):
            ax.text(i - 0.2, b_ + 1, f"{b_:.0f}", ha="center", fontsize=9)
            if a_:
                ax.text(i + 0.2, a_ + 1, f"{a_:.0f}", ha="center", fontsize=9, fontweight="bold")
        ax.set_xticks(list(x), names)
        ax.set_ylim(0, 105)
        ax.set_ylabel("% screen steps fully right (unseen)")
        ax.set_title("WONBA screen-control steps: open models before / after LoRA training")
        ax.legend(frameon=False)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        fig.tight_layout()
        fig.savefig(out / "train-compare.png")
    except Exception as e:  # noqa: BLE001
        print("chart:", e)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
