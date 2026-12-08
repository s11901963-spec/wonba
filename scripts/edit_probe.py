"""How long a change to an existing site takes on the live server, and why: the files of a published site, one change
request per setting (level, and all files or only some), with the routes tried and their times (x-wonba-route), the
answer's size and whether its SEARCH/REPLACE edits apply. Evaluation traffic (x-wonba-purpose: test)."""
import json, os, re, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_eval as se  # noqa: E402

SITE = os.environ.get("SITE_URL") or "https://wonba-api.s11901963.workers.dev/p/w8x6sxrppt/"
ASK = os.environ.get("ASK") or "خلّ لون أزرار «إضافة» أزرق وأضف تحت القائمة قسماً صغيراً لساعات العمل"
SETTINGS = (os.environ.get("SETTINGS") or "strong:all,strong:html+css,medium:all,fast:all,max:all").split(",")


def get(url: str) -> str:
    req = urllib.request.Request(url, headers={"user-agent": se.UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def edits(text: str) -> list[tuple[str, str, str]]:
    out = []
    for h in re.finditer(r"^=== EDIT: ([^\n=]+?) ===\n([\s\S]*?)^=== END ===", text, re.M):
        for m in re.finditer(r"<{5,9} ?SEARCH[^\n]*\n([\s\S]*?)\n?={5,9}\n([\s\S]*?)\n?>{5,9} ?REPLACE", h.group(2)):
            out.append((h.group(1).strip(), m.group(1), m.group(2)))
    return out


def applies(files: dict, path: str, search: str) -> str:
    c = files.get(path)
    if c is None:
        return "no-file"
    if search in c:
        return "exact"
    key = lambda x: re.sub(r"\s+", " ", x).strip()  # noqa: E731
    sl = [key(x) for x in search.split("\n") if x.strip()]
    cl = [key(x) for x in c.split("\n")]
    for i in range(len(cl) - len(sl) + 1):
        if cl[i:i + len(sl)] == sl:
            return "spaces"
    return "MISS"


def main() -> int:
    html = get(SITE)
    files = {"index.html": html}
    for ref in re.findall(r'(?:href|src)=["\']([\w./-]+\.(?:css|js))["\']', html):
        try:
            files[ref] = get(SITE + ref)
        except Exception as e:  # noqa: BLE001
            print("could not fetch", ref, e)
    print("files", {k: len(v) for k, v in files.items()})
    api = se.Api(json.loads((se.SITE / "server.json").read_text(encoding="utf-8"))["api"], os.environ.get("OWNER_KEY", ""))
    for setting in SETTINGS:
        level, which = setting.split(":")
        shown = files if which == "all" else {k: v for k, v in files.items() if k.endswith((".html", ".css"))}
        dump = "".join(f"=== FILE: {p} ===\n{c}\n=== END ===\n" for p, c in shown.items())
        hidden = [p for p in files if p not in shown]
        user = f"CURRENT PROJECT FILES ({len(files)}):\n{dump}" + (f"(not shown: {', '.join(hidden)})\n" if hidden else "") + "\nCHANGE REQUEST: " + ASK
        msgs = [{"role": "system", "content": se.system_prompt(se.load_learned().get("lessons") or [])}, {"role": "user", "content": user}]
        body = {"model": f"wonba-{level}", "messages": msgs, "max_tokens": 16000, "search": False, "long": True}
        req = urllib.request.Request(api.base + "/api/chat", data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json", "user-agent": se.UA, "x-wonba-purpose": "test"})
        t = time.time()
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                st, raw, route = r.status, r.read().decode("utf-8", "replace"), r.headers.get("x-wonba-route", "")
        except urllib.error.HTTPError as e:
            st, raw, route = e.code, e.read().decode("utf-8", "replace"), e.headers.get("x-wonba-route", "") or e.headers.get("x-wonba-tried", "")
        s = round(time.time() - t, 1)
        try:
            j = json.loads(raw)
        except ValueError:
            j = {}
        ch = (j.get("choices") or [{}])[0]
        text = (ch.get("message") or {}).get("content") or ""
        e = edits(text)
        print(json.dumps({"setting": setting, "status": st, "s": s, "in_chars": len(user), "out_chars": len(text), "finish": ch.get("finish_reason"),
                          "route": route, "edits": [f"{p}:{applies(files, p, sr)}" for p, sr, _ in e],
                          "full_files": re.findall(r"^=== FILE: ([^\n=]+?) ===", text, re.M), "error": str(j.get("error", ""))[:160]}, ensure_ascii=False), flush=True)
        print("REPLY-HEAD", json.dumps(text[:1500], ensure_ascii=False), flush=True)
        print("REPLY-TAIL", json.dumps(text[-600:], ensure_ascii=False), flush=True)
        time.sleep(5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
