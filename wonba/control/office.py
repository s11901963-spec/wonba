"""Office programs for screen workflows: build a spreadsheet INSIDE the real Excel window while the user watches
(Windows, through Excel's own automation interface), save it, and prove it: the saved file is read back and checked.
Without Excel the same sheet is written with openpyxl, opened in whatever program the computer uses for it, and
checked the same way. Word and PowerPoint files are opened in their program and their pages/slides counted.

Nothing here pretends: every result says which way was used ('excel' or 'file'), whether a program window really
opened, and what the read-back found.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment
from .computer import desktop_dir, expand_path

HEADER_BGR = 122 * 65536 + 61 * 256 + 31          # dark blue rgb(31, 61, 122) as Excel's BGR number
EXT_APP = {".xlsx": "Excel.Application", ".xlsm": "Excel.Application", ".docx": "Word.Application",
           ".pptx": "PowerPoint.Application"}


class OfficeError(Exception):
    pass


def com_available(progid: str) -> bool:
    """Is this Office program installed (registered for automation)? Checked in the registry, without starting it."""
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + "\\CLSID"):
            return True
    except OSError:
        return False


def _col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _is_arabic(rows) -> bool:
    return any(isinstance(v, str) and re.search(r"[؀-ۿ]", v) for r in rows for v in r)


class OfficeApps:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ paths and checks
    def resolve(self, path: str, ext: str) -> Path:
        p = Path(expand_path(path))
        if not p.is_absolute():
            p = Path(desktop_dir()) / p
        if p.suffix.lower() != ext:
            p = p.with_suffix(ext)
        return p

    def read_back(self, path: Path) -> dict:
        """Open the saved file with a file library (not the program that wrote it) and report what is inside."""
        ext = path.suffix.lower()
        if ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(path)
            sheets = []
            for ws in wb.worksheets:
                first = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1), [])]
                sheets.append({"name": ws.title, "rows": ws.max_row, "cols": ws.max_column, "first_row": first[:20],
                               "bold_header": bool(ws.cell(1, 1).font and ws.cell(1, 1).font.b),
                               "rtl": bool(ws.sheet_view.rightToLeft)})
            return {"ok": True, "kind": "xlsx", "sheets": sheets, "bytes": path.stat().st_size}
        if ext == ".docx":
            import docx
            d = docx.Document(str(path))
            return {"ok": True, "kind": "docx", "paragraphs": len(d.paragraphs), "tables": len(d.tables),
                    "start": " ".join(p.text for p in d.paragraphs[:5])[:300], "bytes": path.stat().st_size}
        if ext == ".pptx":
            import pptx
            pr = pptx.Presentation(str(path))
            return {"ok": True, "kind": "pptx", "slides": len(pr.slides), "bytes": path.stat().st_size}
        return {"ok": path.is_file(), "kind": ext.lstrip("."), "bytes": path.stat().st_size if path.is_file() else 0}

    ASK_APP = re.compile(r"select an app|how do you want to open|open with|choose an app|اختر تطبيق|كيف تريد فتح|فتح باستخدام", re.I)

    def _handles(self) -> set:
        desk = getattr(self.app, "desktop", None)
        try:
            return {w.get("handle") for w in desk.window_list(300)["windows"]} if desk is not None else set()
        except Exception:  # noqa: BLE001
            return set()

    def _window_for(self, path: Path, wait: float = 30.0, before: set | None = None):
        """The title of a NEW window showing this file, or ('ask', title, handle) when the system asks which program
        to use. Windows that were already open never count (a short name could match any old title)."""
        desk = getattr(self.app, "desktop", None)
        if desk is None:
            return None
        before = before or set()
        stem = path.stem.lower()
        end = time.time() + wait
        while time.time() < end:
            try:
                for w in desk.window_list(300)["windows"]:
                    if w.get("handle") in before:
                        continue
                    t = w.get("title") or ""
                    if stem in t.lower():
                        return t
                    if self.ASK_APP.search(t):
                        return ("ask", t, w.get("handle"))
            except Exception:  # noqa: BLE001
                return None
            time.sleep(0.5)
        return None

    def open_default(self, path: Path) -> dict:
        """Open a file in the program this computer uses for it, then look for its window."""
        before = self._handles()
        try:
            if os.name == "nt":
                os.startfile(str(path))                          # noqa: S606 - the user's own file, by its type
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                opener = shutil.which("xdg-open")
                if not opener:
                    return {"opened": False, "why": "no program to open files (xdg-open missing)"}
                subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
        except OSError as e:
            return {"opened": False, "why": f"no program is set to open {path.suffix} files: {e}"}
        title = self._window_for(path, before=before)
        if isinstance(title, tuple):                  # the system asks which program: none is set for this type
            try:
                self.app.desktop.window_manage("close", handle=title[2])   # the dialog this call itself opened
            except Exception:  # noqa: BLE001
                pass
            return {"opened": False, "window": None,
                    "why": f"no program on this computer opens {path.suffix} files (the system asked: {title[1]!r})"}
        return {"opened": bool(title), "window": title,
                **({} if title else {"why": f"no window showing {path.name} appeared"})}

    # ------------------------------------------------------------------ Excel
    def excel(self, path: str, sheets: list, open_after: bool = True, overwrite: bool = False, task_id: str = "") -> dict:
        p = self.resolve(path, ".xlsx")
        if p.exists() and not overwrite:
            raise OfficeError(f"file already exists: {p} (set overwrite to replace it)")
        p.parent.mkdir(parents=True, exist_ok=True)
        if not sheets or not all(isinstance(s, dict) and isinstance(s.get("rows"), list) for s in sheets):
            raise OfficeError("sheets: a list of {name, rows: [[...], ...]}")
        pre = self.app.undo.before_write(str(p))               # the change can be undone like any other
        if com_available("Excel.Application"):
            out = self._excel_com(p, sheets, open_after, overwrite)
        else:
            docs = getattr(self.app, "documents", None)
            if docs is None:
                raise OfficeError("Excel is not installed and the document engine is not available")
            made = docs.create_excel(f".office/{uuid.uuid4().hex[:10]}.xlsx",
                                     [{**s, "header": s.get("header", True),
                                       "freeze": s.get("freeze", "A2" if s.get("header", True) else None)} for s in sheets],
                                     overwrite=True, task_id=task_id)
            shutil.copyfile(made["path"], p)
            Path(made["path"]).unlink(missing_ok=True)
            out = {"way": "file", "note": "Excel is not installed here: the file was written directly"}
        uid = self.app.undo.after_write(str(p), pre, task_id)
        self.app.events.emit("file_changed", path=str(p), action="modified" if pre.get("existed") else "created",
                             task_id=task_id, size=p.stat().st_size, undo_id=uid)
        if out["way"] == "file" and open_after:
            out["opened_in_app"] = self.open_default(p)
        back = self.read_back(p)
        want = [str(s.get("name") or f"Sheet{i + 1}")[:31] for i, s in enumerate(sheets)]
        got = [s["name"] for s in back.get("sheets", [])]
        first_ok = all(
            [str(v) if v is not None else "" for v in (sh["first_row"][:len(src["rows"][0])] if src["rows"] else [])]
            == [str(v) for v in (src["rows"][0] if src["rows"] else [])]
            for sh, src in zip(back.get("sheets", []), sheets) if not str((src["rows"] or [[""]])[0][0]).startswith("="))
        rows_ok = all(sh["rows"] >= len(src["rows"]) for sh, src in zip(back.get("sheets", []), sheets))
        verified = back["ok"] and [n.lower() for n in got] == [re.sub(r"[\\/*?:\[\]]", "_", n).lower() for n in want] \
            and first_ok and rows_ok
        return {"ok": verified, "path": str(p), **out, "read_back": back, "verified": verified,
                **({} if verified else {"error": "the saved file does not match what was asked"})}

    def _excel_com(self, p: Path, sheets: list, keep_open: bool, overwrite: bool) -> dict:
        import pythoncom
        import win32com.client as w32
        pythoncom.CoInitialize()
        xl = None
        try:
            xl = w32.DispatchEx("Excel.Application")
            xl.Visible = True                                   # the user watches it being filled in
            wb = xl.Workbooks.Add()
            while wb.Worksheets.Count > 1:
                wb.Worksheets(wb.Worksheets.Count).Delete()
            for i, sh in enumerate(sheets):
                self.app.stop.check()
                ws = wb.Worksheets(1) if i == 0 else wb.Worksheets.Add(After=wb.Worksheets(wb.Worksheets.Count))
                ws.Name = re.sub(r"[\\/*?:\[\]]", "_", str(sh.get("name") or f"Sheet{i + 1}"))[:31]
                ws.Activate()
                rows = [list(r) for r in sh["rows"]]
                ncols = max((len(r) for r in rows), default=0)
                for r_i, row in enumerate(rows, 1):                # row by row: visible, and formulas stay formulas
                    self.app.stop.check()
                    for c_i, v in enumerate(row, 1):
                        cell = ws.Cells(r_i, c_i)
                        if isinstance(v, str) and v.startswith("="):
                            cell.Formula = v
                        else:
                            cell.Value = v
                    if len(rows) <= 60:
                        time.sleep(0.03)
                if not rows:
                    continue
                if _is_arabic(rows) or sh.get("rtl") is True:
                    ws.DisplayRightToLeft = True
                last = f"{_col(ncols)}{len(rows)}"
                body = ws.Range(f"A1:{last}")
                if sh.get("header", True) and len(rows) > 1:
                    lo = ws.ListObjects.Add(1, body, None, 1)        # a real Excel table: banded rows + filters
                    lo.TableStyle = sh.get("table_style") or "TableStyleMedium2"
                    hdr = ws.Range(f"A1:{_col(ncols)}1")
                    hdr.Font.Bold = True
                    hdr.Interior.Color = HEADER_BGR
                    hdr.Font.Color = 0xFFFFFF
                else:
                    body.Borders.LineStyle = 1
                for c_i in range(1, ncols + 1):                   # numbers get thousands separators
                    vals = [r[c_i - 1] for r in rows[1:] if c_i - 1 < len(r)]
                    if vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                        fmt = "#,##0.00" if any(isinstance(v, float) and v != int(v) for v in vals) else "#,##0"
                        ws.Range(f"{_col(c_i)}2:{_col(c_i)}{len(rows)}").NumberFormat = fmt
                for rng, fmt in (sh.get("number_formats") or {}).items():
                    rng = str(rng)
                    if re.fullmatch(r"[A-Za-z]+", rng):
                        rng = f"{rng}2:{rng}{max(len(rows), 2)}"
                    ws.Range(rng).NumberFormat = fmt
                ws.Columns.AutoFit()
                for c_i in range(1, ncols + 1):
                    col = ws.Columns(c_i)
                    if col.ColumnWidth > 60:
                        col.ColumnWidth = 60
                if sh.get("header", True) and len(rows) > 1:
                    xl.ActiveWindow.SplitRow = 1
                    xl.ActiveWindow.FreezePanes = True
                ws.Range("A1").Select()
            wb.Worksheets(1).Activate()
            if overwrite:
                xl.DisplayAlerts = False
            wb.SaveAs(str(p), 51)                                  # 51 = .xlsx
            xl.DisplayAlerts = True
            saved_as = wb.FullName
            if not keep_open:
                wb.Close(False)
                xl.Quit()
            return {"way": "excel", "saved_as": saved_as, "excel_version": str(xl.Version) if keep_open else "",
                    "left_open": bool(keep_open)}
        except Exception as e:  # noqa: BLE001
            if xl is not None:
                try:
                    xl.DisplayAlerts = True
                except Exception:  # noqa: BLE001
                    pass
            raise OfficeError(f"Excel automation failed: {e}")
        finally:
            pythoncom.CoUninitialize()

    # ------------------------------------------------------------------ open any Office file in its program
    def open_file(self, path: str) -> dict:
        p = Path(expand_path(path))
        if not p.is_file():
            raise OfficeError(f"file not found: {p}")
        back = self.read_back(p)
        progid = EXT_APP.get(p.suffix.lower())
        if progid and com_available(progid):
            import pythoncom
            import win32com.client as w32
            pythoncom.CoInitialize()
            try:
                appo = w32.Dispatch(progid)
                appo.Visible = True
                if progid.startswith("Excel"):
                    doc = appo.Workbooks.Open(str(p))
                    count = {"sheets": doc.Worksheets.Count}
                elif progid.startswith("Word"):
                    doc = appo.Documents.Open(str(p))
                    count = {"pages": doc.ComputeStatistics(2)}          # wdStatisticPages
                else:
                    doc = appo.Presentations.Open(str(p))
                    count = {"slides": doc.Slides.Count}
                return {"ok": True, "path": str(p), "way": "office", "program": progid.split(".")[0], **count,
                        "read_back": back}
            except Exception as e:  # noqa: BLE001
                raise OfficeError(f"{progid.split('.')[0]} could not open the file: {e}")
            finally:
                pythoncom.CoUninitialize()
        opened = self.open_default(p)
        return {"ok": back.get("ok", False) and opened["opened"], "path": str(p), "way": "default program",
                "opened_in_app": opened, "read_back": back,
                **({} if opened["opened"] else {"error": opened.get("why", "not opened")})}

    def status(self) -> dict:
        return {"excel": com_available("Excel.Application"), "word": com_available("Word.Application"),
                "powerpoint": com_available("PowerPoint.Application"), "desktop": desktop_dir()}

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}

        def write_assess(a, ctx):
            p = self.resolve(a.get("path", ""), ".xlsx")
            docs = getattr(self.app, "documents", None)
            r = docs.assess(str(p), "write", ".xlsx", bool(a.get("overwrite"))) if docs is not None else \
                Assessment().add("write_outside", f"write {p}")
            if docs is None or not docs._in_workspace(p):
                r.add("save_file", f"saves {p.name} to your folder {p.parent}")
            if a.get("open", True):
                r.add("execute", "opens the spreadsheet program")
            return r

        def run_excel(a, ctx):
            try:
                return self.excel(a["path"], a.get("sheets") or [], a.get("open", True), a.get("overwrite", False), ctx.task_id)
            except OfficeError as e:
                return {"ok": False, "error": str(e)}

        def run_open(a, ctx):
            try:
                return self.open_file(a["path"])
            except OfficeError as e:
                return {"ok": False, "error": str(e)}

        reg.register(Tool(
            "excel_build", "Build a real, professionally formatted spreadsheet and save it (default: the Desktop). On "
            "Windows with Excel it is filled in inside the visible Excel window (table style, bold coloured header, "
            "number formats, auto widths, frozen header, right-to-left for Arabic); otherwise the .xlsx is written and "
            "opened in the computer's program. The saved file is read back and checked. sheets: [{name, rows: "
            "[[header...], [values...]], number_formats?: {'C': '0.0%'}, header?: true}]; strings starting with '=' are formulas.",
            {"type": "object", "properties": {
                "path": S, "open": {"type": "boolean"}, "overwrite": {"type": "boolean"},
                "sheets": {"type": "array", "items": {"type": "object", "properties": {
                    "name": S, "rows": {"type": "array", "items": {"type": "array"}}, "header": {"type": "boolean"},
                    "number_formats": {"type": "object"}, "rtl": {"type": "boolean"}}, "required": ["rows"]}}},
             "required": ["path", "sheets"]},
            run_excel, assess=write_assess, group="skills", platforms=("windows", "linux", "macos"),
            summary=lambda a: f"build spreadsheet {a.get('path')}"))
        reg.register(Tool(
            "office_open", "Open a Word/Excel/PowerPoint (or any) file in its program on this computer and confirm it "
            "really opened: counts pages/sheets/slides through Office when installed, and reads the file back.",
            {"type": "object", "properties": {"path": S}, "required": ["path"]},
            run_open, categories=("execute",), group="skills", platforms=("windows", "linux", "macos"),
            summary=lambda a: f"open {a.get('path')}"))
