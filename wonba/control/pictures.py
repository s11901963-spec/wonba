"""Pictures in the chat: WONBA shows the user real pictures while it works.

Sources:
  screen   the real screen right now
  browser  the page open in WONBA's own browser
  html     an HTML file (a site WONBA built, say) rendered by the computer's own Chrome/Edge
  file     an image file (png, jpg, gif, webp)

A picture stays in this computer's memory (the newest 40) and appears in the chat.
The model only gets the picture's id and size, never the picture itself, so nothing
leaves the computer. A picture of a file outside the workspace follows the same
read approval as reading that file.
"""
from __future__ import annotations

import io
import os
import sys
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from ..agent.tools import Tool

KEEP = 40
MAX_SIDE = 1920
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
        ".webp": "image/webp"}
SOURCES = ("screen", "browser", "html", "file")
SOURCES_AR = {"screen": "الشاشة", "browser": "صفحة المتصفح", "html": "صفحة أو موقع", "file": "ملف صورة"}


class PictureError(Exception):
    pass


def _size(data: bytes) -> tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            return im.width, im.height
    except Exception:  # noqa: BLE001
        return 0, 0


def _jpeg(img, quality: int = 82) -> bytes:
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


class Pictures:
    def __init__(self, app):
        self.app = app
        self._items: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ store
    def add(self, data: bytes, mime: str, caption: str = "", source: str = "", task_id: str = "",
            announce: bool = True) -> dict:
        if not data:
            raise PictureError("the picture is empty")
        w, h = _size(data)
        meta = {"id": uuid.uuid4().hex[:12], "mime": mime, "caption": (caption or "")[:300], "source": source,
                "width": w, "height": h, "bytes": len(data), "ts": time.time()}
        with self._lock:
            self._items[meta["id"]] = {**meta, "data": data}
            while len(self._items) > KEEP:
                self._items.popitem(last=False)
        if announce:
            self.app.events.emit("chat_image", task_id=task_id, **meta)
        return meta

    def get(self, pid: str):
        with self._lock:
            it = self._items.get(pid)
        return (it["data"], it["mime"]) if it else None

    def list(self) -> list[dict]:
        with self._lock:
            return [{k: v for k, v in it.items() if k != "data"} for it in self._items.values()]

    # ------------------------------------------------------------------ sources
    def grab_screen(self) -> bytes:
        from PIL import ImageGrab
        if os.name == "nt":
            img = ImageGrab.grab(all_screens=True)
        elif sys.platform == "darwin":
            img = ImageGrab.grab()
        elif os.environ.get("DISPLAY"):
            img = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
        else:
            raise PictureError("this computer has no screen to capture (no display)")
        return _jpeg(img)

    def grab_browser(self) -> bytes:
        br = getattr(self.app, "browser", None)
        data = br.view() if br is not None else None
        if not data:
            raise PictureError("WONBA's browser has no page open: open one with browser_open first")
        return data

    def render_html(self, path: Path, width: int = 1280, height: int = 800, full_page: bool = False) -> bytes:
        """Draw the page on a thread of its own: the browser's sync API refuses threads that run an event loop."""
        box: dict = {}

        def work():
            try:
                box["data"] = self._render_html(path, width, height, full_page)
            except BaseException as e:  # noqa: BLE001
                box["error"] = e
        t = threading.Thread(target=work, name="wonba-picture", daemon=True)
        t.start()
        t.join(90)
        if t.is_alive():
            raise PictureError("drawing the page took more than 90 seconds")
        if "error" in box:
            raise box["error"]
        return box["data"]

    def _render_html(self, path: Path, width: int, height: int, full_page: bool) -> bytes:
        from ..dev.file_operator import browser_executable
        exe = browser_executable()
        if not exe:
            raise PictureError("no Chrome or Edge found to draw the page (set WONBA_BROWSER to its path)")
        from playwright.sync_api import sync_playwright
        offline = bool(getattr(self.app, "offline", False))
        args = ["--no-sandbox"] if sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0 else []
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=exe, headless=True, args=args)
            try:
                pg = b.new_page(viewport={"width": int(width), "height": int(height)})
                if offline:  # offline mode: the page may use its own files only
                    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file:", "data:"))
                             else r.abort())
                pg.goto(path.resolve().as_uri(), wait_until="load", timeout=30000)
                pg.wait_for_timeout(400)
                return pg.screenshot(type="jpeg", quality=82, full_page=bool(full_page))
            finally:
                b.close()

    def _path(self, path: str) -> Path:
        files = getattr(self.app, "files", None)
        if files is not None:
            return files.resolve(path)
        p = Path(os.path.expanduser(path or "."))
        return p if p.is_absolute() else Path(self.app.workspace) / p

    # ------------------------------------------------------------------ the tool
    def show(self, source: str, path: str = "", caption: str = "", width: int = 1280, height: int = 800,
             full_page: bool = False, task_id: str = "") -> dict:
        source = (source or "").strip().lower()
        if source not in SOURCES:
            raise PictureError(f"source must be one of: {', '.join(SOURCES)}")
        if source == "screen":
            data, mime = self.grab_screen(), "image/jpeg"
        elif source == "browser":
            data, mime = self.grab_browser(), "image/jpeg"
        else:
            if not path:
                raise PictureError(f"source '{source}' needs a path")
            p = self._path(path)
            if p.is_dir() and source == "html":
                p = p / "index.html"
            if not p.is_file():
                raise PictureError(f"file not found: {p}")
            if source == "html":
                if p.suffix.lower() not in (".html", ".htm"):
                    raise PictureError("source 'html' needs an .html file")
                data, mime = self.render_html(p, width, height, full_page), "image/jpeg"
            else:
                mime = MIME.get(p.suffix.lower())
                if not mime:
                    raise PictureError("not a picture file (png, jpg, gif or webp)")
                data = p.read_bytes()
                if len(data) > 12 * 1024 * 1024:
                    from PIL import Image
                    with Image.open(io.BytesIO(data)) as im:
                        data, mime = _jpeg(im.copy()), "image/jpeg"
        meta = self.add(data, mime, caption, source, task_id)
        return {"shown": True, "picture_id": meta["id"], "width": meta["width"], "height": meta["height"],
                "bytes": meta["bytes"], "note": "the user sees this picture in the chat now"}

    def _assess(self, a: dict, c):
        files = getattr(self.app, "files", None)
        if a.get("source") in ("html", "file") and a.get("path") and files is not None:
            return files.assess(a["path"], "read")
        return None

    def register_tools(self, reg):
        S, I, B = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
        params = {"type": "object", "properties": {
            "source": {"type": "string", "enum": list(SOURCES)}, "path": S, "caption": S,
            "width": I, "height": I, "full_page": B}, "required": ["source"]}

        def assess(a, c):
            r = self._assess(a, c)
            if r is not None:
                return r
            from ..core.risk import Assessment  # read-only picture for the user's own eyes
            return Assessment(categories={"read"}, reasons=["show a picture in the chat"])

        reg.register(Tool(
            "show_image",
            "Show the user a real picture in the chat while you work: source=screen (the real screen now), "
            "browser (the page in WONBA's browser), html (an .html file or a folder with index.html, e.g. a site you "
            "built, drawn by Chrome/Edge; width/height/full_page), file (a png/jpg/gif/webp). Add a short Arabic "
            "caption. Use it whenever the user asks to see pictures, after building or changing something visual, "
            "and to show progress. You never see the picture yourself; you get its id and size.",
            params,
            lambda a, c: self.show(a.get("source", ""), a.get("path", ""), a.get("caption", ""),
                                   int(a.get("width") or 1280), int(a.get("height") or 800),
                                   bool(a.get("full_page")), c.task_id),
            assess=assess, group="media",
            summary=lambda a: f"عرض صورة: {SOURCES_AR.get(a.get('source'), a.get('source'))}"
                              f"{' — ' + str(a['path']) if a.get('path') else ''}"))
