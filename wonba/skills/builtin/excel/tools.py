"""Excel skill tools (openpyxl, MIT). Writes are undo-able and path-checked like any file write."""
from pathlib import Path

from wonba.agent.tools import Tool
from wonba.core.risk import assess_path


def register(reg, app):
    def _p(a):
        p = Path(a["path"]).expanduser()
        return p if p.is_absolute() else Path(app.workspace) / p

    def read(a, ctx):
        import openpyxl
        wb = openpyxl.load_workbook(_p(a), read_only=True, data_only=True)
        ws = wb[a["sheet"]] if a.get("sheet") else wb.active
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= int(a.get("max_rows", 200)):
                break
            rows.append([("" if v is None else v if isinstance(v, (int, float, bool)) else str(v)) for v in row])
        res = {"ok": True, "path": str(_p(a)), "sheet": ws.title, "sheets": wb.sheetnames, "rows": rows}
        wb.close()
        return res

    def write(a, ctx):
        import openpyxl
        p = _p(a)
        p.parent.mkdir(parents=True, exist_ok=True)
        pre = app.undo.before_write(str(p))
        if p.exists():
            wb = openpyxl.load_workbook(p)          # keep other sheets, replace only the target sheet
        else:
            wb = openpyxl.Workbook()
            wb.remove(wb.active)
        name = a.get("sheet") or "Sheet1"
        if name in wb.sheetnames:
            wb.remove(wb[name])
        ws = wb.create_sheet(name)
        for row in a["rows"]:
            ws.append(row if isinstance(row, list) else [row])
        wb.save(p)
        uid = app.undo.after_write(str(p), pre, ctx.task_id)
        app.events.emit("file_changed", path=str(p), action="excel_write", task_id=ctx.task_id)
        return {"ok": True, "path": str(p), "sheet": name, "rows_written": len(a["rows"]), "undo_id": uid}

    reg.register(Tool("excel_read", "Read rows from an .xlsx file.",
                      {"type": "object", "properties": {"path": {"type": "string"}, "sheet": {"type": "string"},
                                                        "max_rows": {"type": "integer"}}, "required": ["path"]},
                      read, assess=lambda a, c: assess_path(str(_p(a)), "read", str(app.workspace), str(app.data_dir)),
                      group="skills", summary=lambda a: f"read Excel {a.get('path')}"))
    reg.register(Tool("excel_write", "Write rows (array of arrays) into a sheet of an .xlsx file (creates it if needed).",
                      {"type": "object", "properties": {"path": {"type": "string"}, "rows": {"type": "array"},
                                                        "sheet": {"type": "string"}}, "required": ["path", "rows"]},
                      write, assess=lambda a, c: assess_path(str(_p(a)), "write", str(app.workspace), str(app.data_dir)),
                      group="skills", summary=lambda a: f"write Excel {a.get('path')} ({len(a.get('rows', []))} rows)"))


def selftest(app):
    """Write a small workbook in the workspace, read it back, remove it."""
    import openpyxl
    p = Path(app.workspace) / ".wonba-selftest.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["اختبار", 1])
    wb.save(p)
    back = openpyxl.load_workbook(p).active["A1"].value
    p.unlink(missing_ok=True)
    return {"ok": back == "اختبار", "detail": "wrote and read back a real .xlsx" if back == "اختبار" else f"read back {back!r}"}
