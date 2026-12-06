"""AI File Operator: real files of nine formats are made in staging, previewed, saved only after approval, and verified."""
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402
from wonba.agent.tools import ToolContext  # noqa: E402
from wonba.dev.file_operator import browser_executable  # noqa: E402

FACTORIES = [["اسم المصنع", "الهاتف", "البريد", "حالة التواصل"]] + [
    [f"مصنع {i}", f"05{i:08d}", f"f{i}@example.sa", "لم يتم" if i % 2 else "تم"] for i in range(1, 201)]


class FileOperatorTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.answer = True
        self.app = make_app(approve=lambda req: (self.asked.append(req) or self.answer, "once"))
        self.ctx = ToolContext(self.app, task_id="fo")
        self.out = Path(tempfile.mkdtemp(prefix="wonba-user-folder-"))     # a folder outside the workspace

    def tearDown(self):
        cleanup(self.app)
        shutil.rmtree(self.out, ignore_errors=True)

    def run_tool(self, tool, **args):
        return self.app.executor.execute(tool, args, self.ctx)

    def make(self, kind, name, spec):
        r = self.run_tool("file_create", kind=kind, name=name, spec=spec)
        self.assertTrue(r.ok, r.error)
        return r.data

    def save(self, sid, dest, **kw):
        return self.run_tool("file_save", staged_id=sid, destination=str(dest), **kw)

    def test_excel_200_factories_preview_approval_save_verify(self):
        d = self.make("xlsx", "مصانع جدة", {"sheets": [{"name": "المصانع", "rows": FACTORIES, "header": True,
                                                           "freeze": "A2", "column_widths": {"A": 22, "C": 26}}]})
        self.assertIn(".wonba-staging", d["staged_path"])
        self.assertIn("مصنع 1", json.dumps(d["preview"], ensure_ascii=False))
        self.assertEqual(self.asked, [])                                   # making a staged file never asks
        r = self.save(d["staged_id"], self.out)
        self.assertTrue(r.ok, r.error)
        self.assertEqual(len(self.asked), 1)                               # saving always asks, with the destination
        self.assertIn("save_file", self.asked[0].categories)
        self.assertIn(str(self.out), " ".join(self.asked[0].reasons))
        self.assertTrue(r.data["verified"], r.data["checks"])
        import openpyxl
        ws = openpyxl.load_workbook(Path(r.data["saved"]))["المصانع"]
        self.assertEqual((ws.max_row, ws["A201"].value, ws["D2"].value), (201, "مصنع 200", "لم يتم"))
        self.assertFalse(Path(d["staged_path"]).exists())                  # staging cleaned after a verified save

    def test_denied_save_writes_nothing(self):
        d = self.make("txt", "notes", {"text": "سطر أول\nسطر ثاني"})
        self.answer = False
        r = self.save(d["staged_id"], self.out / "notes.txt")
        self.assertFalse(r.ok)
        self.assertFalse((self.out / "notes.txt").exists())
        self.assertEqual(self.run_tool("file_preview", staged_id=d["staged_id"]).data["preview"]["text"], "سطر أول\nسطر ثاني")

    def test_every_save_asks_again_and_overwrite_needs_the_flag(self):
        a = self.make("csv", "list", {"headers": ["الاسم", "المدينة"], "rows": [["علي", "جدة"]]})
        self.assertTrue(self.save(a["staged_id"], self.out).ok)
        b = self.make("csv", "list", {"headers": ["الاسم"], "rows": [["سارة"]]})
        r = self.save(b["staged_id"], self.out)
        self.assertFalse(r.ok)
        self.assertIn("already exists", r.error)
        r = self.save(b["staged_id"], self.out, overwrite=True)
        self.assertTrue(r.ok, r.error)
        self.assertIn("overwrite", self.asked[-1].categories)
        self.assertEqual(len(self.asked), 3)                               # no open-ended approval
        self.assertIn("سارة", (self.out / "list.csv").read_text(encoding="utf-8-sig"))

    def test_word_powerpoint_zip(self):
        w = self.make("docx", "تقرير", {"title": "تقرير المصانع", "sections": [{"heading": "الملخص", "paragraphs": ["200 مصنع"],
                                                                         "table": {"headers": ["الحالة", "العدد"], "rows": [["تم", "100"]]}}]})
        p = self.make("pptx", "عرض", {"title": "عرض المصانع", "slides": [{"title": "الأرقام", "bullets": ["200 مصنع", "100 تم التواصل"]}]})
        z = self.make("zip", "حزمة", {"files": [{"name": "readme.txt", "content": "مرحبا"}, {"name": "data/a.csv", "content": "a,b"}]})
        self.assertEqual([f["name"] for f in z["preview"]["files"]], ["readme.txt", "data/a.csv"])
        for d in (w, p, z):
            r = self.save(d["staged_id"], self.out)
            self.assertTrue(r.ok and r.data["verified"], (r.error, r.data))
        with zipfile.ZipFile(self.out / "حزمة.zip") as zf:
            self.assertEqual(zf.read("readme.txt").decode(), "مرحبا")
        with self.assertRaises(Exception):
            self.app.file_operator.create("zip", "bad", {"files": [{"name": "../evil.txt", "content": "x"}]})

    @unittest.skipUnless(browser_executable(), "no Chrome/Edge on this machine")
    def test_pdf_and_images_rendered_by_the_real_browser(self):
        spec = {"title": "تقرير مصانع جدة", "paragraphs": ["عدد المصانع 200"],
                "table": {"headers": ["الحالة", "العدد"], "rows": [["تم", "100"], ["لم يتم", "100"]]}}
        pdf = self.make("pdf", "تقرير", spec)
        self.assertGreaterEqual(pdf["preview"]["pages"], 1)
        self.assertIn("عدد المصانع 200", pdf["preview"]["text"])
        png = self.make("png", "بطاقة", {**spec, "width": 800, "height": 400})
        jpg = self.make("jpg", "بطاقة", {**spec, "width": 640, "height": 360})
        self.assertEqual(png["preview"]["width"], 800)
        self.assertEqual(jpg["preview"]["width"], 640)
        for d in (pdf, png, jpg):
            r = self.save(d["staged_id"], self.out)
            self.assertTrue(r.ok and r.data["verified"], (r.error, r.data))
        self.assertEqual((self.out / "تقرير.pdf").read_bytes()[:5], b"%PDF-")

    def test_blocked_destinations_and_unknown_ids(self):
        d = self.make("txt", "x", {"text": "x"})
        r = self.save(d["staged_id"], Path(self.app.data_dir) / "x.txt")      # WONBA's own state
        self.assertFalse(r.ok)
        self.assertFalse(self.run_tool("file_preview", staged_id="../../etc").ok)


if __name__ == "__main__":
    unittest.main()
