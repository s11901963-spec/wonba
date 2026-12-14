"""WONBA Studio self-test. The website builder (its rules, read from site/assets/build.js, plus the lessons it has learned)
builds a fixed set of sites through the live WONBA server; each site is opened in a real Chromium and scored only on
what can be measured: the answer was complete and readable, the page loads without script errors, its buttons work
without errors, it fits a 390px phone, it has the basics (title, viewport, right-to-left), and the task's own function
works (an item is added and kept, a total changes, a game moves, a sum is computed, a form answers, a chart is drawn).
Used by the daily self-evolution (studio_evolve.py); evaluation traffic only (x-wonba-purpose: test)."""
from __future__ import annotations

import functools, hashlib, http.server, json, os, re, sys, tempfile, threading, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
import studio_dataset as sd  # noqa: E402
CORE_TASKS = json.loads((ROOT / "scripts" / "studio_tasks.json").read_text(encoding="utf-8"))
# the 6 hand-written tasks ("core", always run) plus WebGen-Bench's frozen, hash-verified requests ("dev": used only to
# find problems for the day's lessons; "test": held out, used with the core tasks to judge the day's candidate lessons).
# The dataset is unreachable offline (tests, a sandboxed run): TASKS is then just the 6 core tasks.
TASKS = CORE_TASKS + sd.build_tasks()
PROBE = (SITE / "assets" / "studio-probe.js").read_text(encoding="utf-8")
UA = "Mozilla/5.0 (X11; Linux x86_64) WONBA-studio-selftest/1.0"
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def base_prompt() -> list[str]:
    src = (SITE / "assets" / "build.js").read_text(encoding="utf-8")
    m = re.search(r"/\*PROMPT\*/(\[.*?\])/\*END\*/", src, re.S)
    if not m:
        raise SystemExit("the builder's rules were not found in site/assets/build.js")
    return json.loads(m.group(1))


def system_prompt(lessons: list[str]) -> str:
    s = "\n".join(base_prompt())
    if lessons:
        s += "\n\nLESSONS LEARNED FROM DAILY SELF-TESTS (follow them):\n- " + "\n- ".join(lessons)
    return s


def load_learned(path: Path = SITE / "learned.json") -> dict:
    try:
        j = json.loads(path.read_text(encoding="utf-8"))
        return j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- the live server
class Api:
    def __init__(self, base: str, owner_key: str = "", token: str = ""):
        self.base, self.owner_key, self.token = base.rstrip("/"), owner_key, token

    def _post(self, path: str, body: dict, timeout: int = 300) -> tuple[int, dict, float]:
        headers = {"content-type": "application/json", "user-agent": UA, "x-wonba-purpose": "test"}
        if self.owner_key:
            headers["x-owner-key"] = self.owner_key
        if self.token:
            headers["authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST", headers=headers)
        t = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}"), time.time() - t
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                j = {}
            return e.code, j, time.time() - t
        except Exception as e:  # noqa: BLE001 - network trouble is reported, not raised
            return 0, {"error": {"message": str(e)[:200]}}, time.time() - t

    def signup(self) -> bool:
        email = f"studio-{int(time.time())}-{os.getpid()}@example.com"
        pw = hashlib.sha256(f"{email}{time.time()}".encode()).hexdigest()[:24] + "-Aa1"
        st, j, _ = self._post("/api/auth/signup", {"email": email, "password": pw}, 30)
        tok = j.get("token") or j.get("session") or ""
        if st == 200 and not tok:
            st, j, _ = self._post("/api/auth/login", {"email": email, "password": pw}, 30)
            tok = j.get("token") or j.get("session") or ""
        if tok:
            self.token = tok
        return bool(tok)

    def chat(self, messages: list, level: str = "strong", max_tokens: int = 16000) -> dict:
        body = {"model": f"wonba-{level}", "messages": messages, "max_tokens": max_tokens, "search": False, "long": True}
        for tries in range(3):
            st, j, s = self._post("/api/chat", body)
            msg = str((j.get("error") or {}).get("message", "")) if isinstance(j.get("error"), dict) else str(j.get("error") or "")
            if st == 429 and re.search(r"اليومي|daily", msg) and not self.token and not self.owner_key and self.signup():
                continue
            if st in (0, 429, 502, 503, 504) and tries < 2 and not re.search(r"اليومي|daily", msg):
                time.sleep(8 * (tries + 1))
                continue
            ch = (j.get("choices") or [{}])[0] if st == 200 else {}
            return {"status": st, "text": ((ch.get("message") or {}).get("content") or ""), "finish": ch.get("finish_reason") or "",
                    "s": round(s, 1), "error": msg[:200]}
        return {"status": st, "text": "", "finish": "", "s": round(s, 1), "error": msg[:200]}


# ---------------------------------------------------------------- reading the reply (the studio's own format)
HEAD = re.compile(r"^[ \t]*(?:={2,}|#{1,4}|\*\*)[ \t]*(FILE|EDIT|DELETE)[ \t]*:?[ \t]*`?([\w./@-]+?)`?[ \t]*(?:={2,}|\*\*)?[ \t]*$", re.M)
END = re.compile(r"^[ \t]*={2,}[ \t]*END(?:[ \t]+(?:FILE|EDIT))?[ \t]*={2,}[ \t]*$", re.M)
PATH = re.compile(r"^[\w.@-]+(/[\w.@-]+)*$")


def norm(p: str) -> str | None:
    out: list[str] = []
    for part in p.replace("\\", "/").strip().strip("`\"'").lstrip("./").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not out:
                return None
            out.pop()
        else:
            out.append(part)
    s = "/".join(out)
    return s if PATH.match(s) and len(s) <= 120 else None


def parse(text: str, finish: str = "") -> dict:
    text = re.sub(r"<think>[\s\S]*?</think>", "", (text or "").replace("\r\n", "\n"))
    files: dict[str, str] = {}
    cut: list[str] = []
    heads = list(HEAD.finditer(text))
    for i, h in enumerate(heads):
        path = norm(h.group(2))
        stop = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        seg = text[min(h.end() + 1, stop):stop]
        e = END.search(seg)
        body = seg[:e.start()] if e else seg
        if not e and i == len(heads) - 1:
            sm = re.search(r"^[ \t]*SUMMARY:", body, re.M)
            if sm:
                body = body[:sm.start()]
            if finish == "length" and path:
                cut.append(path)
        body = body[:-1] if body.endswith("\n") else body
        if path and h.group(1) == "FILE" and path not in cut:
            m = re.match(r"^\s*```[\w+-]*[^\n]*\n([\s\S]*?)\n?```\s*$", body)
            files[path] = m.group(1) if m else body
    if not heads:
        lang = {"html": "index.html", "css": "style.css", "js": "script.js", "javascript": "script.js"}
        for m in re.finditer(r"(?:^|\n)(?:[#*\s`]*([\w./-]+\.(?:html?|css|js|json|svg))[`*:\s]*\n)?```([\w-]*)[^\n]*\n([\s\S]*?)\n```", text):
            p = norm(m.group(1) or lang.get((m.group(2) or "").lower(), ""))
            if p and p not in files:
                files[p] = m.group(3)
    return {"files": files, "cut": cut, "blocks": len(heads)}


# ---------------------------------------------------------------- sites in a real browser
INIT = ("window.__WONBA_LOG=[];addEventListener('message',function(e){if(e.data&&e.data.__wonba===1)window.__WONBA_LOG.push(e.data)});"
        "window.__WONBA_CFG=%s;\n")


def numbers_list(text: str) -> list[str]:
    t = text.translate(AR_DIGITS).replace(",", "").replace("٬", "").replace("٫", ".")
    return re.findall(r"\d+(?:\.\d+)?", t)


def numbers(text: str) -> set[str]:
    return set(numbers_list(text))


class Runner:
    def __init__(self, chrome: str | None = None):
        from playwright.sync_api import sync_playwright
        self.root = Path(tempfile.mkdtemp(prefix="studio-eval-"))
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(self.root))
        h.log_message = lambda *a, **k: None
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path=chrome or None, headless=True, args=["--no-sandbox"])
        self.block = os.environ.get("STUDIO_EVAL_OFFLINE") == "1"

    def close(self) -> None:
        try:
            self.browser.close()
            self.pw.stop()
        finally:
            self.srv.shutdown()

    def site(self, name: str, files: dict[str, str]) -> str:
        d = self.root / name
        for p, c in files.items():
            f = d / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(c, encoding="utf-8")
        return f"http://127.0.0.1:{self.srv.server_address[1]}/{name}/"

    def open(self, url: str, cfg: dict, width: int = 1280, height: int = 860):
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        if self.block:
            ctx.route(lambda u: not u.startswith("http://127.0.0.1"), lambda r: r.abort())
        ctx.add_init_script(script=INIT % json.dumps(cfg) + PROBE)
        pg = ctx.new_page()
        crashed: list[str] = []
        pg.on("crash", lambda *_: crashed.append("crash"))
        try:
            pg.goto(url, wait_until="load", timeout=20000)
        except Exception:  # noqa: BLE001 - a page that never finishes loading is scored by what the probe saw
            pass
        return ctx, pg

    @staticmethod
    def log(pg, wait_ready: float = 15) -> list[dict]:
        end = time.time() + wait_ready
        out: list[dict] = []
        while time.time() < end:
            try:
                out = pg.evaluate("() => window.__WONBA_LOG || []")
            except Exception:  # noqa: BLE001
                out = []
            if any(m.get("t") == "ready" for m in out):
                break
            time.sleep(0.25)
        return out


def visible_text(pg) -> str:
    try:
        return pg.inner_text("body", timeout=3000)
    except Exception:  # noqa: BLE001
        return ""


def first_visible(pg, selector: str, pattern: str | None = None):
    loc = pg.locator(selector)
    for i in range(min(loc.count(), 40)):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            if pattern and not re.search(pattern, (el.inner_text(timeout=500) or "") + " " + (el.get_attribute("value") or "") + " " + (el.get_attribute("aria-label") or ""), re.I):
                continue
            return el
        except Exception:  # noqa: BLE001
            continue
    return None


# ---------------------------------------------------------------- the tasks' own functions
def check_add_persist(r: Runner, url: str) -> tuple[int, str]:
    ctx, pg = r.open(url + "index.html", {"test": True})
    try:
        r.log(pg, 8)
        box = first_visible(pg, "input[type=text], input:not([type]), textarea")
        if box is None:
            return 0, "no text box to add an item"
        token = "مهمة-اختبار-" + str(int(time.time()) % 1000)
        box.fill(token)
        box.press("Enter")
        pg.wait_for_timeout(500)
        if token not in visible_text(pg):
            btn = first_visible(pg, "button, input[type=submit], [role=button]", r"أضف|إضافة|اضافة|add|\+|حفظ")
            if btn is not None:
                btn.click(timeout=2000)
                pg.wait_for_timeout(500)
        if token not in visible_text(pg):
            return 0, "an added item did not show"
        pg.reload(wait_until="load")
        r.log(pg, 8)
        return (20, "added and kept after reload") if token in visible_text(pg) else (12, "added but not kept after reload")
    finally:
        ctx.close()


def check_click_changes(r: Runner, url: str) -> tuple[int, str]:
    ctx, pg = r.open(url + "index.html", {"test": True})
    try:
        r.log(pg, 8)
        before = sorted(numbers_list(visible_text(pg)))
        btns = pg.locator("button, [role=button], a.btn, .btn")
        adds = []
        for i in range(min(btns.count(), 60)):
            b = btns.nth(i)
            try:
                if b.is_visible() and re.search(r"أضف|إضافة|اضافة|اطلب|للسلة|السلة|\+|add", b.inner_text(timeout=500) or "", re.I):
                    adds.append(b)
                    if len(adds) >= 2:
                        break
            except Exception:  # noqa: BLE001
                continue
        if not adds:
            return 0, "no add-to-cart button"
        for b in (adds * 2)[:2]:                 # two additions (the same button twice when there is one)
            try:
                b.click(timeout=2000)
                pg.wait_for_timeout(300)
            except Exception:  # noqa: BLE001
                continue
        after = sorted(numbers_list(visible_text(pg)))
        return (20, "a total changed after adding") if after != before else (0, "nothing changed after adding to the cart")
    finally:
        ctx.close()


def check_moves(r: Runner, url: str) -> tuple[int, str]:
    ctx, pg = r.open(url + "index.html", {"test": True})
    try:
        r.log(pg, 8)
        start = first_visible(pg, "button, [role=button], a", r"ابدأ|ابدا|start|play|العب|بدء")
        if start is not None:
            start.click(timeout=2000)
        pg.keyboard.press("ArrowUp")
        pg.wait_for_timeout(300)
        area = pg.locator("canvas").first if pg.locator("canvas").count() else pg.locator("body")
        a = area.screenshot(timeout=5000)
        pg.wait_for_timeout(900)
        b = area.screenshot(timeout=5000)
        return (20, "the game moves") if a != b else (0, "nothing moved after start")
    finally:
        ctx.close()


def check_fill_compute(r: Runner, url: str) -> tuple[int, str]:
    ctx, pg = r.open(url + "index.html", {"test": True})
    try:
        r.log(pg, 8)
        boxes = pg.locator("input[type=number], input[inputmode=numeric], input[inputmode=decimal], input[type=text], input:not([type])")
        vis = [boxes.nth(i) for i in range(min(boxes.count(), 12)) if boxes.nth(i).is_visible()]
        if len(vis) < 2:
            return 0, "fewer than two number boxes"
        for box, v in zip(vis, ["100000", "5", "4", "1", "1"]):
            box.fill(v)
        before = numbers(visible_text(pg))
        btn = first_visible(pg, "button, input[type=submit], input[type=button], [role=button]", r"احسب|حساب|احتسب|calc|compute")
        if btn is not None:
            btn.click(timeout=2000)
        else:
            vis[-1].press("Enter")
        pg.wait_for_timeout(700)
        new = {n for n in numbers(visible_text(pg)) - before if len(n.split(".")[0]) >= 3}
        return (20, "a result was computed: " + ", ".join(sorted(new)[:3])) if new else (0, "no result appeared")
    finally:
        ctx.close()


def check_pages_form(r: Runner, url: str, files: dict[str, str]) -> tuple[int, str]:
    pages = [p for p in files if p.endswith(".html")]
    score, notes = 0, []
    linked = {norm(m) for m in re.findall(r'href=["\']([^"\'#?:]+\.html)', files.get("index.html", ""))} - {None, "index.html"}
    if len(pages) >= 3 and len([p for p in linked if p in files]) >= 2:
        score += 8
    else:
        notes.append(f"{len(pages)} pages, {len(linked)} linked from home")
    form_page = next((p for p in pages if "<form" in files[p].lower()), None)
    if form_page is None:
        return score, "; ".join(notes + ["no form"])
    ctx, pg = r.open(url + form_page, {"test": True})
    try:
        r.log(pg, 8)
        form = pg.locator("form").first
        before = visible_text(pg)
        sub = first_visible(pg, "form button, form input[type=submit]")
        if sub is None:
            return score, "; ".join(notes + ["no send button"])
        sub.click(timeout=2000)
        pg.wait_for_timeout(400)
        invalid = pg.evaluate("() => !!document.querySelector('form :invalid')")
        if invalid or visible_text(pg) != before:
            score += 4
        else:
            notes.append("an empty form was not stopped")
        for i in range(min(form.locator("input, textarea").count(), 12)):
            f = form.locator("input, textarea").nth(i)
            try:
                if not f.is_visible():
                    continue
                t = (f.get_attribute("type") or "text").lower()
                if t in ("submit", "button", "checkbox", "radio", "hidden", "file"):
                    if t == "checkbox":
                        f.check(timeout=1000)
                    continue
                f.fill({"email": "sara@example.com", "tel": "0500000000", "number": "3", "url": "https://example.com",
                        "date": "2026-12-20"}.get(t, "سارة أحمد" if i == 0 else "مرحبا، أريد عرض سعر لتصميم شعار جديد."))
            except Exception:  # noqa: BLE001
                continue
        before = visible_text(pg)
        sub.click(timeout=2000)
        pg.wait_for_timeout(700)
        after = visible_text(pg)
        if after != before and re.search(r"شكر|تم|نجاح|وصل|استلم|success|thank", after, re.I):
            score += 8
        else:
            notes.append("no success message after a valid form")
        return score, "; ".join(notes) or "pages linked, form checks and answers"
    finally:
        ctx.close()


def check_canvas_sort(r: Runner, url: str) -> tuple[int, str]:
    ctx, pg = r.open(url + "index.html", {"test": True})
    try:
        r.log(pg, 8)
        score, notes = 0, []
        drawn = pg.evaluate("""() => [...document.querySelectorAll('canvas')].some(c => { try { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
            let n = 0; for (let i = 3; i < d.length; i += 16) if (d[i] > 0) n++; return n > 200; } catch (e) { return false; } })""")
        if drawn:
            score += 10
        else:
            notes.append("no chart drawn on a canvas")
        rows = "() => [...document.querySelectorAll('table tbody tr')].map(r => r.innerText.trim()).join('|')"
        first = pg.evaluate(rows)
        heads = pg.locator("table th")
        sorted_ok = False
        for i in range(min(heads.count(), 4)):
            try:
                heads.nth(i).click(timeout=1500)
                pg.wait_for_timeout(300)
                if pg.evaluate(rows) != first and first:
                    sorted_ok = True
                    break
            except Exception:  # noqa: BLE001
                continue
        if sorted_ok:
            score += 10
        else:
            notes.append("the table did not sort on a header click")
        return score, "; ".join(notes) or "chart drawn, table sorts"
    finally:
        ctx.close()


CHECKS = {"add_persist": check_add_persist, "click_changes": check_click_changes, "moves": check_moves,
          "fill_compute": check_fill_compute, "canvas_sort": check_canvas_sort}


# ---------------------------------------------------------------- one task, scored
def score_site(r: Runner, task: dict, reply: dict) -> dict:
    res = parse(reply.get("text", ""), reply.get("finish", ""))
    files = res["files"]
    out = {"task": task["id"], "s": reply.get("s"), "status": reply.get("status"), "files": sorted(files), "parts": {}, "problems": []}
    if "index.html" not in files:
        out["score"] = 0
        out["problems"].append("the reply had no index.html" + (f" (server: {reply.get('status')} {reply.get('error', '')})" if reply.get("status") != 200 else
                                                                   f" ({res['blocks']} file blocks, finish={reply.get('finish')})"))
        return out
    parts = out["parts"]
    parts["format"] = 10
    parts["complete"] = 0 if res["cut"] else 10
    if res["cut"]:
        out["problems"].append("the answer was cut off before the end of " + ", ".join(res["cut"]))
    name = task["id"] + "-" + hashlib.sha1(json.dumps(files, sort_keys=True).encode()).hexdigest()[:8]
    url = r.site(name, files)
    ctx, pg = r.open(url + "index.html", {"test": True, "clicks": True, "wait": 900}, 390, 820)
    try:
        log = r.log(pg, 15)
    finally:
        ctx.close()
    ready = next((m for m in log if m.get("t") == "ready"), None)
    errs = [m for m in log if m.get("t") == "err" and m.get("where") != "resource"]
    on_load = [m for m in errs if not m.get("on")]
    on_click = [m for m in errs if m.get("on")]
    parts["loads"] = 20 if ready and not on_load else 0
    parts["clicks"] = 15 if ready and not on_click else 0
    for m in on_load[:3]:
        out["problems"].append(f"JavaScript error on load: {m.get('msg')}")
    for m in on_click[:3]:
        out["problems"].append(f"JavaScript error when clicking \"{m.get('on')}\": {m.get('msg')}")
    if not ready:
        out["problems"].append("the page did not finish loading within 15 seconds")
    fits = bool(ready) and ready.get("sw", 0) <= ready.get("iw", 0) + 4
    parts["phone"] = 15 if fits else 0
    if ready and not fits:
        out["problems"].append(f"wider than a {ready.get('iw')}px phone ({ready.get('sw')}px): " + "; ".join(ready.get("wide") or []))
    html = files["index.html"]
    title = bool(re.search(r"<title>\s*[^<\s][^<]*</title>", html, re.I))
    viewport = bool(re.search(r"<meta[^>]+name=[\"']viewport", html, re.I))
    rtl = bool(re.search(r"<html[^>]*dir=[\"']rtl", html, re.I))
    parts["basics"] = 3 * title + 3 * viewport + 4 * rtl
    for ok, what in ((title, "no <title>"), (viewport, "no viewport meta"), (rtl, "no dir=rtl on <html>")):
        if not ok:
            out["problems"].append(what)
    fn = task.get("check", "")
    try:
        got, note = check_pages_form(r, url, files) if fn == "pages_form" else CHECKS[fn](r, url) if fn in CHECKS else (0, "no check")
    except Exception as e:  # noqa: BLE001 - a check that cannot run scores nothing
        got, note = 0, f"the check could not run: {str(e)[:120]}"
    parts["task"] = got
    if got < 20:
        out["problems"].append(f"the main feature: {note}")
    out["note"] = note
    out["score"] = sum(parts.values())
    return out


def run_task(api: Api, r: Runner, task: dict, lessons: list[str], level: str = "strong") -> dict:
    msgs = [{"role": "system", "content": system_prompt(lessons)}, {"role": "user", "content": "BUILD REQUEST: " + task["ask"]}]
    reply = api.chat(msgs, level)
    return score_site(r, task, reply)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", default="strong")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--fake", default="", help="a file with a model reply to score instead of asking the server")
    ap.add_argument("--out", default="studio-eval.json")
    a = ap.parse_args()
    tasks = [t for t in TASKS if not a.tasks or t["id"] in a.tasks.split(",")]
    lessons = load_learned().get("lessons") or []
    api = Api(json.loads((SITE / "server.json").read_text(encoding="utf-8"))["api"], os.environ.get("OWNER_KEY", ""))
    r = Runner(os.environ.get("CHROME") or None)
    try:
        results = []
        for t in tasks:
            reply = {"status": 200, "text": Path(a.fake).read_text(encoding="utf-8"), "finish": "stop", "s": 0} if a.fake else None
            res = score_site(r, t, reply) if reply else run_task(api, r, t, lessons, a.level)
            results.append(res)
            print(json.dumps(res, ensure_ascii=False), flush=True)
    finally:
        r.close()
    mean = round(sum(x["score"] for x in results) / max(len(results), 1), 1)
    Path(a.out).write_text(json.dumps({"score": mean, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SCORE", mean)
    return 0


if __name__ == "__main__":
    sys.exit(main())
