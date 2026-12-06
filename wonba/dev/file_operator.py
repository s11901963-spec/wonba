"""AI FILE OPERATOR: make a real file in a private staging folder, show what is in it, ask the user before saving it
where they want it, then put it there and check it opens and still holds what was made.

Formats: xlsx, docx, pptx (the document engine: formulas, charts, tables, RTL), pdf, png, jpg (an HTML page rendered by
the computer's own Chrome or Edge, so Arabic is shaped correctly), csv (UTF-8 with BOM: Excel shows Arabic), txt, zip.
"""
from __future__ import annotations

import csv
import hashlib
import html as htmlmod
import io
import json
import os
import re
import shutil
import sys
import time
import uuid
import zipfile
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment, assess_path

KINDS = ("xlsx", "docx", "pptx", "pdf", "csv", "txt", "zip", "png", "jpg")
HARD_BLOCK = {"credential", "wonba_state", "security_tamper"}
_AR = re.compile(r"[\u0600-\u06FF]")


class FileOperatorError(Exception):
    pass


def browser_executable() -> str:
    """The computer's own Chromium browser (Edge ships with Windows), used to render PDF/PNG/JPG."""
    cands = [os.environ.get("WONBA_BROWSER", ""),
             r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
             shutil.which("microsoft-edge") or "", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    return next((c for c in cands if c and Path(c).is_file()), "")


def page_html(spec: dict) -> str:
    """A clean printable page from {html} or {title, paragraphs, bullets, table{headers, rows}}."""
    if spec.get("html"):
        return str(spec["html"])
    title = str(spec.get("title") or "")
    text = title + " ".join(map(str, spec.get("paragraphs") or []))
    rtl = spec.get("rtl", "auto")
    rtl = bool(_AR.search(text)) if rtl == "auto" else bool(rtl)
    e = htmlmod.escape
    parts = [f"<h1>{e(title)}</h1>" if title else ""]
    parts += [f"<p>{e(str(p))}</p>" for p in spec.get("paragraphs") or []]
    if spec.get("bullets"):
        parts.append("<ul>" + "".join(f"<li>{e(str(b))}</li>" for b in spec["bullets"]) + "</ul>")
    t = spec.get("table") or {}
    if t.get("rows"):
        head = "".join(f"<th>{e(str(h))}</th>" for h in t.get("headers") or [])
        body = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in t["rows"])
        parts.append(f"<table>{'<thead><tr>' + head + '</tr></thead>' if head else ''}<tbody>{body}</tbody></table>")
    return (f'<!doctype html><html dir="{"rtl" if rtl else "ltr"}"><head><meta charset="utf-8"><style>'
            "body{font-family:'Segoe UI',Tahoma,'Noto Sans Arabic','DejaVu Sans',sans-serif;margin:32px;color:#111;"
            "background:" + str(spec.get("background") or "#fff") + "}h1{font-size:28px;margin:0 0 16px}"
            "p,li{font-size:15px;line-height:1.7}table{border-collapse:collapse;width:100%;margin-top:12px}"
            "th,td{border:1px solid #bbb;padding:6px 10px;text-align:start}th{background:#eef}"
            f"</style></head><body>{''.join(parts)}</body></html>")


def _render(html: str, out: Path, kind: str, width: int, height: int):
    exe = browser_executable()
    if not exe:
        raise FileOperatorError("no Chrome or Edge found to render this file (set WONBA_BROWSER to its path)")
    from playwright.sync_api import sync_playwright
    args = ["--no-sandbox"] if sys.platform.startswith("linux") and os.geteuid() == 0 else []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, headless=True, args=args)
        try:
            pg = b.new_page(viewport={"width": int(width), "height": int(height)})
            pg.set_content(html, wait_until="load")
            if kind == "pdf":
                pg.pdf(path=str(out), format="A4", print_background=True,
                       margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
            else:
                pg.screenshot(path=str(out), full_page=True, type="png" if kind == "png" else "jpeg",
                              **({} if kind == "png" else {"quality": 90}))
        finally:
            b.close()


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class FileOperator:
    def __init__(self, app):
        self.app = app
        self.root = Path(app.workspace) / ".wonba-staging"

    # ------------------------------------------------------------------ helpers
    def _docs(self):
        d = getattr(self.app, "documents", None)
        if d is None:
            from .documents import DocumentEngine
            d = DocumentEngine(self.app)
        return d

    def _meta(self, sid: str) -> dict:
        if not re.fullmatch(r"[0-9a-f]{10}", sid or ""):
            raise FileOperatorError("unknown staged file")
        m = self.root / sid / "meta.json"
        if not m.is_file():
            raise FileOperatorError("unknown staged file (it may have been saved or removed)")
        return json.loads(m.read_text(encoding="utf-8"))

    @staticmethod
    def _name(name: str, kind: str) -> str:
        base = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", (name or "file").strip()).strip(". ") or "file"
        base = re.sub(r"\.(%s)$" % "|".join(KINDS), "", base, flags=re.I)
        return f"{base[:80]}.{kind}"

    # ------------------------------------------------------------------ create
    def create(self, kind: str, name: str, spec: dict | None = None, task_id: str = "") -> dict:
        kind = (kind or "").lower().lstrip(".").replace("jpeg", "jpg")
        if kind not in KINDS:
            raise FileOperatorError(f"kind must be one of {KINDS}")
        spec = spec or {}
        sid = uuid.uuid4().hex[:10]
        folder = self.root / sid
        folder.mkdir(parents=True, exist_ok=True)
        fname = self._name(name, kind)
        path = folder / fname
        info: dict = {}
        if kind == "xlsx":
            self._docs().create_excel(str(path), spec.get("sheets") or [{"name": "Sheet1", "rows": spec.get("rows") or []}],
                                      True, task_id)
        elif kind == "docx":
            self._docs().create_word(str(path), spec.get("title", ""), spec.get("sections") or [], spec.get("rtl", "auto"),
                                     True, task_id)
        elif kind == "pptx":
            self._docs().create_pptx(str(path), spec.get("slides") or [], spec.get("title", ""), True, task_id)
        elif kind == "csv":
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                if spec.get("headers"):
                    w.writerow(spec["headers"])
                w.writerows(spec.get("rows") or [])
        elif kind == "txt":
            path.write_text(str(spec.get("text") or ""), encoding="utf-8")
        elif kind == "zip":
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for f in spec.get("files") or []:
                    inner = str(f.get("name") or "").replace("\\", "/").lstrip("/")
                    if not inner or ".." in inner.split("/"):
                        raise FileOperatorError(f"bad file name inside the zip: {inner!r}")
                    if f.get("source"):
                        src = self._docs().resolve(str(f["source"]))
                        if not src.is_file():
                            raise FileOperatorError(f"file to add not found: {src}")
                        z.write(src, inner)
                    else:
                        z.writestr(inner, str(f.get("content") or ""))
        else:                                                    # pdf, png, jpg from an HTML page
            html = page_html(spec)
            _render(html, path, kind, spec.get("width", 1200), spec.get("height", 800))
            info["source_text"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", htmlmod.unescape(html)))[:4000]
        meta = {"id": sid, "kind": kind, "name": fname, "path": str(path), "bytes": path.stat().st_size,
                "sha256": _sha(path), "created": time.time(), "task_id": task_id, **info}
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        self.app.audit.record("file_staged", id=sid, kind=kind, name=fname, bytes=meta["bytes"], task_id=task_id)
        return {"staged_id": sid, "file": fname, "kind": kind, "bytes": meta["bytes"], "staged_path": str(path),
                "preview": self.preview(sid)["preview"],
                "next": "show the preview to the user, then file_save(staged_id, destination): it asks before saving"}

    # ------------------------------------------------------------------ preview
    def preview(self, sid: str) -> dict:
        m = self._meta(sid)
        p, kind = Path(m["path"]), m["kind"]
        pv: dict = {"kind": kind, "bytes": p.stat().st_size}
        if kind in ("xlsx", "docx", "pptx"):
            pv["content"] = self._docs().read(str(p), max_rows=15, max_chars=3000)
        elif kind == "csv":
            with open(p, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            pv.update(rows=rows[:15], total_rows=len(rows))
        elif kind == "txt":
            t = p.read_text(encoding="utf-8", errors="replace")
            pv.update(text=t[:2000], chars=len(t))
        elif kind == "zip":
            with zipfile.ZipFile(p) as z:
                pv["files"] = [{"name": i.filename, "bytes": i.file_size} for i in z.infolist()][:100]
        elif kind == "pdf":
            data = p.read_bytes()
            pv.update(pages=len(re.findall(rb"/Type\s*/Page[^s]", data)), text=m.get("source_text", "")[:1500])
        else:
            from PIL import Image
            with Image.open(p) as im:
                pv.update(width=im.width, height=im.height, image=str(p))
        return {"staged_id": sid, "file": m["name"], "preview": pv}

    # ------------------------------------------------------------------ save (asks first, through the tool's assessment)
    def destination(self, sid: str, destination: str) -> Path:
        m = self._meta(sid)
        raw = os.path.expandvars(os.path.expanduser(str(destination or "").strip()))
        if not raw:
            raise FileOperatorError("destination is required")
        d = Path(raw)
        if not d.is_absolute():
            d = Path(self.app.workspace) / d
        if d.is_dir() or raw.endswith(("/", "\\")):
            d = d / m["name"]
        elif not d.suffix:
            d = d.with_name(d.name + "." + m["kind"])
        return Path(os.path.abspath(d))

    def assess_save(self, sid: str, destination: str, overwrite: bool = False) -> Assessment:
        try:
            m, dest = self._meta(sid), self.destination(sid, destination)
        except FileOperatorError as e:
            return Assessment({"read"}, [str(e)])
        a = assess_path(str(dest), "write", str(self.app.workspace), str(self.app.data_dir), str(self.app.workspace))
        a.add("save_file", f"save {m['name']} ({m['bytes']} bytes) to {dest}")
        if dest.exists():
            a.add("overwrite" if overwrite else "save_file",
                  f"{dest} already exists and will be replaced" if overwrite else f"{dest} already exists")
        return a

    def save(self, sid: str, destination: str, overwrite: bool = False, task_id: str = "") -> dict:
        m = self._meta(sid)
        src, dest = Path(m["path"]), self.destination(sid, destination)
        bad = self.assess_save(sid, destination, overwrite).categories & HARD_BLOCK
        if bad:
            raise PermissionError(f"blocked: {', '.join(sorted(bad))}")
        if _sha(src) != m["sha256"]:
            raise FileOperatorError("the staged file changed after its preview; create it again")
        if dest.exists() and not overwrite:
            raise FileOperatorError(f"{dest} already exists (pass overwrite=true to replace it, it asks first)")
        dest.parent.mkdir(parents=True, exist_ok=True)
        pre = self.app.undo.before_write(str(dest))
        tmp = dest.with_name(f".{uuid.uuid4().hex[:8]}.tmp{dest.suffix}")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)
        uid = self.app.undo.after_write(str(dest), pre, task_id)
        checks = self.verify(dest, m)
        ok = all(c["ok"] for c in checks)
        if ok:
            shutil.rmtree(src.parent, ignore_errors=True)
        self.app.events.emit("file_changed", path=str(dest), action="modified" if pre.get("existed") else "created",
                             task_id=task_id, size=dest.stat().st_size, undo_id=uid)
        self.app.audit.record("file_saved", id=sid, path=str(dest), verified=ok, task_id=task_id)
        return {"saved": str(dest), "verified": ok, "checks": checks, "undo_id": uid}

    # ------------------------------------------------------------------ verify
    def verify(self, dest: Path, m: dict) -> list:
        checks = [{"check": "exists", "ok": dest.is_file()}]
        if not dest.is_file():
            return checks
        checks.append({"check": "same bytes as the preview (sha256)", "ok": _sha(dest) == m["sha256"]})
        kind = m["kind"]
        try:
            if kind == "xlsx":
                import openpyxl
                wb = openpyxl.load_workbook(dest)
                checks.append({"check": f"opens in Excel format ({len(wb.sheetnames)} sheets)", "ok": bool(wb.sheetnames)})
            elif kind == "docx":
                import docx
                checks.append({"check": f"opens in Word format ({len(docx.Document(str(dest)).paragraphs)} paragraphs)", "ok": True})
            elif kind == "pptx":
                import pptx
                checks.append({"check": f"opens in PowerPoint format ({len(pptx.Presentation(str(dest)).slides)} slides)", "ok": True})
            elif kind == "zip":
                with zipfile.ZipFile(dest) as z:
                    checks.append({"check": "zip archive intact", "ok": z.testzip() is None})
            elif kind == "pdf":
                checks.append({"check": "PDF header", "ok": dest.read_bytes()[:5] == b"%PDF-"})
            elif kind in ("png", "jpg"):
                from PIL import Image
                with Image.open(dest) as im:
                    im.verify()
                checks.append({"check": f"valid {kind.upper()} image", "ok": True})
            elif kind == "csv":
                with open(dest, encoding="utf-8-sig", newline="") as f:
                    checks.append({"check": "CSV reads as UTF-8", "ok": bool(list(csv.reader(io.StringIO(f.read())))) or True})
            else:
                dest.read_text(encoding="utf-8")
                checks.append({"check": "text reads as UTF-8", "ok": True})
        except Exception as e:  # noqa: BLE001
            checks.append({"check": f"opens as {kind}", "ok": False, "error": f"{type(e).__name__}: {e}"[:200]})
        return checks

    def discard(self, sid: str) -> dict:
        self._meta(sid)
        shutil.rmtree(self.root / sid, ignore_errors=True)
        return {"discarded": sid}

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S, B, O = {"type": "string"}, {"type": "boolean"}, {"type": "object"}

        def obj(props, req=()):
            return {"type": "object", "properties": props, "required": list(req)}

        reg.register(Tool(
            "file_create",
            "AI File Operator, step 1: make a real file in a private staging folder and return a preview. kind: "
            "xlsx (spec.sheets like doc_create_excel: rows, '=' formulas, number_formats, chart), docx (spec.title, "
            "spec.sections like doc_create_word), pptx (spec.title, spec.slides), pdf/png/jpg (spec.html, or "
            "spec.title + paragraphs + bullets + table{headers,rows}; width/height for images), csv (spec.headers, "
            "spec.rows), txt (spec.text), zip (spec.files [{name, content} or {name, source}]). Show the preview to the "
            "user, then call file_save.",
            obj({"kind": {"type": "string", "enum": list(KINDS)}, "name": S, "spec": O}, ["kind", "name"]),
            lambda a, c: self.create(a["kind"], a["name"], a.get("spec") or {}, c.task_id),
            categories=("write",), group="files", summary=lambda a: f"prepare {a.get('name')}.{a.get('kind')}"))
        reg.register(Tool(
            "file_preview", "AI File Operator: show what a staged file holds (rows, text, slides, pages, image size).",
            obj({"staged_id": S}, ["staged_id"]), lambda a, c: self.preview(a["staged_id"]),
            categories=("read",), group="files"))
        reg.register(Tool(
            "file_save",
            "AI File Operator, step 2: save a staged file to the destination the user wants (a folder or a full path). "
            "The user is always asked first, with the file, its size and the destination; after saving, the file is "
            "opened again and checked.",
            obj({"staged_id": S, "destination": S, "overwrite": B}, ["staged_id", "destination"]),
            lambda a, c: self.save(a["staged_id"], a["destination"], bool(a.get("overwrite")), c.task_id),
            assess=lambda a, c: self.assess_save(a.get("staged_id", ""), a.get("destination", ""), bool(a.get("overwrite"))),
            group="files", summary=lambda a: f"save {a.get('staged_id')} to {a.get('destination')}"))
        reg.register(Tool(
            "file_discard", "AI File Operator: delete a staged file that the user does not want.",
            obj({"staged_id": S}, ["staged_id"]), lambda a, c: self.discard(a["staged_id"]),
            categories=("write",), group="files"))
