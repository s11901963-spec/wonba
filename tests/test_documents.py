"""Document engine: real docx/xlsx/pptx files created through the tool executor and re-opened with the libraries."""
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from wonba.dev.documents import DocumentEngine
        cls.app = make_app(approve=True, modules=["files"])
        cls.eng = DocumentEngine(cls.app)
        cls.eng.register_tools(cls.app.tools)
        cls.ws = Path(cls.app.workspace)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.app)

    def run_tool(self, name, args):
        return self.app.executor.execute(name, args, ToolContext(self.app, task_id="t1"))

    def test_word_arabic_rtl_and_table(self):
        out = self.run_tool("doc_create_word", {
            "path": "report.docx", "title": "تقرير المبيعات",
            "sections": [{"heading": "الملخص", "paragraphs": ["هذا نص عربي للاختبار **مهم**"],
                          "bullets": ["بند أول", "بند ثان"],
                          "table": {"headers": ["الشهر", "المبلغ"], "rows": [["يناير", 100], ["فبراير", 250]]}},
                         {"heading": "English part", "paragraphs": ["Plain English paragraph."]}]})
        self.assertTrue(out.ok, out.error)
        import docx
        from docx.oxml.ns import qn
        d = docx.Document(str(self.ws / "report.docx"))
        texts = [p.text for p in d.paragraphs]
        self.assertIn("تقرير المبيعات", texts)
        self.assertIn("هذا نص عربي للاختبار مهم", texts)
        arabic = next(p for p in d.paragraphs if p.text.startswith("هذا نص"))
        self.assertIsNotNone(arabic._p.pPr.find(qn("w:bidi")))
        self.assertTrue(any(r.bold and r.text == "مهم" for r in arabic.runs))
        english = next(p for p in d.paragraphs if p.text == "Plain English paragraph.")
        self.assertTrue(english._p.pPr is None or english._p.pPr.find(qn("w:bidi")) is None)
        self.assertEqual(d.tables[0].rows[2].cells[1].text, "250")
        self.assertEqual(d.tables[0].rows[0].cells[0].text, "الشهر")
        self.assertEqual(out.data["bullets"], 2)

    def test_excel_formulas_formats_freeze_chart(self):
        out = self.run_tool("doc_create_excel", {
            "path": "sales.xlsx",
            "sheets": [{"name": "Sales", "rows": [["Month", "Amount"], ["Jan", 10], ["Feb", 20], ["Total", "=SUM(B2:B3)"]],
                        "number_formats": {"B": "#,##0.00"}, "column_widths": {"A": 22, "B": 14}, "freeze": "A2",
                        "chart": {"type": "bar", "title": "Sales", "data": "B1:B3", "categories": "A2:A3", "anchor": "D2"}},
                       {"name": "مبيعات", "rows": [["الشهر", "القيمة"], ["يناير", 5]],
                        "chart": {"type": "line", "data": "B1:B2", "categories": "A2:A2"}}]})
        self.assertTrue(out.ok, out.error)
        import openpyxl
        wb = openpyxl.load_workbook(str(self.ws / "sales.xlsx"))
        ws = wb["Sales"]
        self.assertEqual(ws["B4"].value, "=SUM(B2:B3)")
        self.assertEqual(ws["B2"].number_format, "#,##0.00")
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertEqual(ws.column_dimensions["A"].width, 22)
        self.assertTrue(ws["A1"].font.bold)
        self.assertEqual(len(ws._charts), 1)
        self.assertEqual(type(ws._charts[0]).__name__, "BarChart")
        self.assertEqual(type(wb["مبيعات"]._charts[0]).__name__, "LineChart")
        self.assertTrue(wb["مبيعات"].sheet_view.rightToLeft)
        self.assertFalse(ws.sheet_view.rightToLeft)

    def test_pptx_slides_notes_table_arabic(self):
        out = self.run_tool("doc_create_pptx", {
            "path": "deck.pptx", "title": "عرض المشروع",
            "slides": [{"title": "الأهداف", "bullets": ["هدف أول", "Second goal"], "notes": "ملاحظات المتحدث"},
                       {"title": "Numbers", "table": {"headers": ["A", "B"], "rows": [[1, 2], [3, 4]]}, "notes": "tbl"},
                       {"title": "Both", "bullets": ["x"], "table": {"headers": ["h"], "rows": [["v"]]}}]})
        self.assertTrue(out.ok, out.error)
        from pptx import Presentation
        prs = Presentation(str(self.ws / "deck.pptx"))
        self.assertEqual(len(prs.slides), 4)
        self.assertEqual(out.data["slides"], 4)
        s1 = prs.slides[1]
        self.assertEqual(s1.shapes.title.text, "الأهداف")
        self.assertEqual(s1.notes_slide.notes_text_frame.text, "ملاحظات المتحدث")
        self.assertEqual(s1.shapes.title.text_frame.paragraphs[0]._p.pPr.get("rtl"), "1")
        tbl = next(sh for sh in prs.slides[2].shapes if getattr(sh, "has_table", False) and sh.has_table).table
        self.assertEqual(tbl.cell(2, 1).text, "4")

    def test_doc_read_all_types(self):
        self.run_tool("doc_create_excel", {"path": "r.xlsx", "sheets": [
            {"name": "S", "rows": [["a", 1], ["b", "=A1&B1"]], "freeze": "A2",
             "chart": {"type": "bar", "data": "B1:B1"}}]})
        self.run_tool("doc_create_word", {"path": "r.docx", "title": "T", "sections": [{"heading": "H", "paragraphs": ["نص"]}]})
        self.run_tool("doc_create_pptx", {"path": "r.pptx", "slides": [{"title": "One", "bullets": ["p"], "notes": "n"}]})
        x = self.run_tool("doc_read", {"path": "r.xlsx"})
        self.assertTrue(x.ok, x.error)
        sh = x.data["sheets"][0]
        f = next(c for c in sh["cells"] if c["cell"] == "B2")
        self.assertEqual(f["formula"], "=A1&B1")
        self.assertEqual(sh["formulas"], 1)
        self.assertEqual(sh["charts"], 1)
        self.assertEqual(sh["freeze_panes"], "A2")
        w = self.run_tool("doc_read", {"path": "r.docx"})
        self.assertIn("نص", w.data["text"])
        self.assertTrue(any(p["rtl"] for p in w.data["paragraphs"] if p["text"] == "نص"))
        pp = self.run_tool("doc_read", {"path": "r.pptx"})
        self.assertEqual(pp.data["slide_count"], 1)
        self.assertEqual(pp.data["slides"][0]["notes"], "n")
        self.assertEqual(pp.data["slides"][0]["title"], "One")

    def test_markdown_to_docx(self):
        md = ("# العنوان الرئيسي\n\nفقرة **عريضة** و *مائلة*.\n\n- نقطة 1\n- نقطة 2\n\n1. أول\n2. ثان\n\n"
              "| الاسم | القيمة |\n|---|---|\n| س | 5 |\n\n```\ncode line\n```\n\n## English H2\n\nHello world.\n")
        out = self.run_tool("doc_convert_markdown", {"path": "md.docx", "markdown": md})
        self.assertTrue(out.ok, out.error)
        import docx
        d = docx.Document(str(self.ws / "md.docx"))
        styles = {p.text: p.style.name for p in d.paragraphs}
        self.assertEqual(styles["العنوان الرئيسي"], "Heading 1")
        self.assertEqual(styles["English H2"], "Heading 2")
        self.assertEqual(styles["نقطة 1"], "List Bullet")
        self.assertEqual(styles["أول"], "List Number")
        self.assertEqual(d.tables[0].rows[1].cells[1].text, "5")
        para = next(p for p in d.paragraphs if p.text.startswith("فقرة"))
        self.assertTrue(any(r.bold for r in para.runs) and any(r.italic for r in para.runs))
        self.assertEqual((out.data["tables"], out.data["bullets"], out.data["code_blocks"]), (1, 4, 1))
        # from a source file
        (self.ws / "n.md").write_text("# Hi\n\ntext", encoding="utf-8")
        o2 = self.run_tool("doc_convert_markdown", {"path": "n.docx", "source": "n.md"})
        self.assertTrue(o2.ok, o2.error)

    def test_workspace_only_overwrite_and_approval(self):
        outside = self.app._tmp / "outside.docx"
        o = self.run_tool("doc_create_word", {"path": str(outside), "sections": [{"paragraphs": ["x"]}]})
        self.assertFalse(o.ok)
        self.assertFalse(outside.exists())
        self.run_tool("doc_create_word", {"path": "ow.docx", "sections": [{"paragraphs": ["first"]}]})
        o = self.run_tool("doc_create_word", {"path": "ow.docx", "sections": [{"paragraphs": ["second"]}]})
        self.assertFalse(o.ok)
        self.assertIn("موجود", o.error)
        asked = []
        self.app.approvals.interactive = lambda req: (asked.append(req.categories) or True, "once")
        o = self.run_tool("doc_create_word", {"path": "ow.docx", "overwrite": True, "sections": [{"paragraphs": ["second"]}]})
        self.assertTrue(o.ok, o.error)
        self.assertTrue(any("overwrite" in c for c in asked))
        import docx
        self.assertEqual(docx.Document(str(self.ws / "ow.docx")).paragraphs[0].text, "second")
        # a plain new-file creation is a normal workspace write: no prompt
        asked.clear()
        self.run_tool("doc_create_word", {"path": "fresh.docx", "sections": [{"paragraphs": ["x"]}]})
        self.assertEqual(asked, [])
        # denied overwrite leaves the old file intact
        self.app.approvals.interactive = lambda req: (False, "once")
        o = self.run_tool("doc_create_word", {"path": "ow.docx", "overwrite": True, "sections": [{"paragraphs": ["third"]}]})
        self.assertEqual(o.status, "denied")
        self.assertEqual(docx.Document(str(self.ws / "ow.docx")).paragraphs[0].text, "second")
        self.app.approvals.interactive = lambda req: (True, "once")

    def test_missing_library_message(self):
        import wonba.dev.documents as d
        old = dict(d._LIBS)
        d._LIBS["docx"] = ("python-docx", "no_such_module_xyz")
        try:
            with self.assertRaises(d.DocumentError) as cm:
                d._need("docx")
            self.assertIn("غير مثبتة", str(cm.exception))
        finally:
            d._LIBS.update(old)


if __name__ == "__main__":
    unittest.main()
