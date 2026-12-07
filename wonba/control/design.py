"""Design quality and publishing: draw a design in a real browser at its real size and find what a professional
designer would reject (text cut off or overflowing, elements outside the canvas, overlapping text, low contrast,
tiny type, broken images, too many fonts); then publish a finished page to the WONBA site with its own link.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import sys
import threading
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment

FORMATS = {  # name -> (width, height, label)
    "poster": (1240, 1754, "بوستر A4"), "square": (1080, 1080, "منشور مربع"), "story": (1080, 1920, "ستوري"),
    "landing": (1440, 900, "صفحة هبوط"), "card": (1050, 600, "بطاقة عمل"), "banner": (1500, 500, "بانر"),
    "slide": (1920, 1080, "شريحة عرض"), "mobile": (390, 844, "شاشة جوال"),
}

CHECK_JS = r"""
(() => {
  const W = innerWidth, H = innerHeight, out = [];
  const lum = (c) => { const m = c.match(/\d+(\.\d+)?/g); if (!m) return null; const [r, g, b] = m.slice(0, 3).map(v => { v = v / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const alpha = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return 1; const p = m[1].split(","); return p.length > 3 ? parseFloat(p[3]) : 1; };
  const bgOf = (el) => { for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e); if (s.backgroundImage && s.backgroundImage !== "none") return null; if (alpha(s.backgroundColor) > 0.5) return s.backgroundColor; } return "rgb(255,255,255)"; };
  const texts = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) { const n = walker.currentNode; if (n.textContent.trim().length > 1 && n.parentElement) texts.push(n.parentElement); }
  const uniq = [...new Set(texts)];
  const fonts = new Set();
  for (const el of uniq) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect(), t = el.textContent.trim().slice(0, 40);
    if (s.visibility === "hidden" || s.display === "none" || r.width === 0) continue;
    fonts.add(s.fontFamily.split(",")[0].replace(/["']/g, "").trim());
    if (r.right > W + 2 || r.bottom > H + 2 || r.left < -2 || r.top < -2) out.push({ kind: "outside", text: t, box: [r.left, r.top, r.right, r.bottom].map(Math.round) });
    if (el.scrollWidth > el.clientWidth + 2 && s.overflow !== "visible" && s.overflowX !== "visible") out.push({ kind: "cut_off", text: t });
    const fs = parseFloat(s.fontSize); if (fs < 12) out.push({ kind: "tiny_text", text: t, size: fs });
    const bg = bgOf(el), fg = lum(s.color), bl = bg ? lum(bg) : null;
    if (fg !== null && bl !== null) { const ratio = (Math.max(fg, bl) + 0.05) / (Math.min(fg, bl) + 0.05); const need = fs >= 24 || (fs >= 18.5 && parseInt(s.fontWeight) >= 700) ? 3 : 4.5; if (ratio < need) out.push({ kind: "low_contrast", text: t, ratio: Math.round(ratio * 100) / 100, need }); }
  }
  for (let i = 0; i < uniq.length; i++) for (let j = i + 1; j < uniq.length; j++) {
    const a = uniq[i], b = uniq[j]; if (a.contains(b) || b.contains(a)) continue;
    const r1 = a.getBoundingClientRect(), r2 = b.getBoundingClientRect();
    const ix = Math.min(r1.right, r2.right) - Math.max(r1.left, r2.left), iy = Math.min(r1.bottom, r2.bottom) - Math.max(r1.top, r2.top);
    if (ix > 4 && iy > 4 && ix * iy > 0.25 * Math.min(r1.width * r1.height, r2.width * r2.height)) out.push({ kind: "overlap", text: a.textContent.trim().slice(0, 25) + " ⟷ " + b.textContent.trim().slice(0, 25) });
  }
  for (const img of document.images) if (!img.complete || img.naturalWidth === 0) out.push({ kind: "broken_image", text: img.getAttribute("src") || "" });
  const doc = document.documentElement;
  return { issues: out.slice(0, 40), fonts: [...fonts], page: [doc.scrollWidth, doc.scrollHeight], view: [W, H],
           lang: doc.lang || "", dir: doc.dir || getComputedStyle(document.body).direction, texts: uniq.length };
})()
"""

ISSUE_AR = {"outside": "عنصر خارج حدود التصميم", "cut_off": "نص مقصوص", "tiny_text": "خط صغير جداً", "low_contrast": "تباين ضعيف",
            "overlap": "نصوص متداخلة", "broken_image": "صورة لا تظهر", "too_many_fonts": "خطوط كثيرة", "scroll": "التصميم أطول من مقاسه",
            "no_lang": "لغة/اتجاه الصفحة غير محدد"}


class DesignTools:
    def __init__(self, app):
        self.app = app

    def _page(self, path: str) -> Path:
        p = Path(os.path.expandvars(os.path.expanduser(path)))
        if not p.is_absolute():
            p = Path(self.app.workspace) / p
        if p.is_dir():
            p = p / "index.html"
        if not p.is_file():
            raise FileNotFoundError(f"no design page at {p}")
        return p

    def check(self, path: str, fmt: str = "", width: int = 0, height: int = 0) -> dict:
        """Draw the design at its size and list what must be fixed; the picture goes to the chat."""
        p = self._page(path)
        w, h = (FORMATS[fmt][:2] if fmt in FORMATS else (0, 0))
        w, h = int(width or w or 1440), int(height or h or 900)
        box: dict = {}

        def work():
            try:
                box["r"] = self._check(p, w, h, fixed=fmt not in ("landing", "mobile", ""))
            except BaseException as e:  # noqa: BLE001
                box["e"] = e
        t = threading.Thread(target=work, daemon=True, name="wonba-design-check")
        t.start()
        t.join(120)
        if "e" in box:
            raise box["e"]
        if "r" not in box:
            raise TimeoutError("drawing the design took more than 2 minutes")
        res, shot = box["r"]
        issues = res["issues"]
        if len(res["fonts"]) > 3:
            issues.append({"kind": "too_many_fonts", "text": ", ".join(res["fonts"])})
        if not res["lang"]:
            issues.append({"kind": "no_lang", "text": 'add <html lang="ar" dir="rtl"> (or the right language)'})
        if fmt not in ("landing", "mobile", "") and res["page"][1] > h + 4:
            issues.append({"kind": "scroll", "text": f"page is {res['page'][1]}px tall for a {h}px design"})
        pic = None
        if getattr(self.app, "pictures", None) is not None:
            pic = self.app.pictures.add(shot, "image/jpeg", caption=f"🎨 فحص التصميم: {len(issues)} ملاحظة", source="html")["id"]
        summary = {}
        for i in issues:
            summary[i["kind"]] = summary.get(i["kind"], 0) + 1
        return {"ok": True, "passed": not issues, "size": [w, h], "issues": issues,
                "summary_ar": "، ".join(f"{ISSUE_AR.get(k, k)}: {n}" for k, n in summary.items()) or "لا ملاحظات: جاهز",
                "fonts": res["fonts"], "picture": pic, "path": str(p)}

    def _check(self, p: Path, w: int, h: int, fixed: bool):
        from ..dev.file_operator import browser_executable
        exe = browser_executable()
        if not exe:
            raise RuntimeError("no Chrome or Edge found to draw the design")
        from playwright.sync_api import sync_playwright
        args = ["--no-sandbox"] if sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0 else []
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=exe, headless=True, args=args)
            try:
                pg = b.new_page(viewport={"width": w, "height": h})
                pg.goto(p.resolve().as_uri(), wait_until="load", timeout=30000)
                pg.wait_for_timeout(700)                         # web fonts
                res = pg.evaluate(CHECK_JS)
                shot = pg.screenshot(type="jpeg", quality=85, full_page=not fixed)
                return res, shot
            finally:
                b.close()

    # ------------------------------------------------------------------ publishing to the WONBA site
    def bundle(self, path: str) -> tuple[str, str]:
        """One self-contained page: local CSS, scripts and images are put inside it (the site serves single pages)."""
        p = self._page(path)
        html = p.read_text(encoding="utf-8", errors="replace")
        base = p.parent

        def local(ref: str) -> Path | None:
            if re.match(r"^(https?:|data:|//|#|mailto:)", ref.strip(), re.I):
                return None
            f = (base / ref.split("?")[0].split("#")[0]).resolve()
            return f if f.is_file() and (base.resolve() in f.parents or f.parent == base.resolve()) else None

        def css(m):
            f = local(m.group(1))
            return f"<style>{f.read_text(encoding='utf-8', errors='replace')}</style>" if f else m.group(0)

        def js(m):
            f = local(m.group(1))
            return f"<script>{f.read_text(encoding='utf-8', errors='replace')}</script>" if f else m.group(0)

        def img(m):
            f = local(m.group(2))
            if not f or f.stat().st_size > 1_500_000:
                return m.group(0)
            mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            return f'{m.group(1)}"data:{mime};base64,{base64.b64encode(f.read_bytes()).decode()}"'

        html = re.sub(r'<link[^>]+rel=["\']?stylesheet["\']?[^>]*href=["\']([^"\']+)["\'][^>]*>', css, html, flags=re.I)
        html = re.sub(r'<link[^>]+href=["\']([^"\']+)["\'][^>]*rel=["\']?stylesheet["\']?[^>]*>', css, html, flags=re.I)
        html = re.sub(r'<script[^>]+src=["\']([^"\']+)["\'][^>]*>\s*</script>', js, html, flags=re.I)
        html = re.sub(r'((?:src|href)=)["\']([^"\']+\.(?:png|jpe?g|gif|webp|svg|ico))["\']', img, html, flags=re.I)
        title = (re.search(r"<title>(.*?)</title>", html, re.S | re.I) or [None, base.name])[1].strip()[:120]
        return html, title

    def publish(self, path: str, task_id: str = "") -> dict:
        from ..llm.client import LLMError, http_json
        html, title = self.bundle(path)
        if len(html.encode("utf-8")) > 400_000:
            return {"ok": False, "error": f"the page is {len(html.encode()) // 1024} KB after packing; the site takes up to 400 KB "
                                          "(make the pictures smaller)"}
        models = getattr(self.app, "models", None)
        root = (self.app.settings.get("cloud.server", "") or (models.discover_cloud() if models else "") or "").rstrip("/")
        if not root:
            return {"ok": False, "error": "the WONBA server is not connected (🧠 النموذج ← اتصال)"}
        headers = {}
        try:
            tok = models._secrets().get("wonba-medium", "") if models is not None else ""
            if tok:
                headers["authorization"] = f"Bearer {tok}"
        except Exception:  # noqa: BLE001
            pass
        key = f"page:{Path(path).resolve()}"
        prev = (self.app.db.kv_get(key) if hasattr(self.app.db, "kv_get") else None) or {}
        body = {"html": html, "title": title, **({"id": prev["id"]} if prev.get("id") else {})}
        try:
            r = http_json("POST", root + "/api/pages", body, headers=headers, timeout=60)
        except LLMError as e:
            return {"ok": False, "error": f"the site refused the page: {str(e)[:300]}"}
        url = (r or {}).get("url") or ""
        if not url:
            return {"ok": False, "error": "the site did not return a link"}
        if hasattr(self.app.db, "kv_set"):
            self.app.db.kv_set(key, {"id": r.get("id"), "url": url})
        self.app.audit.record("page_published", path=str(path), url=url)
        return {"ok": True, "url": url, "title": title, "bytes": len(html.encode("utf-8")), "updated": bool(prev.get("id"))}

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}

        def run_check(a, ctx):
            try:
                return self.check(a["path"], a.get("format", ""), a.get("width", 0), a.get("height", 0))
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": f"{type(e).__name__}: {e}"}

        def run_pub(a, ctx):
            try:
                return self.publish(a["path"], ctx.task_id)
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": f"{type(e).__name__}: {e}"}

        reg.register(Tool(
            "design_check", "Draw a design (HTML page) in a real browser at its real size and list what a professional "
            "would fix: text outside the canvas or cut off, overlapping text, low contrast, tiny type, broken images, too "
            "many fonts, wrong page length. Fix every issue and check again until it passes. formats: " +
            ", ".join(f"{k} {v[0]}x{v[1]}" for k, v in FORMATS.items()),
            {"type": "object", "properties": {"path": S, "format": {"type": "string", "enum": list(FORMATS)},
                                              "width": {"type": "integer"}, "height": {"type": "integer"}},
             "required": ["path"]},
            run_check, categories=("read",), group="media", platforms=("windows", "linux", "macos"),
            summary=lambda a: f"check design {a.get('path')}"))
        reg.register(Tool(
            "publish_page", "Publish a finished HTML page/design to the WONBA site and get its own public link (local CSS, "
            "scripts and pictures are packed in; up to 400 KB). Publishing again updates the same link.",
            {"type": "object", "properties": {"path": S}, "required": ["path"]},
            run_pub, assess=lambda a, c: Assessment().add("publish", f"publishes {a.get('path')} on the internet"),
            group="media", network=True, platforms=("windows", "linux", "macos"),
            summary=lambda a: f"publish {a.get('path')} to the WONBA site"))
