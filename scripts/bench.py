"""WONBA benchmarks - real measurements on this machine. Prints JSON and saves it to bench_results/latest.json.

Usage: python scripts/bench.py [--llm] [--keep]
"""
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wonba.app import App  # noqa: E402
from wonba.core.risk import analyze_command  # noqa: E402

COMMANDS = ["Get-ChildItem C:\\Users", "git status", "npm install", "Remove-Item -Recurse C:\\data",
            "curl -d @a.json https://x.io", "python app.py", "winget install Git.Git", "echo hi > out.txt",
            "rm -rf build && npm ci", "powershell -Command \"Stop-Service Spooler\""]


def timed(fn, n):
    t = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        t.append(time.perf_counter() - t0)
    return {"n": n, "avg_ms": round(1000 * statistics.mean(t), 3), "p50_ms": round(1000 * statistics.median(t), 3),
            "max_ms": round(1000 * max(t), 3)}


def main():
    tmp = Path(tempfile.mkdtemp(prefix="wonba-bench-"))
    app = App(data_dir=tmp / "d", workspace=tmp / "w")
    app.approvals.interactive = lambda req: (True, "once")
    res = {"platform": app.platform, "python": sys.version.split()[0], "results": {}}
    r = res["results"]
    i = iter(range(10 ** 9))
    r["risk_analyzer"] = timed(lambda: analyze_command(COMMANDS[next(i) % len(COMMANDS)]), 2000)
    r["audit_append_fsync"] = timed(lambda: app.audit.record("bench", n=next(i)), 300)
    t0 = time.perf_counter()
    v = app.audit.verify()
    r["audit_verify"] = {"records": v.get("count"), "ms": round(1000 * (time.perf_counter() - t0), 2), "ok": v.get("ok")}
    if app.memory is not None:
        try:
            words = ["مشروع موقع مطعم", "Python script backup", "إعدادات الطابعة", "node server port 3000", "تقرير مبيعات Excel"]
            for k in range(1000):
                app.memory.remember(f"{words[k % 5]} note {k}", kind="bench", tags="bench")
            qs = iter(["مطعم", "backup", "الطابعة", "port", "مبيعات"] * 100)
            r["memory_search_1000"] = timed(lambda: app.memory.search(next(qs), limit=5), 200)
        except Exception as e:  # noqa: BLE001
            r["memory_search_1000"] = {"error": f"{type(e).__name__}: {e}"}
    if app.terminal is not None:
        try:
            r["terminal_spawn_echo"] = timed(lambda: app.terminal.run("echo bench", preapproved=True), 10)
        except Exception as e:  # noqa: BLE001
            r["terminal_spawn_echo"] = {"error": f"{type(e).__name__}: {e}"}
    if "--llm" in sys.argv and app.llm is not None:
        try:
            h = app.llm.health()
            if h.get("ok"):
                first = []
                t0 = time.perf_counter()
                out = app.llm.chat([{"role": "user", "content": "Reply with: OK"}], stream=True,
                                   on_delta=lambda d: first.append(time.perf_counter()) if not first else None)
                total = time.perf_counter() - t0
                r["llm_chat"] = {"provider": h.get("provider"), "total_s": round(total, 3),
                                 "first_token_s": round(first[0] - t0, 3) if first else None,
                                 "usage": getattr(out, "usage", None)}
            else:
                r["llm_chat"] = {"skipped": "local model not reachable", "health": h}
        except Exception as e:  # noqa: BLE001
            r["llm_chat"] = {"error": f"{type(e).__name__}: {e}"}
    out_dir = ROOT / "bench_results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "latest.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    app.close()
    if "--keep" not in sys.argv:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
