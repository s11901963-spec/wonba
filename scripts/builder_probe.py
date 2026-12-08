"""Measures the website builder on the live WONBA server: one real build request per setting (level and answer length),
with the time, the answer size, how many files came back and why it stopped. Evaluation traffic (x-wonba-purpose: test)."""
import json, os, re, sys, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = json.loads((ROOT / "site" / "server.json").read_text(encoding="utf-8"))["api"].rstrip("/")
SYSTEM = "\n".join([
    "You are WONBA's website builder. Build a complete, working, good-looking static website (HTML, CSS, JavaScript only).",
    "Rules: index.html is the entry page; put styles in style.css and scripts in script.js; no build tools, no frameworks",
    "that need installing, no external images (use CSS, emoji or inline SVG). Arabic content is right-to-left (dir=rtl).",
    "Reply ONLY with the files, each exactly in this form and nothing else:",
    "=== FILE: path/name.ext ===", "...the full file content...", "=== END ===",
    "Start with one line: NAME: a short project name in English (letters, digits, dashes).",
])
ASK = os.environ.get("ASK") or "موقع لمقهى اسمه «سنا» فيه قائمة المشروبات بالأسعار، فلتر حسب النوع، سلة طلب بسيطة، وزر واتساب للطلب"
SETTINGS = [s.split(":") for s in (os.environ.get("SETTINGS") or "strong:24000,strong:7000,strong:0,max:12000,medium:6000,fast:2000").split(",")]


def ask(level: str, max_tokens: int) -> dict:
    body = {"model": f"wonba-{level}", "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ASK}]}
    if max_tokens > 0:
        body["max_tokens"] = max_tokens
    req = urllib.request.Request(API + "/api/chat", data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "x-wonba-purpose": "test", "origin": "https://s11901963-spec.github.io",
                                          "user-agent": "Mozilla/5.0 (X11; Linux x86_64) WONBA-builder-eval/1.0"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=170) as r:
            status, raw, hdr = r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        status, raw, hdr = e.code, e.read().decode("utf-8", "replace"), dict(e.headers)
    except Exception as e:  # noqa: BLE001
        return {"level": level, "max_tokens": max_tokens, "status": "error", "error": str(e)[:200], "s": round(time.time() - t, 1)}
    s = round(time.time() - t, 1)
    try:
        j = json.loads(raw)
    except ValueError:
        j = {}
    ch = (j.get("choices") or [{}])[0]
    text = (ch.get("message") or {}).get("content") or ""
    files = re.findall(r"===\s*FILE:\s*([^\n=]+?)\s*===", text)
    return {"level": level, "max_tokens": max_tokens, "status": status, "s": s, "chars": len(text), "files": files,
            "finish": ch.get("finish_reason"), "usage": j.get("usage"), "error": ((j.get("error") or {}).get("message", "") if isinstance(j, dict) else "") or ("" if status == 200 else raw[:160]),
            "tried": hdr.get("x-wonba-tried", hdr.get("X-Wonba-Tried", ""))[:300], "srv_error": hdr.get("x-wonba-error", "")[:160]}


def main() -> int:
    out = []
    for level, mt in SETTINGS:
        r = ask(level, int(mt))
        out.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
        time.sleep(4)
    Path("probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
