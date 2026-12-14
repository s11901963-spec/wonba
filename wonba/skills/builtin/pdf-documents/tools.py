"""PDF documents skill (reportlab + pypdf, both MIT; matplotlib for charts, optional).

pdf_create builds a real multi-page PDF (headings, paragraphs, tables, a chart or an existing image) with reportlab's
platypus layout, then reopens it with pypdf to report the real page count. Arabic text is reshaped (arabic_reshaper)
and reordered for display (python-bidi) before it is drawn, with an Arabic-capable font already on the machine
(never bundled or downloaded here); without those packages or such a font, Arabic text is refused with a plain
reason instead of being drawn broken. pdf_read extracts page count and text from an existing PDF.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from wonba.agent.tools import Tool
from wonba.core.risk import assess_path

_ARABIC_RX = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/opentype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansArabic-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "C:\\Windows\\Fonts\\tahoma.ttf",
    "C:\\Windows\\Fonts\\arialuni.ttf",
]


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_RX.search(text or ""))


def find_arabic_font() -> str:
    """An Arabic-capable font already on this machine, or '' (never bundled or downloaded by this skill)."""
    for p in _FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    if shutil.which("fc-match"):
        try:
            r = subprocess.run(["fc-match", "-f", "%{file}", ":lang=ar"], capture_output=True, text=True, timeout=5)
            path = r.stdout.strip()
            if r.returncode == 0 and path and Path(path).is_file():
                return path
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def arabic_support() -> dict:
    """{available, font, reason}: whether this machine can render Arabic text correctly right now."""
    try:
        import arabic_reshaper          # noqa: F401
        from bidi.algorithm import get_display  # noqa: F401
    except ImportError:
        return {"available": False, "font": "", "reason": "the arabic_reshaper and python-bidi packages are not installed"}
    font = find_arabic_font()
    if not font:
        return {"available": False, "font": "", "reason": "no Arabic-capable font was found on this machine"}
    return {"available": True, "font": font, "reason": ""}


def shape(text: str, support: dict) -> str:
    """Reshaped, display-ordered text for drawing. Only meaningful when support['available'] is True."""
    import arabic_reshaper
    from bidi.algorithm import get_display
    out_lines = []
    for line in str(text).split("\n"):
        out_lines.append(get_display(arabic_reshaper.reshape(line)) if has_arabic(line) else line)
    return "\n".join(out_lines)


def register(reg, app):
    def _p(a):
        p = Path(a["path"]).expanduser()
        return p if p.is_absolute() else Path(app.workspace) / p

    def create(a, ctx):
        return _create(app, _p(a), a.get("title", ""), a.get("blocks") or [], ctx.task_id)

    def read(a, ctx):
        return _read(_p(a), int(a.get("max_pages", 20)))

    reg.register(Tool(
        "pdf_create",
        "Create a real multi-page PDF file: headings, paragraphs, tables, a chart (bar/line/pie) or an existing "
        "image. Reopens the file after writing to report the real page count. Arabic text is reshaped and "
        "right-to-left ordered when the needed packages and an Arabic-capable font are present on this machine; "
        "otherwise it is refused (ok: false, reason 'arabic_unavailable') rather than drawn broken.",
        {"type": "object", "properties": {
            "path": {"type": "string", "description": "output .pdf path"},
            "title": {"type": "string"},
            "blocks": {"type": "array", "description": "ordered content blocks: heading, paragraph, table, chart, image, page_break",
                      "items": {"type": "object"}}},
         "required": ["path", "blocks"]},
        create, assess=lambda a, c: assess_path(str(_p(a)), "write", str(app.workspace), str(app.data_dir)),
        group="skills", summary=lambda a: f"create PDF {a.get('path')} ({len(a.get('blocks') or [])} blocks)"))

    reg.register(Tool(
        "pdf_read", "Read an existing PDF: its real page count and the extracted text of each page.",
        {"type": "object", "properties": {"path": {"type": "string"}, "max_pages": {"type": "integer"}}, "required": ["path"]},
        read, assess=lambda a, c: assess_path(str(_p(a)), "read", str(app.workspace), str(app.data_dir)),
        group="skills", summary=lambda a: f"read PDF {a.get('path')}"))


def _font_for(support: dict):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if not support["available"]:
        return "Helvetica", "Helvetica-Bold"
    if "wonba-arabic" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("wonba-arabic", support["font"]))
    return "wonba-arabic", "wonba-arabic"


def _chart_image(block: dict, tmp_dir: Path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None, "matplotlib is not installed: a chart block needs it (pip install matplotlib)"
    labels, values = list(block.get("labels") or []), [float(v) for v in (block.get("values") or [])]
    if not labels or not values or len(labels) != len(values):
        return None, "a chart block needs matching 'labels' and 'values'"
    kind = block.get("chart_type", "bar")
    fig, ax = plt.subplots(figsize=(5.5, 3.3), dpi=150)
    if kind == "pie":
        ax.pie(values, labels=labels, autopct="%1.0f%%")
    elif kind == "line":
        ax.plot(labels, values, marker="o")
        ax.set_ylabel("")
    else:
        ax.bar(labels, values)
    if block.get("chart_title"):
        ax.set_title(block["chart_title"])
    fig.tight_layout()
    out = tmp_dir / f"chart-{len(list(tmp_dir.glob('chart-*.png')))}.png"
    fig.savefig(out)
    plt.close(fig)
    return out, ""


def _create(app, path: Path, title: str, blocks: list, task_id: str) -> dict:
    import tempfile
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, PageBreak

    text_all = " ".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict)) + " " + title
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "table":
            text_all += " " + " ".join(str(c) for row in (b.get("rows") or []) for c in row) + " " + " ".join(
                str(c) for c in (b.get("headers") or []))
    support = arabic_support()
    if has_arabic(text_all) and not support["available"]:
        return {"ok": False, "reason": "arabic_unavailable", "error": "the document has Arabic text but " + support["reason"] +
                "; nothing was written rather than drawing broken Arabic", "detail": support}
    body_font, bold_font = _font_for(support)
    rtl = support["available"]

    def t(s):
        return shape(s, support) if rtl and has_arabic(str(s)) else str(s)

    path.parent.mkdir(parents=True, exist_ok=True)
    pre = app.undo.before_write(str(path))
    styles = {
        1: ParagraphStyle("h1", fontName=bold_font, fontSize=20, leading=24, spaceAfter=14,
                          alignment=2 if rtl else 0),
        2: ParagraphStyle("h2", fontName=bold_font, fontSize=14, leading=18, spaceAfter=10, alignment=2 if rtl else 0),
        "p": ParagraphStyle("p", fontName=body_font, fontSize=11, leading=15, spaceAfter=8, alignment=2 if rtl else 0),
    }
    story = []
    if title:
        story += [Paragraph(t(title), styles[1]), Spacer(1, 10)]
    tmp_dir = Path(tempfile.mkdtemp(prefix="wonba-pdf-"))
    warnings = []
    try:
        for b in blocks:
            if not isinstance(b, dict):
                continue
            kind = b.get("type")
            if kind == "heading":
                story.append(Paragraph(t(b.get("text", "")), styles[2 if int(b.get("level", 1)) >= 2 else 1]))
            elif kind == "paragraph":
                story.append(Paragraph(t(b.get("text", "")), styles["p"]))
            elif kind == "page_break":
                story.append(PageBreak())
            elif kind == "table":
                headers = [t(h) for h in (b.get("headers") or [])]
                rows = [[t(c) for c in row] for row in (b.get("rows") or [])]
                if rtl:                           # column order follows right-to-left reading, not just cell text
                    headers = list(reversed(headers))
                    rows = [list(reversed(row)) for row in rows]
                data = ([headers] if headers else []) + rows
                if not data:
                    warnings.append("an empty table block was skipped")
                    continue
                tbl = Table(data, hAlign="RIGHT" if rtl else "LEFT")
                style = [("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTNAME", (0, 0), (-1, -1), body_font),
                         ("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (0, 0), (-1, -1), "RIGHT" if rtl else "LEFT")]
                if headers:
                    style += [("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke), ("FONTNAME", (0, 0), (-1, 0), bold_font)]
                tbl.setStyle(TableStyle(style))
                story += [tbl, Spacer(1, 10)]
            elif kind == "chart":
                img, err = _chart_image(b, tmp_dir)
                if err:
                    warnings.append(err)
                    continue
                story += [Image(str(img), width=5 * inch, height=3 * inch), Spacer(1, 10)]
            elif kind == "image":
                src = Path(b["path"]).expanduser()
                src = src if src.is_absolute() else Path(app.workspace) / src
                if not src.is_file():
                    warnings.append(f"image not found: {src}")
                    continue
                w = float(b.get("width_in", 4)) * inch
                story += [Image(str(src), width=w, height=w * 0.66), Spacer(1, 10)]
            else:
                warnings.append(f"unknown block type ignored: {kind}")
        if not story:
            return {"ok": False, "error": "no content: 'blocks' produced nothing to write"}
        SimpleDocTemplate(str(path), pagesize=A4, title=title or path.stem).build(story)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    from pypdf import PdfReader
    pages = len(PdfReader(str(path)).pages)
    uid = app.undo.after_write(str(path), pre, task_id)
    app.events.emit("file_changed", path=str(path), action="pdf_create", task_id=task_id)
    return {"ok": True, "path": str(path), "pages": pages, "blocks": len(blocks), "undo_id": uid,
            "arabic": support, "warnings": warnings}


def _read(path: Path, max_pages: int) -> dict:
    from pypdf import PdfReader
    if not path.is_file():
        return {"ok": False, "error": f"file not found: {path}"}
    r = PdfReader(str(path))
    pages = []
    for i, page in enumerate(r.pages):
        if i >= max_pages:
            break
        pages.append(page.extract_text() or "")
    return {"ok": True, "path": str(path), "pages": len(r.pages), "text": pages}


def selftest(app):
    """Write a real two-page PDF (heading, paragraph, table, Arabic heading when available), reopen it, check the
    page count and that extracted text round-trips; remove the file afterward."""
    p = Path(app.workspace) / ".wonba-selftest.pdf"
    support = arabic_support()
    blocks = [
        {"type": "heading", "text": "WONBA self-test", "level": 1},
        {"type": "paragraph", "text": "This PDF was generated by the pdf-documents skill."},
        {"type": "table", "headers": ["item", "value"], "rows": [["a", "1"], ["b", "2"]]},
        {"type": "page_break"},
        {"type": "heading", "text": "Page two", "level": 2},
        {"type": "paragraph", "text": "Second page content."},
    ]
    if support["available"]:
        blocks.append({"type": "paragraph", "text": "اختبار النص العربي في ملف PDF"})
    res = _create(app, p, "Self-test", blocks, "selftest")
    ok = bool(res.get("ok")) and res.get("pages", 0) >= 2
    detail = f"wrote a real {res.get('pages')}-page PDF and reopened it" if ok else res.get("error", res.get("reason", "failed"))
    if ok:
        back = _read(p, 5)
        ok = back.get("ok") and "WONBA self-test" in (back.get("text", [""])[0] or "")
        detail += "; text round-trip " + ("ok" if ok else "FAILED")
    p.unlink(missing_ok=True)
    detail += f" (Arabic: {'available, font ' + support['font'] if support['available'] else 'unavailable - ' + support['reason']})"
    return {"ok": ok, "detail": detail}
