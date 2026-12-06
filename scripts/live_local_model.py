"""Real test of the free local model, the way a new user gets it from the app's "⬇ تحميل" button:
download the official llama.cpp engine and the smallest open model, start it, and get an answer.

    python scripts/live_local_model.py [tier]        (default: fast, 1.3 GB)
Exit code 0 only when the downloaded model really answered.
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")

from wonba.app import App  # noqa: E402


def main() -> int:
    tier = sys.argv[1] if len(sys.argv) > 1 else "fast"
    tmp = Path(tempfile.mkdtemp(prefix="wonba-live-"))
    app = App(data_dir=tmp / "data", workspace=tmp / "ws", offline=False)
    app.approvals.interactive = lambda req: (True, "once")        # the user's "approve" click in the app
    m, t0 = app.models, time.time()
    try:
        emb = m.embedded
        r = emb.install_runtime()
        print("engine:", {k: r.get(k) for k in ("ok", "tag", "binary", "error")}, f"{time.time() - t0:.0f}s", flush=True)
        if not r.get("ok"):
            return 1
        r = emb.install_model(tier)
        print("model:", {k: r.get(k) for k in ("ok", "file", "size", "sha256", "error")}, f"{time.time() - t0:.0f}s", flush=True)
        if not r.get("ok"):
            return 1
        m.register_embedded()
        m.set_default("embedded")
        ok = True
        for level in ("medium", "max"):                       # the app's default level, then the deepest one
            cl = m.client("chat", level=level)
            t1 = time.time()
            res = cl.chat([{"role": "user", "content": "ردّ بكلمة واحدة فقط: تم"}])     # the level's own answer length
            print(f"answer at {level}:", repr(res.content[:200]), "| thinking chars:", len(res.reasoning or ""),
                  "| model:", res.model, f"| {time.time() - t1:.0f}s", flush=True)
            ok = ok and bool(res.content.strip())
        return 0 if ok else 1
    finally:
        app.close()


if __name__ == "__main__":
    sys.exit(main())
