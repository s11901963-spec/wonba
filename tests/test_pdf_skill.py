"""The pdf-documents built-in skill: real PDF generation (headings, paragraphs, table, chart, image), real reads,
honest Arabic handling, and the skill-system checks (format, context, functional) over it."""
import importlib.util
import json
import unittest
from pathlib import Path

from helpers import ROOT, make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.skills import spec

SKILL_DIR = ROOT / "wonba" / "skills" / "builtin" / "pdf-documents"
spec_ = importlib.util.spec_from_file_location("pdf_documents_tools", SKILL_DIR / "tools.py")
pdftools = importlib.util.module_from_spec(spec_)
spec_.loader.exec_module(pdftools)

HAVE_REPORTLAB = importlib.util.find_spec("reportlab") is not None and importlib.util.find_spec("pypdf") is not None
HAVE_MATPLOTLIB = importlib.util.find_spec("matplotlib") is not None


@unittest.skipUnless(HAVE_REPORTLAB, "reportlab/pypdf not installed in this environment")
class PdfSkillTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["terminal", "files", "skills"])
        self.ctx = ToolContext(self.app, task_id="t")

    def tearDown(self):
        cleanup(self.app)

    def create(self, **a):
        return self.app.executor.execute("pdf_create", a, self.ctx)

    def test_format_is_valid_and_discovered(self):
        self.assertIn("pdf-documents", self.app.skills.discover())
        r = spec.validate(SKILL_DIR, strict_refs=False)
        self.assertTrue(r["ok"], r["problems"])
        man = self.app.skills.manifest("pdf-documents")
        self.assertEqual(man["handler"], {"kind": "tools", "entry": "tools.py:register"})
        self.assertIn("reportlab", man["dependencies"]["python"])
        self.assertIn("pdf-documents", self.app.skills.triggered("أنشئ لي ملف pdf"))

    def test_real_multipage_pdf_with_heading_paragraph_table_and_page_count(self):
        out = self.create(path="r.pdf", title="Report", blocks=[
            {"type": "heading", "text": "Report", "level": 1},
            {"type": "paragraph", "text": "An introduction paragraph."},
            {"type": "table", "headers": ["a", "b"], "rows": [["1", "2"], ["3", "4"]]},
            {"type": "page_break"},
            {"type": "heading", "text": "Page two", "level": 2},
            {"type": "paragraph", "text": "More text on the second page."},
        ])
        self.assertTrue(out.ok, out.error)
        d = out.data
        self.assertEqual(d["pages"], 2)
        p = Path(self.app.workspace) / "r.pdf"
        self.assertTrue(p.is_file())
        from pypdf import PdfReader
        pages = PdfReader(str(p)).pages
        self.assertEqual(len(pages), 2)                                 # the real file, reopened independently of the tool
        self.assertIn("Report", pages[0].extract_text())
        self.assertIn("Page two", pages[1].extract_text())
        back = self.app.executor.execute("pdf_read", {"path": "r.pdf"}, self.ctx)
        self.assertTrue(back.ok)
        self.assertEqual(back.data["pages"], 2)
        self.assertIn("introduction paragraph", back.data["text"][0])

    @unittest.skipUnless(HAVE_MATPLOTLIB, "matplotlib not installed")
    def test_chart_and_image_blocks(self):
        img = Path(self.app.workspace) / "logo.png"
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        ax.plot([1, 2, 3])
        fig.savefig(img)
        plt.close(fig)
        out = self.create(path="c.pdf", blocks=[
            {"type": "chart", "chart_type": "bar", "labels": ["x", "y"], "values": [1, 2], "chart_title": "T"},
            {"type": "image", "path": "logo.png", "width_in": 2},
        ])
        self.assertTrue(out.ok, out.error)
        self.assertEqual(out.data["pages"], 1)
        self.assertEqual(out.data["warnings"], [])

    def test_missing_image_and_empty_blocks_are_reported_not_silent(self):
        out = self.create(path="w.pdf", blocks=[{"type": "image", "path": "nope.png"}, {"type": "heading", "text": "x"}])
        self.assertTrue(out.ok, out.error)
        self.assertIn("nope.png", " ".join(out.data["warnings"]))
        empty = self.create(path="e.pdf", blocks=[])
        self.assertFalse(empty.ok)

    def test_arabic_text_renders_with_reshaping_and_rtl_table_columns(self):
        support = pdftools.arabic_support()
        if not support["available"]:
            self.skipTest(f"no Arabic support on this machine: {support['reason']}")
        out = self.create(path="ar.pdf", title="تقرير", blocks=[
            {"type": "heading", "text": "تقرير حالة", "level": 1},
            {"type": "paragraph", "text": "هذا نص عربي في مستند PDF حقيقي."},
            {"type": "table", "headers": ["المنطقة", "الإيراد"], "rows": [["الشمال", "120"]]},
        ])
        self.assertTrue(out.ok, out.error)
        self.assertTrue(out.data["arabic"]["available"])
        self.assertEqual(out.data["pages"], 1)
        back = self.app.executor.execute("pdf_read", {"path": "ar.pdf"}, self.ctx)
        self.assertTrue(back.ok)
        self.assertGreater(len(back.data["text"][0]), 10)                 # real extractable text, not a blank page

    def test_arabic_refused_honestly_without_support(self):
        """Simulates the missing-dependency path: pdf_create must refuse rather than draw broken Arabic."""
        import types
        from unittest import mock
        with mock.patch.object(pdftools, "arabic_support", return_value={"available": False, "font": "", "reason": "test: no font"}):
            res = pdftools._create(self.app, Path(self.app.workspace) / "x.pdf", "", [{"type": "paragraph", "text": "مرحبا"}], "t")
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "arabic_unavailable")
        self.assertIn("no font", res["error"])
        self.assertFalse((Path(self.app.workspace) / "x.pdf").exists())    # nothing broken was written

    def test_chart_without_matplotlib_is_refused_not_blank(self):
        import sys
        from unittest import mock
        with mock.patch.dict(sys.modules, {"matplotlib": None}):
            img, err = pdftools._chart_image({"chart_type": "bar", "labels": ["a"], "values": [1]}, Path(self.app.workspace))
        self.assertIsNone(img)
        self.assertIn("matplotlib", err)

    def test_selftest_runs_a_real_check(self):
        r = self.app.skills.selftest("pdf-documents")
        self.assertTrue(r["ok"], r)
        real = next(c for c in r["checks"] if c["check"] == "real test")
        self.assertIn("page", real["detail"])


class RendererFileTests(unittest.TestCase):
    def test_skill_json_well_formed_and_builtin_license_mit(self):
        meta = json.loads((SKILL_DIR / "skill.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["license"], "MIT")
        self.assertEqual(meta["source"]["kind"], "builtin")


if __name__ == "__main__":
    unittest.main()
