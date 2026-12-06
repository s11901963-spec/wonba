"""Site look that the owner can change by asking: colors, logo, name, custom CSS.

Every saved look is a new version (history kept, rollback creates a new version). Everything is validated
on the server: no external URLs, no scripts, no event handlers, size limits. A platform model (the gateway's
"strong" tier) can draft a new look from a plain request; the owner previews it and approves before saving.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from xml.etree import ElementTree as ET

SQL = """CREATE TABLE IF NOT EXISTS site_themes(id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL,
          user_id INTEGER, note TEXT NOT NULL DEFAULT '', data TEXT NOT NULL)"""

VAR_RX = re.compile(r"^--[a-z0-9-]{1,30}$", re.I)
BAD_VAL = re.compile(r"[;{}<>\\]|url\(|expression|javascript:|@import", re.I)
BAD_CSS = re.compile(r"@import|@font-face|url\(\s*['\"]?(?!#)|expression\s*\(|javascript:|</?\s*style|behavior\s*:|-moz-binding", re.I)
SVG_NS = "http://www.w3.org/2000/svg"
BLOCKED_TAGS = {"script", "foreignobject", "iframe", "object", "embed", "image", "a", "style", "use"}
THEME_VARS = ["--bg", "--panel", "--panel2", "--ink", "--mute", "--line", "--pri", "--blu", "--acc", "--ok", "--bad", "--warn"]
DEFAULT_LOGO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><defs><linearGradient id="wg" x1="0" y1="0" x2="1" y2="1">'
                '<stop offset="0" stop-color="#7c3aed"/><stop offset="1" stop-color="#2563eb"/></linearGradient></defs>'
                '<rect x="2" y="2" width="44" height="44" rx="12" fill="url(#wg)"/><path d="M10 15l6.5 19 7.5-14 7.5 14 6.5-19" '
                'fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/></svg>')


class ThemeError(ValueError):
    pass


def _vars(obj) -> dict:
    if isinstance(obj, str):
        obj = dict(p.split(":", 1) for p in re.split(r";|\n", obj) if ":" in p)
    if obj is None:
        return {}
    if not isinstance(obj, dict) or len(obj) > 60:
        raise ThemeError("المتغيرات يجب أن تكون قائمة (60 متغيراً كحد أقصى)")
    out = {}
    for k, v in obj.items():
        k = str(k).strip()
        k = k if k.startswith("--") else "--" + k
        v = str(v).strip()
        if not VAR_RX.match(k):
            raise ThemeError(f"اسم متغير غير صالح: {k[:40]}")
        if not v or len(v) > 200 or BAD_VAL.search(v):
            raise ThemeError(f"قيمة غير مسموحة للمتغير {k}")
        out[k] = v
    return out


def clean_svg(svg: str) -> str:
    svg = (svg or "").strip()
    if not svg:
        return ""
    if len(svg) > 20000:
        raise ThemeError("الشعار أكبر من 20 ألف حرف")
    if re.search(r"<!DOCTYPE|<!ENTITY", svg, re.I):
        raise ThemeError("الشعار يحتوي تعريفات غير مسموحة")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        raise ThemeError(f"الشعار ليس SVG صالحاً: {e}") from None
    if root.tag.split("}")[-1].lower() != "svg":
        raise ThemeError("الشعار يجب أن يبدأ بعنصر svg")

    def walk(el):
        for child in list(el):
            if child.tag.split("}")[-1].lower() in BLOCKED_TAGS:
                el.remove(child)
            else:
                walk(child)
        for name in list(el.attrib):
            local, val = name.split("}")[-1].lower(), el.attrib[name]
            if local.startswith("on") or re.search(r"javascript:|data:|url\(\s*['\"]?(?!#)", val, re.I) \
                    or (local == "href" and not val.strip().startswith("#")):
                del el.attrib[name]
    walk(root)
    ET.register_namespace("", SVG_NS)
    root.attrib.pop("width", None)
    root.attrib.pop("height", None)
    root.attrib.setdefault("viewBox", "0 0 48 48")
    return ET.tostring(root, encoding="unicode")


def sanitize(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ThemeError("بيانات المظهر غير صالحة")
    extra = set(data) - {"brand", "tagline", "vars", "light_vars", "css", "logo_svg"}
    if extra:
        raise ThemeError("حقول غير معروفة: " + ", ".join(sorted(extra)))
    css = str(data.get("css") or "")
    if len(css) > 20000 or BAD_CSS.search(css):
        raise ThemeError("CSS غير مسموح (مراجع خارجية أو أوامر خطرة أو حجم كبير)")
    return {"brand": str(data.get("brand") or "").strip()[:40], "tagline": str(data.get("tagline") or "").strip()[:160],
            "vars": _vars(data.get("vars")), "light_vars": _vars(data.get("light_vars")), "css": css,
            "logo_svg": clean_svg(str(data.get("logo_svg") or ""))}


def render_css(data: dict) -> str:
    decl = lambda d: ";".join(f"{k}:{v}" for k, v in (d or {}).items())  # noqa: E731
    out = ["/* WONBA site look (owner-approved) */"]
    if data.get("vars"):
        out.append(":root{" + decl(data["vars"]) + "}")
    if data.get("light_vars"):
        out.append(":root[data-theme=light]{" + decl(data["light_vars"]) + "}")
    if data.get("css"):
        out.append(data["css"])
    return "\n".join(out) + "\n"


class ThemeStore:
    def __init__(self, app):
        self.app = app
        app.store.x(SQL)

    def current(self) -> dict:
        r = self.app.store.one("SELECT * FROM site_themes ORDER BY id DESC LIMIT 1")
        return {"version": r["id"], "data": json.loads(r["data"])} if r else {"version": 0, "data": {}}

    def save(self, data: dict, note: str, user_id) -> int:
        clean = sanitize(data)
        cur = self.app.store.x("INSERT INTO site_themes(created_at, user_id, note, data) VALUES(?,?,?,?)",
                               (time.time(), user_id, str(note or "")[:200], json.dumps(clean, ensure_ascii=False)))
        return int(cur.lastrowid)

    def history(self, limit: int = 50) -> list:
        return [{"version": r["id"], "created_at": r["created_at"], "note": r["note"], "user_id": r["user_id"]}
                for r in self.app.store.q("SELECT id, created_at, note, user_id FROM site_themes ORDER BY id DESC LIMIT ?", (limit,))]

    def rollback(self, version: int, user_id) -> int:
        r = self.app.store.one("SELECT data FROM site_themes WHERE id=?", (int(version),))
        if not r:
            raise ThemeError("النسخة غير موجودة")
        return self.save(json.loads(r["data"]), f"rollback to v{int(version)}", user_id)

    def logo(self) -> str:
        return self.current()["data"].get("logo_svg") or DEFAULT_LOGO

    # ------------------------------------------------------------ drafting a look with a platform model
    def suggest(self, request: str) -> dict:
        from wonba.saas.routes_ai import _pick  # the owner's configured platform models (strong tier first)
        m = _pick(self.app, "strong")
        cur = self.current()["data"]
        system = ("You restyle the WONBA web platform. Reply with ONLY one JSON object with any of these keys: "
                  "brand (<=40 chars), tagline (<=160), vars (object of CSS custom properties for the dark default theme), "
                  "light_vars (same for the light theme), css (extra CSS, <=20000 chars, no url(), no @import, no @font-face; "
                  "system fonts only), logo_svg (one complete <svg viewBox=...> without scripts, images or links), note "
                  "(one line describing the change). Known variables: " + ", ".join(THEME_VARS) + ". Keep text contrast "
                  ">= 4.5:1, keep RTL working, change only what was asked, make it elegant and consistent.")
        body = {"model": m.get("model") or "", "stream": False, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Current look JSON: {json.dumps(cur, ensure_ascii=False)[:6000]}\nRequest: {request[:2000]}"}]}
        req = urllib.request.Request(m["base_url"].rstrip("/") + "/chat/completions", method="POST",
                                     data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        key = self.app.secret(f"model_key_{m['id']}")
        if key:
            req.add_header("Authorization", "Bearer " + key)
        local = req.host.split(":")[0] in ("127.0.0.1", "localhost")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if local else urllib.request.build_opener()
        try:
            with opener.open(req, timeout=300) as r:
                reply = json.loads(r.read().decode("utf-8"))["choices"][0]["message"].get("content") or ""
        except (urllib.error.URLError, KeyError, IndexError, ValueError) as e:
            raise ThemeError(f"تعذر الحصول على اقتراح من النموذج: {e}") from None
        text = re.sub(r"^```(?:json)?|```$", "", reply.strip(), flags=re.M).strip()
        start, end = text.find("{"), text.rfind("}")
        try:
            draft = json.loads(text[start:end + 1])
        except ValueError:
            raise ThemeError("رد النموذج ليس JSON صالحاً؛ أعد صياغة الطلب") from None
        note = str(draft.pop("note", "") or request)[:200]
        merged = {**cur, **{k: v for k, v in draft.items() if v not in (None, "")}}
        if isinstance(draft.get("vars"), dict):
            merged["vars"] = {**(cur.get("vars") or {}), **draft["vars"]}
        if isinstance(draft.get("light_vars"), dict):
            merged["light_vars"] = {**(cur.get("light_vars") or {}), **draft["light_vars"]}
        return {"data": sanitize(merged), "note": note}
