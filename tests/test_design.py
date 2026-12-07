"""Design quality check (real browser) and packing a page for publishing."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402
from wonba.dev.file_operator import browser_executable  # noqa: E402


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.d = Path(self.app.workspace) / "designs" / "x"
        self.d.mkdir(parents=True)

    def tearDown(self):
        cleanup(self.app)

    def test_bundle_puts_css_and_pictures_inside(self):
        (self.d / "s.css").write_text("h1{color:red}", encoding="utf-8")
        (self.d / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        (self.d / "index.html").write_text('<title>T</title><link rel="stylesheet" href="s.css"><img src="p.png"><h1>x</h1>',
                                           encoding="utf-8")
        html, title = self.app.design.bundle("designs/x")
        self.assertEqual(title, "T")
        self.assertIn("<style>h1{color:red}</style>", html)
        self.assertIn('src="data:image/png;base64,', html)

    def test_publish_needs_approval(self):
        (self.d / "index.html").write_text("<p>x</p>", encoding="utf-8")
        from wonba.agent.tools import ToolContext
        self.app.approvals.interactive = lambda req: (False, "once")
        out = self.app.executor.execute("publish_page", {"path": "designs/x"}, ToolContext(self.app, "t"))
        self.assertEqual(out.status, "denied")

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge")
    def test_check_finds_real_problems(self):
        (self.d / "index.html").write_text(
            '<body style="margin:0"><div style="position:absolute;left:1000px;font-size:80px;white-space:nowrap">خارج</div>'
            '<p style="color:#eee;font-size:9px">باهت</p></body>', encoding="utf-8")
        r = self.app.design.check("designs/x", "square")
        kinds = {i["kind"] for i in r["issues"]}
        self.assertFalse(r["passed"])
        self.assertTrue({"outside", "tiny_text", "low_contrast", "no_lang"} <= kinds, kinds)


if __name__ == "__main__":
    unittest.main()
