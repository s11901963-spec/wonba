"""Browser control: a real Chrome/Edge window driven by WONBA (open, read, click, type, choose, submit, download,
upload, screenshot). It uses its own profile, never the user's signed-in browser. Every page element the model may
act on gets a number; sending anything (a form, an upload, a "pay/send/delete" button) asks the user each time, and
password fields are never typed into."""
from __future__ import annotations

import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment

SENSITIVE = re.compile(r"(?i)(إرسال|ارسل|أرسل|send|submit|pay|ادفع|دفع|buy|شراء|اشتر|order|اطلب|delete|حذف|احذف|confirm|"
                       r"تأكيد|أكد|publish|نشر|انشر|checkout|transfer|تحويل|حوّل|sign up|register|سجّل|post\b|تبرع|donate)")
COLLECT = r"""() => {
  const out = []; let n = 0;
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.display !== "none"; };
  const label = (e) => {
    if (e.labels && e.labels[0]) return e.labels[0].innerText;
    return e.getAttribute("aria-label") || e.getAttribute("placeholder") || e.getAttribute("title") || e.innerText || e.value || e.getAttribute("name") || "";
  };
  document.querySelectorAll('a[href],button,input,textarea,select,[role=button],[onclick]').forEach((e) => {
    if (!vis(e) || out.length >= 120) return;
    if (e.tagName === "INPUT" && e.type === "hidden") return;
    n += 1; e.setAttribute("data-wonba-ref", String(n));
    const form = e.form || e.closest("form");
    out.push({ ref: n, tag: e.tagName.toLowerCase(), type: (e.getAttribute("type") || "").toLowerCase(),
      text: String(label(e)).replace(/\s+/g, " ").trim().slice(0, 80), name: e.getAttribute("name") || "",
      href: e.tagName === "A" ? e.href : "", in_form: !!form,
      submits: (e.tagName === "BUTTON" && (e.type || "submit") === "submit" && !!form) || (e.tagName === "INPUT" && e.type === "submit") });
  });
  return out;
}"""


class BrowserError(Exception):
    pass


class BrowserController:
    """All Playwright calls run on one thread of their own (its objects belong to the thread that made them)."""

    def __init__(self, app):
        self.app = app
        self._q: queue.Queue = queue.Queue()
        self._thread = None
        self._pw = self._ctx = self._page = None
        self.elements: list = []
        self.downloads = Path(app.workspace) / "downloads"

    # ------------------------------------------------------------------ the browser thread
    def _loop(self):
        while True:
            fn, box, done = self._q.get()
            if fn is None:
                break
            try:
                box["value"] = fn()
            except Exception as e:  # noqa: BLE001
                box["error"] = e
            done.set()

    def _call(self, fn, timeout: float = 120):
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, daemon=True, name="wonba-browser")
            self._thread.start()
        box, done = {}, threading.Event()
        self._q.put((fn, box, done))
        if not done.wait(timeout):
            raise BrowserError("the browser did not answer in time")
        if "error" in box:
            e = box["error"]
            raise e if isinstance(e, (BrowserError, PermissionError)) else BrowserError(f"{type(e).__name__}: {e}")
        return box.get("value")

    def _ensure(self):
        if self._page is not None and not self._page.is_closed():
            return self._page
        from playwright.sync_api import sync_playwright
        from ..dev.file_operator import browser_executable
        exe = browser_executable()
        if not exe:
            raise BrowserError("no Chrome or Edge found on this computer (set WONBA_BROWSER to its path)")
        headless = bool(self.app.settings.get("browser.headless", False)) or (
            sys.platform.startswith("linux") and not os.environ.get("DISPLAY"))
        args = ["--no-sandbox"] if sys.platform.startswith("linux") and os.geteuid() == 0 else []
        if self._pw is None:
            self._pw = sync_playwright().start()
        profile = Path(self.app.data_dir) / "browser-profile"           # WONBA's own profile, not the user's
        self._ctx = self._pw.chromium.launch_persistent_context(
            str(profile), executable_path=exe, headless=headless, args=args, accept_downloads=True,
            viewport={"width": 1280, "height": 860}, locale="ar-SA")
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        return self._page

    def _snapshot(self, max_chars: int = 3000) -> dict:
        pg = self._page
        self.elements = pg.evaluate(COLLECT)
        text = re.sub(r"\n{3,}", "\n\n", pg.inner_text("body") if pg.query_selector("body") else "")
        return {"url": pg.url, "title": pg.title(), "text": text[:max_chars], "elements": self.elements,
                "hint": "act on an element by its ref number"}

    def _el(self, ref: int):
        pg = self._page
        if pg is None:
            raise BrowserError("no page is open: use browser_open first")
        h = pg.query_selector(f'[data-wonba-ref="{int(ref)}"]')
        if h is None:
            raise BrowserError(f"element {ref} is not on the page any more: read the page again")
        return h

    def element(self, ref) -> dict:
        try:
            return next((e for e in self.elements if e["ref"] == int(ref)), {})
        except (TypeError, ValueError):
            return {}

    # ------------------------------------------------------------------ actions
    def open(self, url: str) -> dict:
        if not re.match(r"^https?://", url or ""):
            raise BrowserError("the address must start with http:// or https://")

        def go():
            pg = self._ensure()
            pg.goto(url, wait_until="domcontentloaded", timeout=45000)
            return self._snapshot()
        out = self._call(go)
        self.app.events.emit("browser_page", url=out["url"], title=out["title"])
        return out

    def read(self, max_chars: int = 6000) -> dict:
        return self._call(lambda: self._snapshot(max_chars))

    def click(self, ref: int) -> dict:
        def go():
            h = self._el(ref)
            before = self._page.url
            h.click(timeout=15000)
            try:
                self._page.wait_for_load_state("domcontentloaded", timeout=8000)
            except Exception:  # noqa: BLE001 - a click that does not navigate
                pass
            time.sleep(0.3)
            out = self._snapshot()
            out["navigated"] = out["url"] != before
            return out
        return self._call(go)

    def type(self, ref: int, text: str, submit: bool = False) -> dict:
        def go():
            h = self._el(ref)
            if (h.get_attribute("type") or "").lower() == "password":
                raise PermissionError("WONBA never types into password fields: the user types passwords")
            h.fill(str(text), timeout=15000)
            if submit:
                h.press("Enter")
                try:
                    self._page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(0.3)
            return self._snapshot(1500)
        return self._call(go)

    def choose(self, ref: int, value: str) -> dict:
        return self._call(lambda: (self._el(ref).select_option(label=str(value)) or True) and self._snapshot(1500))

    def download(self, ref: int) -> dict:
        def go():
            self.downloads.mkdir(parents=True, exist_ok=True)
            with self._page.expect_download(timeout=60000) as d:
                self._el(ref).click()
            dl = d.value
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", dl.suggested_filename or "download")
            dest = self.downloads / name
            if dest.exists():
                dest = dest.with_name(f"{dest.stem}-{int(time.time())}{dest.suffix}")
            dl.save_as(str(dest))
            return {"saved": str(dest), "bytes": dest.stat().st_size, "from": dl.url}
        out = self._call(go)
        self.app.events.emit("file_changed", path=out["saved"], action="created", size=out["bytes"])
        return out

    def upload(self, ref: int, path: str) -> dict:
        p = Path(os.path.expanduser(path))
        if not p.is_absolute():
            p = Path(self.app.workspace) / p
        if not p.is_file():
            raise BrowserError(f"file not found: {p}")
        return self._call(lambda: (self._el(ref).set_input_files(str(p)) or True) and {"attached": str(p), **self._snapshot(800)})

    def screenshot(self) -> dict:
        def go():
            if self._page is None:
                raise BrowserError("no page is open")
            out = Path(self.app.settings.sub("screenshots")) / f"browser-{int(time.time() * 1000)}.png"
            self._page.screenshot(path=str(out))
            return {"path": str(out), "url": self._page.url}
        return self._call(go)

    def view(self) -> bytes | None:
        """The current page as a JPEG for the live view (None when no page is open)."""
        if self._page is None or self._thread is None:
            return None
        return self._call(lambda: None if self._page is None or self._page.is_closed()
                          else self._page.screenshot(type="jpeg", quality=60), timeout=15)

    def state(self) -> dict:
        if self._page is None:
            return {"open": False}
        try:
            return self._call(lambda: {"open": True, "url": self._page.url, "title": self._page.title()}, timeout=10)
        except Exception:  # noqa: BLE001
            return {"open": False}

    def back(self) -> dict:
        return self._call(lambda: (self._page.go_back(wait_until="domcontentloaded") or True) and self._snapshot())

    def close(self) -> dict:
        def go():
            if self._ctx is not None:
                self._ctx.close()
            if self._pw is not None:
                self._pw.stop()
            self._ctx = self._page = self._pw = None
            return {"closed": True}
        if self._thread is None:
            return {"closed": True}
        out = self._call(go)
        self._q.put((None, None, None))
        self._thread = None
        return out

    # ------------------------------------------------------------------ approvals
    def assess_click(self, ref) -> Assessment:
        e = self.element(ref)
        a = Assessment({"network"}, [f"click «{e.get('text', '')}» on the page"])
        if e.get("submits") or SENSITIVE.search(e.get("text", "")):
            a.add("network_send", f"«{e.get('text', '')}» sends or confirms something on the website")
        return a

    def assess_type(self, ref, submit: bool) -> Assessment:
        e = self.element(ref)
        if e.get("type") == "password":
            return Assessment({"credential"}, ["a password field: the user types passwords, never WONBA"])
        a = Assessment({"network"}, [f"type into «{e.get('text') or e.get('name')}»"])
        if submit:
            a.add("network_send", "pressing Enter sends the form")
        return a

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        I, S, B = {"type": "integer"}, {"type": "string"}, {"type": "boolean"}

        def obj(p, r=()):
            return {"type": "object", "properties": p, "required": list(r)}

        def t(name, desc, params, fn, cats=("network",), assess=None, summary=None):
            reg.register(Tool(name, desc, params, fn, assess=assess, categories=cats, group="browser",
                              network=True, summary=summary))

        t("browser_open", "Open a web page in WONBA's own browser window and read it: text and numbered elements "
          "(links, buttons, fields).", obj({"url": S}, ["url"]), lambda a, c: self.open(a["url"]),
          summary=lambda a: f"open {a.get('url')}")
        t("browser_read", "Read the current page again (text and numbered elements).", obj({"max_chars": I}),
          lambda a, c: self.read(int(a.get("max_chars") or 6000)))
        t("browser_click", "Click a numbered element. Buttons that send, pay, delete or confirm ask the user first.",
          obj({"ref": I}, ["ref"]), lambda a, c: self.click(a["ref"]),
          assess=lambda a, c: self.assess_click(a.get("ref")),
          summary=lambda a: f"click «{self.element(a.get('ref')).get('text', a.get('ref'))}»")
        t("browser_type", "Type into a numbered field (never a password field). submit=true presses Enter, which asks first.",
          obj({"ref": I, "text": S, "submit": B}, ["ref", "text"]),
          lambda a, c: self.type(a["ref"], a["text"], bool(a.get("submit"))),
          assess=lambda a, c: self.assess_type(a.get("ref"), bool(a.get("submit"))),
          summary=lambda a: f"type {str(a.get('text'))[:60]!r} into «{self.element(a.get('ref')).get('text', '')}»")
        t("browser_choose", "Choose an option of a numbered drop-down by its visible text.",
          obj({"ref": I, "value": S}, ["ref", "value"]), lambda a, c: self.choose(a["ref"], a["value"]))
        t("browser_download", "Click a numbered download link or button and save the file in the workspace's downloads "
          "folder (asks first).", obj({"ref": I}, ["ref"]), lambda a, c: self.download(a["ref"]),
          cats=("network", "download"), summary=lambda a: f"download from «{self.element(a.get('ref')).get('text', '')}»")
        t("browser_upload", "Attach a file from the workspace to a numbered file field (asks first: the file leaves "
          "this computer when the form is sent).", obj({"ref": I, "path": S}, ["ref", "path"]),
          lambda a, c: self.upload(a["ref"], a["path"]), cats=("network", "network_send"),
          summary=lambda a: f"attach {a.get('path')}")
        t("browser_screenshot", "Take a picture of the current page.", obj({}), lambda a, c: self.screenshot())
        t("browser_back", "Go back one page.", obj({}), lambda a, c: self.back())
        t("browser_close", "Close WONBA's browser window.", obj({}), lambda a, c: self.close())
