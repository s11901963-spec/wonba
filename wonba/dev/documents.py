"""Document engine: create/read Word, Excel and PowerPoint files inside the workspace (real files, real libraries)."""
from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment, assess_path

HARD_BLOCK = {"credential", "wonba_state"}
_AR_RX = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
_LETTER_RX = re.compile(r"[^\W\d_]", re.U)

_LIBS = {"docx": ("python-docx", "docx"), "xlsx": ("openpyxl", "openpyxl"), "pptx": ("python-pptx", "pptx")}


class DocumentError(Exception):
    pass


def _need(kind: str):
    """Import a document library lazily; raise a clear Arabic error if it is missing."""
    pkg, mod = _LIBS[kind]
    try:
        import importlib
        return importlib.import_module(mod)
    except ImportError as e:
        raise DocumentError(f"مكتبة {pkg} غير مثبتة، ثبّتها بالأمر: pip install {pkg}") from e


def is_arabic(text: str) -> bool:
    """True when Arabic letters make up the majority of the letters in the text."""
    letters = _LETTER_RX.findall(text or "")
    if not letters:
        return False
    return len(_AR_RX.findall(text)) / len(letters) >= 0.5


def _rtl_mode(rtl, text: str) -> bool:
    if rtl in (True, "true", "yes"):
        return True
    if rtl in (False, "false", "no"):
        return False
    return is_arabic(text)


def _all_text(obj) -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return " ".join(_all_text(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return " ".join(_all_text(v) for v in obj)
    return "" if obj is None else str(obj)


class DocumentEngine:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ paths
    def resolve(self, path: str, ext: str | None = None) -> Path:
        p = Path(os.path.expandvars(os.path.expanduser(str(path or ""))))
        if not str(path or "").strip():
            raise DocumentError("المسار مطلوب")
        if not p.is_absolute():
            p = Path(self.app.workspace) / p
        p = Path(os.path.abspath(p))
        if ext and p.suffix.lower() != ext:
            p = p.with_name(p.name + ext)
        return p

    def _in_workspace(self, p: Path) -> bool:
        ws = Path(os.path.abspath(self.app.workspace))
        try:
            p.relative_to(ws)
            return True
        except ValueError:
            return False

    def assess(self, path: str, op: str, ext: str | None = None, overwrite: bool = False) -> Assessment:
        try:
            p = self.resolve(path, ext)
        except DocumentError as e:
            return Assessment({"read"}, [str(e)])
        a = assess_path(str(p), op, str(self.app.workspace), str(self.app.data_dir), str(self.app.workspace))
        if op == "write" and p.exists():
            if overwrite:
                a.add("overwrite", f"overwriting an existing file: {p}")
        return a

    def _check_write(self, path: str, ext: str, overwrite: bool) -> Path:
        p = self.resolve(path, ext)
        a = self.assess(path, "write", ext)
        bad = a.categories & HARD_BLOCK
        if bad:
            raise PermissionError(f"blocked ({', '.join(sorted(bad))}): {'; '.join(a.reasons)}")
        if not self._in_workspace(p):
            raise DocumentError(f"الكتابة مسموحة فقط داخل مساحة العمل: {self.app.workspace}")
        if p.is_dir():
            raise DocumentError(f"المسار مجلد وليس ملفاً: {p}")
        if p.exists() and not overwrite:
            raise DocumentError(f"الملف موجود مسبقاً: {p} (مرّر overwrite=true للاستبدال، وسيطلب ذلك موافقة)")
        return p

    def _check_read(self, path: str) -> Path:
        p = self.resolve(path)
        a = self.assess(path, "read")
        bad = a.categories & HARD_BLOCK
        if bad:
            raise PermissionError(f"blocked ({', '.join(sorted(bad))}): {'; '.join(a.reasons)}")
        if not p.is_file():
            raise DocumentError(f"الملف غير موجود: {p}")
        return p

    def _save(self, p: Path, saver, task_id: str = "") -> dict:
        """Write through a temp file, journal it for undo, announce the change."""
        p.parent.mkdir(parents=True, exist_ok=True)
        pre = self.app.undo.before_write(str(p))
        tmp = p.with_name(f".{uuid.uuid4().hex[:8]}.tmp{p.suffix}")
        try:
            saver(str(tmp))
            os.replace(tmp, p)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        uid = self.app.undo.after_write(str(p), pre, task_id)
        action = "modified" if pre.get("existed") else "created"
        self.app.events.emit("file_changed", path=str(p), action=action, task_id=task_id,
                             size=p.stat().st_size, undo_id=uid)
        return {"path": str(p), "action": action, "bytes": p.stat().st_size, "undo_id": uid}

    # ------------------------------------------------------------------ Word
    @staticmethod
    def _set_par_rtl(par, on: bool):
        if not on:
            return
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        pPr = par._p.get_or_add_pPr()
        if pPr.find(qn("w:bidi")) is None:
            pPr.append(OxmlElement("w:bidi"))
        for run in par.runs:
            rPr = run._r.get_or_add_rPr()
            if rPr.find(qn("w:rtl")) is None:
                rPr.append(OxmlElement("w:rtl"))

    @staticmethod
    def _add_inline(par, text: str):
        """Add text with **bold**, *italic* and `code` inline markup as separate runs."""
        pos = 0
        for m in re.finditer(r"(\*\*.+?\*\*|\*[^*\s][^*]*?\*|`[^`]+`)", text):
            if m.start() > pos:
                par.add_run(text[pos:m.start()])
            tok = m.group(0)
            if tok.startswith("**"):
                par.add_run(tok[2:-2]).bold = True
            elif tok.startswith("`"):
                r = par.add_run(tok[1:-1])
                r.font.name = "Consolas"
            else:
                par.add_run(tok[1:-1]).italic = True
            pos = m.end()
        if pos < len(text):
            par.add_run(text[pos:])

    def _word_table(self, doc, table: dict, rtl: bool):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        headers = [str(h) for h in (table.get("headers") or [])]
        rows = table.get("rows") or []
        ncols = max([len(headers)] + [len(r) for r in rows]) if (headers or rows) else 0
        if ncols == 0:
            raise DocumentError("الجدول فارغ")
        t = doc.add_table(rows=0, cols=ncols)
        try:
            t.style = "Table Grid"
        except Exception:  # noqa: BLE001
            pass
        if rtl:
            tblPr = t._tbl.tblPr
            tblPr.append(OxmlElement("w:bidiVisual"))

        def fill(cells, values, bold=False):
            for i in range(ncols):
                v = values[i] if i < len(values) else ""
                par = cells[i].paragraphs[0]
                run = par.add_run("" if v is None else str(v))
                run.bold = bold
                self._set_par_rtl(par, rtl or is_arabic(str(v)))
        if headers:
            fill(t.add_row().cells, headers, True)
        for r in rows:
            fill(t.add_row().cells, list(r))
        return t

    def create_word(self, path, title="", sections=None, rtl="auto", overwrite=False, task_id="") -> dict:
        docx = _need("docx")
        p = self._check_write(path, ".docx", overwrite)
        sections = sections or []
        doc = docx.Document()
        everything = _all_text([title, sections])
        doc_rtl = _rtl_mode(rtl, everything)
        counts = {"headings": 0, "paragraphs": 0, "bullets": 0, "tables": 0}

        def par_rtl(text):
            return doc_rtl if rtl in (True, False, "true", "false") else is_arabic(text) or (doc_rtl and not _LETTER_RX.search(text))

        if title:
            h = doc.add_heading(str(title), 0)
            self._set_par_rtl(h, par_rtl(str(title)))
        for sec in sections:
            if not isinstance(sec, dict):
                raise DocumentError("كل قسم يجب أن يكون كائناً (heading/paragraphs/bullets/numbered/table)")
            if sec.get("heading"):
                h = doc.add_heading(str(sec["heading"]), max(1, min(int(sec.get("level", 1)), 9)))
                self._set_par_rtl(h, par_rtl(str(sec["heading"])))
                counts["headings"] += 1
            for text in sec.get("paragraphs") or []:
                par = doc.add_paragraph()
                self._add_inline(par, str(text))
                self._set_par_rtl(par, par_rtl(str(text)))
                counts["paragraphs"] += 1
            for text in sec.get("bullets") or []:
                par = doc.add_paragraph(style="List Bullet")
                self._add_inline(par, str(text))
                self._set_par_rtl(par, par_rtl(str(text)))
                counts["bullets"] += 1
            for text in sec.get("numbered") or []:
                par = doc.add_paragraph(style="List Number")
                self._add_inline(par, str(text))
                self._set_par_rtl(par, par_rtl(str(text)))
                counts["bullets"] += 1
            tables = sec.get("tables") or ([sec["table"]] if sec.get("table") else [])
            for tb in tables:
                self._word_table(doc, tb, doc_rtl)
                doc.add_paragraph()
                counts["tables"] += 1
        if title:
            doc.core_properties.title = str(title)
        out = self._save(p, doc.save, task_id)
        out.update(counts, rtl=doc_rtl)
        return out

    # ---- markdown -> docx
    def convert_markdown(self, markdown=None, source=None, path=None, title="", rtl="auto", overwrite=False,
                         task_id="") -> dict:
        docx = _need("docx")
        if markdown is None and not source:
            raise DocumentError("مرّر markdown (نص) أو source (ملف .md)")
        if markdown is None:
            sp = self._check_read(source)
            raw = sp.read_bytes()
            for enc in ("utf-8-sig", "utf-8", "cp1256"):
                try:
                    markdown = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                markdown = raw.decode("utf-8", "replace")
            if not path:
                path = str(sp.with_suffix(".docx"))
        if not path:
            raise DocumentError("المسار (path) مطلوب")
        p = self._check_write(path, ".docx", overwrite)
        doc_rtl = _rtl_mode(rtl, markdown)
        auto = rtl not in (True, False, "true", "false")

        def par_rtl(text):
            return (is_arabic(text) or (doc_rtl and not _LETTER_RX.search(text))) if auto else doc_rtl

        doc = docx.Document()
        lines = markdown.replace("\r\n", "\n").split("\n")
        i, stats = 0, {"headings": 0, "paragraphs": 0, "bullets": 0, "tables": 0, "code_blocks": 0}
        para_buf: list[str] = []

        def flush():
            if para_buf:
                text = " ".join(s.strip() for s in para_buf)
                par = doc.add_paragraph()
                self._add_inline(par, text)
                self._set_par_rtl(par, par_rtl(text))
                stats["paragraphs"] += 1
                para_buf.clear()

        def split_row(line):
            return [c.strip() for c in line.strip().strip("|").split("|")]
        while i < len(lines):
            line = lines[i]
            s = line.strip()
            if s.startswith("```"):
                flush()
                i += 1
                code = []
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    code.append(lines[i])
                    i += 1
                par = doc.add_paragraph()
                run = par.add_run("\n".join(code))
                run.font.name = "Consolas"
                stats["code_blocks"] += 1
                i += 1
                continue
            m = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", s)
            if m:
                flush()
                level = len(m.group(1))
                h = doc.add_heading(m.group(2), level)
                self._set_par_rtl(h, par_rtl(m.group(2)))
                stats["headings"] += 1
                i += 1
                continue
            if "|" in s and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$", lines[i + 1]):
                flush()
                headers = split_row(s)
                i += 2
                rows = []
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    rows.append(split_row(lines[i]))
                    i += 1
                self._word_table(doc, {"headers": headers, "rows": rows}, doc_rtl)
                doc.add_paragraph()
                stats["tables"] += 1
                continue
            m = re.match(r"^[-*+]\s+(.*)$", s)
            if m:
                flush()
                par = doc.add_paragraph(style="List Bullet")
                self._add_inline(par, m.group(1))
                self._set_par_rtl(par, par_rtl(m.group(1)))
                stats["bullets"] += 1
                i += 1
                continue
            m = re.match(r"^\d+[.)]\s+(.*)$", s)
            if m:
                flush()
                par = doc.add_paragraph(style="List Number")
                self._add_inline(par, m.group(1))
                self._set_par_rtl(par, par_rtl(m.group(1)))
                stats["bullets"] += 1
                i += 1
                continue
            if s.startswith(">"):
                flush()
                text = s.lstrip("> ").strip()
                par = doc.add_paragraph(style="Intense Quote")
                self._add_inline(par, text)
                self._set_par_rtl(par, par_rtl(text))
                stats["paragraphs"] += 1
                i += 1
                continue
            if not s:
                flush()
            else:
                para_buf.append(s)
            i += 1
        flush()
        if title:
            doc.core_properties.title = str(title)
        out = self._save(p, doc.save, task_id)
        out.update(stats, rtl=doc_rtl)
        return out

    # ------------------------------------------------------------------ Excel
    def create_excel(self, path, sheets=None, overwrite=False, task_id="") -> dict:
        openpyxl = _need("xlsx")
        from openpyxl.chart import BarChart, LineChart, Reference
        from openpyxl.styles import Alignment, Font
        from openpyxl.utils import get_column_letter, range_boundaries
        p = self._check_write(path, ".xlsx", overwrite)
        if not sheets:
            raise DocumentError("sheets مطلوب (قائمة أوراق، كل ورقة تحتوي name و rows)")
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        summary = []
        for idx, sh in enumerate(sheets):
            if not isinstance(sh, dict):
                raise DocumentError("كل ورقة يجب أن تكون كائناً")
            name = re.sub(r"[\\/*?:\[\]]", "_", str(sh.get("name") or f"Sheet{idx + 1}"))[:31]
            if name in wb.sheetnames:
                raise DocumentError(f"اسم الورقة مكرر: {name}")
            ws = wb.create_sheet(name)
            rows = sh.get("rows") or []
            nform = 0
            for r in rows:
                if not isinstance(r, (list, tuple)):
                    raise DocumentError("كل صف يجب أن يكون قائمة قيم")
                ws.append(list(r))
                nform += sum(1 for v in r if isinstance(v, str) and v.startswith("="))
            if sh.get("header", True) and rows:
                for c in ws[1]:
                    c.font = Font(bold=True)
            for rng, fmt in (sh.get("number_formats") or {}).items():
                rng = str(rng)
                if re.fullmatch(r"[A-Za-z]+", rng):       # whole column, skip header row
                    rng = f"{rng}2:{rng}{max(ws.max_row, 2)}"
                for row in ws[rng] if ":" in rng else [(ws[rng],)]:
                    for cell in row:
                        cell.number_format = fmt
            widths = sh.get("column_widths") or {}
            if isinstance(widths, list):
                widths = {get_column_letter(i + 1): w for i, w in enumerate(widths)}
            for col, w in widths.items():
                ws.column_dimensions[str(col).upper()].width = float(w)
            if sh.get("freeze"):
                ws.freeze_panes = str(sh["freeze"])
            if is_arabic(_all_text(rows)) or sh.get("rtl") is True:
                ws.sheet_view.rightToLeft = True
                for row in ws.iter_rows():
                    for c in row:
                        if isinstance(c.value, str) and is_arabic(c.value):
                            c.alignment = Alignment(horizontal="right", readingOrder=2)
            ch = sh.get("chart")
            if ch:
                kind = str(ch.get("type", "bar")).lower()
                if kind not in ("bar", "line"):
                    raise DocumentError("نوع المخطط: bar أو line")
                chart = BarChart() if kind == "bar" else LineChart()
                if ch.get("title"):
                    chart.title = str(ch["title"])
                min_c, min_r, max_c, max_r = range_boundaries(str(ch["data"]))
                data = Reference(ws, min_col=min_c, min_row=min_r, max_col=max_c, max_row=max_r)
                chart.add_data(data, titles_from_data=bool(ch.get("titles_from_data", True)))
                if ch.get("categories"):
                    c1, r1, c2, r2 = range_boundaries(str(ch["categories"]))
                    chart.set_categories(Reference(ws, min_col=c1, min_row=r1, max_col=c2, max_row=r2))
                chart.width, chart.height = float(ch.get("width", 18)), float(ch.get("height", 9))
                ws.add_chart(chart, str(ch.get("anchor", f"{get_column_letter(ws.max_column + 2)}2")))
            summary.append({"sheet": name, "rows": len(rows), "formulas": nform, "chart": bool(ch)})
        out = self._save(p, wb.save, task_id)
        out["sheets"] = summary
        return out

    # ------------------------------------------------------------------ PowerPoint
    def create_pptx(self, path, slides=None, title="", overwrite=False, task_id="") -> dict:
        pptx = _need("pptx")
        from pptx.util import Inches, Pt
        p = self._check_write(path, ".pptx", overwrite)
        if not slides:
            raise DocumentError("slides مطلوب (قائمة شرائح)")
        prs = pptx.Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

        def set_rtl(par, text):
            if is_arabic(text):
                par._p.get_or_add_pPr().set("rtl", "1")
                par._p.get_or_add_pPr().set("algn", "r")

        if title:
            s = prs.slides.add_slide(prs.slide_layouts[0])
            s.shapes.title.text = str(title)
            set_rtl(s.shapes.title.text_frame.paragraphs[0], str(title))
            if len(s.placeholders) > 1:
                s.placeholders[1].element.getparent().remove(s.placeholders[1].element)
        for sd in slides:
            if not isinstance(sd, dict):
                raise DocumentError("كل شريحة يجب أن تكون كائناً (title/bullets/table/notes)")
            table = sd.get("table")
            bullets = [str(b) for b in (sd.get("bullets") or [])]
            layout = prs.slide_layouts[5] if table else prs.slide_layouts[1]
            s = prs.slides.add_slide(layout)
            s.shapes.title.text = str(sd.get("title", ""))
            set_rtl(s.shapes.title.text_frame.paragraphs[0], str(sd.get("title", "")))
            left, width = Inches(0.7), prs.slide_width - Inches(1.4)
            if not table:
                body = s.placeholders[1]
                body.left, body.top, body.width, body.height = left, Inches(1.6), width, Inches(5.2)
                tf = body.text_frame
                for k, b in enumerate(bullets):
                    par = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
                    par.text = b
                    set_rtl(par, b)
                if not bullets:
                    body.element.getparent().remove(body.element)
            else:
                top = Inches(1.6)
                if bullets:
                    tb = s.shapes.add_textbox(left, top, width, Inches(1.5))
                    tf = tb.text_frame
                    tf.word_wrap = True
                    for k, b in enumerate(bullets):
                        par = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
                        par.text = "• " + b
                        par.font.size = Pt(20)
                        set_rtl(par, b)
                    top = Inches(3.3)
                headers = [str(h) for h in (table.get("headers") or [])]
                rows = table.get("rows") or []
                ncols = max([len(headers)] + [len(r) for r in rows])
                nrows = len(rows) + (1 if headers else 0)
                if ncols == 0 or nrows == 0:
                    raise DocumentError("جدول الشريحة فارغ")
                gf = s.shapes.add_table(nrows, ncols, left, top, width, Inches(0.5) * nrows)
                tbl = gf.table
                allrows = ([headers] if headers else []) + [list(r) for r in rows]
                for ri, r in enumerate(allrows):
                    for ci in range(ncols):
                        v = r[ci] if ci < len(r) else ""
                        cell = tbl.cell(ri, ci)
                        cell.text = "" if v is None else str(v)
                        set_rtl(cell.text_frame.paragraphs[0], cell.text)
            if sd.get("notes"):
                s.notes_slide.notes_text_frame.text = str(sd["notes"])
        out = self._save(p, prs.save, task_id)
        out["slides"] = len(prs.slides)
        return out

    # ------------------------------------------------------------------ read
    def read(self, path, max_rows=200, max_chars=60000) -> dict:
        p = self._check_read(path)
        ext = p.suffix.lower()
        if ext == ".docx":
            return self._read_docx(p, max_chars)
        if ext in (".xlsx", ".xlsm"):
            return self._read_xlsx(p, int(max_rows))
        if ext == ".pptx":
            return self._read_pptx(p, max_chars)
        raise DocumentError(f"الصيغة غير مدعومة: {ext} (المدعوم docx/xlsx/pptx)")

    def _read_docx(self, p: Path, max_chars: int) -> dict:
        docx = _need("docx")
        from docx.oxml.ns import qn
        doc = docx.Document(str(p))
        paras, text_total = [], 0
        for par in doc.paragraphs:
            pPr = par._p.pPr
            rtl = bool(pPr is not None and pPr.find(qn("w:bidi")) is not None)
            paras.append({"style": par.style.name if par.style is not None else "", "text": par.text, "rtl": rtl})
            text_total += len(par.text)
        tables = [[[c.text for c in row.cells] for row in t.rows] for t in doc.tables]
        text = "\n".join(x["text"] for x in paras if x["text"])
        return {"path": str(p), "type": "docx", "title": doc.core_properties.title or "",
                "paragraphs": paras if text_total <= max_chars else paras[:200], "tables": tables,
                "text": text[:max_chars], "truncated": len(text) > max_chars}

    def _read_xlsx(self, p: Path, max_rows: int) -> dict:
        openpyxl = _need("xlsx")
        wb = openpyxl.load_workbook(str(p))                        # formulas
        wv = openpyxl.load_workbook(str(p), data_only=True)        # cached values (None if never calculated)
        sheets = []
        for ws in wb.worksheets:
            vs = wv[ws.title]
            cells, formulas = [], 0
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, max_rows)):
                for c in row:
                    if c.value is None:
                        continue
                    isf = isinstance(c.value, str) and c.value.startswith("=")
                    formulas += isf
                    item = {"cell": c.coordinate, "value": vs[c.coordinate].value if isf else c.value}
                    if isf:
                        item["formula"] = c.value
                    if c.number_format and c.number_format != "General":
                        item["number_format"] = c.number_format
                    cells.append(item)
            sheets.append({"name": ws.title, "dimensions": ws.dimensions, "max_row": ws.max_row,
                           "max_column": ws.max_column, "freeze_panes": ws.freeze_panes,
                           "charts": len(getattr(ws, "_charts", [])), "formulas": formulas,
                           "rtl": bool(ws.sheet_view.rightToLeft), "cells": cells,
                           "truncated": ws.max_row > max_rows})
        return {"path": str(p), "type": "xlsx", "sheets": sheets,
                "note": "قيم الصيغ المحسوبة تظهر فقط إذا حُفظ الملف من Excel/LibreOffice؛ الملفات المنشأة هنا تحتوي الصيغ بدون قيم مخزنة."}

    def _read_pptx(self, p: Path, max_chars: int) -> dict:
        pptx = _need("pptx")
        prs = pptx.Presentation(str(p))
        slides = []
        for n, s in enumerate(prs.slides, 1):
            texts, tables = [], []
            for sh in s.shapes:
                if sh.has_text_frame:
                    texts.append(sh.text_frame.text)
                if getattr(sh, "has_table", False) and sh.has_table:
                    tables.append([[c.text for c in r.cells] for r in sh.table.rows])
            title = s.shapes.title.text if s.shapes.title is not None else ""
            notes = s.notes_slide.notes_text_frame.text if s.has_notes_slide else ""
            slides.append({"index": n, "title": title, "texts": texts, "tables": tables, "notes": notes})
        blob = "\n".join(t for s in slides for t in s["texts"])
        return {"path": str(p), "type": "pptx", "slide_count": len(slides), "slides": slides,
                "truncated": len(blob) > max_chars}

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}
        B = {"type": "boolean"}
        TABLE = {"type": "object", "properties": {"headers": {"type": "array", "items": S},
                                                  "rows": {"type": "array", "items": {"type": "array"}}}}

        def wr(name, desc, props, req, fn, ext):
            def assess(args, ctx):
                return self.assess(args.get("path", ""), "write", ext, bool(args.get("overwrite")))
            reg.register(Tool(name, desc, {"type": "object", "properties": props, "required": req},
                              lambda a, c: self._run(fn, a, c), assess=assess, group="files",
                              summary=lambda a, n=name: f"{n}: {a.get('path', '')}"))

        ow = {"overwrite": {**B, "description": "استبدال الملف إن وُجد (يتطلب موافقة)"}}
        wr("doc_create_word",
           "Create a Word .docx inside the workspace: title + sections (heading, level, paragraphs, bullets, numbered, "
           "table{headers,rows}). Arabic text gets RTL paragraphs automatically (rtl=auto|true|false).",
           {"path": S, "title": S, "rtl": {"type": "string", "enum": ["auto", "true", "false"]},
            "sections": {"type": "array", "items": {"type": "object", "properties": {
                "heading": S, "level": {"type": "integer"}, "paragraphs": {"type": "array", "items": S},
                "bullets": {"type": "array", "items": S}, "numbered": {"type": "array", "items": S},
                "table": TABLE, "tables": {"type": "array", "items": TABLE}}}}, **ow},
           ["path", "sections"],
           lambda a, c: self.create_word(a["path"], a.get("title", ""), a.get("sections"), a.get("rtl", "auto"),
                                         a.get("overwrite", False), c.task_id), ".docx")
        wr("doc_create_excel",
           "Create an Excel .xlsx inside the workspace. sheets: [{name, rows (strings starting with '=' become real "
           "formulas), number_formats {'B2:B9' or 'B': '0.00'}, column_widths {'A': 20}, freeze 'A2', header (bold first "
           "row), chart {type: bar|line, data 'B1:C5' (first row = series names), categories 'A2:A5', title, anchor}}].",
           {"path": S, "sheets": {"type": "array", "items": {"type": "object", "properties": {
               "name": S, "rows": {"type": "array", "items": {"type": "array"}},
               "number_formats": {"type": "object"}, "column_widths": {},
               "freeze": S, "header": B, "rtl": B, "chart": {"type": "object"}}}}, **ow},
           ["path", "sheets"],
           lambda a, c: self.create_excel(a["path"], a.get("sheets"), a.get("overwrite", False), c.task_id), ".xlsx")
        wr("doc_create_pptx",
           "Create a PowerPoint .pptx inside the workspace. slides: [{title, bullets[], table{headers,rows}, notes}]. "
           "Optional title makes a cover slide. Arabic text is set right-to-left.",
           {"path": S, "title": S, "slides": {"type": "array", "items": {"type": "object", "properties": {
               "title": S, "bullets": {"type": "array", "items": S}, "table": TABLE, "notes": S}}}, **ow},
           ["path", "slides"],
           lambda a, c: self.create_pptx(a["path"], a.get("slides"), a.get("title", ""), a.get("overwrite", False),
                                         c.task_id), ".pptx")
        wr("doc_convert_markdown",
           "Convert Markdown (text via 'markdown' or a .md file via 'source') into a Word .docx at 'path' "
           "(headings, lists, tables, code blocks, bold/italic, RTL for Arabic).",
           {"path": S, "markdown": S, "source": S, "title": S,
            "rtl": {"type": "string", "enum": ["auto", "true", "false"]}, **ow},
           ["path"],
           lambda a, c: self.convert_markdown(a.get("markdown"), a.get("source"), a["path"], a.get("title", ""),
                                              a.get("rtl", "auto"), a.get("overwrite", False), c.task_id), ".docx")

        def read_assess(args, ctx):
            return self.assess(args.get("path", ""), "read")
        reg.register(Tool("doc_read", "Extract text/structure from a .docx/.xlsx/.pptx file (xlsx: cell values and formulas).",
                          {"type": "object", "properties": {"path": S, "max_rows": {"type": "integer"}},
                           "required": ["path"]},
                          lambda a, c: self._run(lambda args, ctx: self.read(args["path"], args.get("max_rows", 200)), a, c),
                          assess=read_assess, group="files", summary=lambda a: f"doc_read: {a.get('path', '')}"))

    @staticmethod
    def _run(fn, args, ctx):
        try:
            return fn(args, ctx)
        except DocumentError as e:
            return {"ok": False, "error": str(e)}
