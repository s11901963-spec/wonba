"""Real test of the spreadsheet workflow on this computer: build a formatted sales sheet, save it to the Desktop,
open it in this computer's program, read it back. Prints and saves shots/office-report.json (+ a screenshot)."""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wonba.app import App  # noqa: E402
from wonba.control.computer import desktop_dir  # noqa: E402

tmp = Path(tempfile.mkdtemp(prefix="wonba-office-"))
app = App(data_dir=tmp / "data", workspace=tmp / "ws")
app.approvals.interactive = lambda req: (True, "once")
path = Path(desktop_dir()) / "WONBA مبيعات.xlsx"
path.unlink(missing_ok=True)
rows = [["الشهر", "المبيعات", "التكلفة", "الربح"], ["يناير", 12500, 8000.5, "=B2-C2"], ["فبراير", 14200, 9100.25, "=B3-C3"],
        ["مارس", 16100, 9900, "=B4-C4"], ["المجموع", "=SUM(B2:B4)", "=SUM(C2:C4)", "=SUM(D2:D4)"]]
t0 = time.time()
res = app.office.excel(str(path), [{"name": "الربع الأول", "rows": rows}], open_after=True)
res["seconds"] = round(time.time() - t0, 1)
res["status"] = app.office.status()
Path(ROOT / "shots").mkdir(exist_ok=True)
try:
    time.sleep(3)
    app.desktop.screenshot(path=str(ROOT / "shots" / "office-screen.png"))
except Exception as e:  # noqa: BLE001
    res["screenshot_error"] = str(e)
(ROOT / "shots" / "office-report.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
app.close()
sys.exit(0 if res.get("verified") else 1)
