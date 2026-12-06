"""Browser control in a real Chrome against a real local website: read, click, type, choose, submit (asks), password
fields (refused), download (asks), upload (asks)."""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402
from wonba.agent.tools import ToolContext  # noqa: E402
from wonba.dev.file_operator import browser_executable  # noqa: E402

POSTS = []
HOME = """<!doctype html><html dir="rtl"><body><h1>مصنع التجربة</h1>
<a href="/about">من نحن</a>
<form action="/order" method="post" enctype="multipart/form-data">
 <label for="n">الاسم</label><input id="n" name="name">
 <label for="p">كلمة المرور</label><input id="p" name="pw" type="password">
 <label for="c">المدينة</label><select id="c" name="city"><option>الرياض</option><option>جدة</option></select>
 <label for="f">المرفق</label><input id="f" name="doc" type="file">
 <button type="submit">إرسال الطلب</button>
</form>
<a href="/files/price-list.csv" download>تحميل قائمة الأسعار</a></body></html>"""


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/":
            return self._send(200, HOME)
        if self.path == "/about":
            return self._send(200, "<html><body><h1>من نحن</h1><p>مصنع سعودي</p></body></html>")
        if self.path == "/files/price-list.csv":
            return self._send(200, "item,price\nبرغي,2\n", "text/csv; charset=utf-8",
                              {"Content-Disposition": 'attachment; filename="price-list.csv"'})
        return self._send(404, "no")

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        POSTS.append(data)
        return self._send(200, "<html><body><h1>تم استلام الطلب</h1></body></html>")


@unittest.skipUnless(browser_executable(), "no Chrome/Edge on this machine")
class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        POSTS.clear()
        self.asked, self.answer = [], True
        self.app = make_app(approve=lambda r: (self.asked.append(r) or self.answer, "once"))
        self.app.settings.set("browser.headless", True)
        self.ctx = ToolContext(self.app, task_id="br")

    def tearDown(self):
        cleanup(self.app)

    def run_tool(self, tool, **a):
        return self.app.executor.execute(tool, a, self.ctx)

    def ref(self, els, text):
        return next(e["ref"] for e in els if text in e["text"])

    def test_read_click_type_choose_submit_download_upload(self):
        r = self.run_tool("browser_open", url=self.url)
        self.assertTrue(r.ok, r.error)
        els = r.data["elements"]
        self.assertIn("مصنع التجربة", r.data["text"])
        self.assertEqual(self.run_tool("browser_type", ref=self.ref(els, "الاسم"), text="مصنع الأمل").ok, True)
        self.assertTrue(self.run_tool("browser_choose", ref=self.ref(els, "المدينة"), value="جدة").ok)
        # a password field: never typed into
        r = self.run_tool("browser_type", ref=self.ref(els, "كلمة المرور"), text="secret")
        self.assertFalse(r.ok)
        # attaching a file asks (it leaves the computer with the form)
        (Path(self.app.workspace) / "offer.txt").write_text("عرض سعر", encoding="utf-8")
        n = len(self.asked)
        self.assertTrue(self.run_tool("browser_upload", ref=self.ref(els, "المرفق"), path="offer.txt").ok)
        self.assertIn("network_send", self.asked[n].categories)
        # the send button asks every time; refused -> nothing reaches the website
        self.answer = False
        self.assertFalse(self.run_tool("browser_click", ref=self.ref(els, "إرسال الطلب")).ok)
        self.assertEqual(POSTS, [])
        self.answer = True
        r = self.run_tool("browser_click", ref=self.ref(els, "إرسال الطلب"))
        self.assertTrue(r.ok, r.error)
        self.assertIn("تم استلام الطلب", r.data["text"])
        body = POSTS[0].decode("utf-8", "replace")
        self.assertIn("مصنع الأمل", body)
        self.assertIn("جدة", body)
        self.assertIn("عرض سعر", body)
        self.assertNotIn("secret", body)
        # download asks, then lands in the workspace
        els = self.run_tool("browser_back").data["elements"]
        n = len(self.asked)
        r = self.run_tool("browser_download", ref=self.ref(els, "تحميل قائمة الأسعار"))
        self.assertTrue(r.ok, r.error)
        self.assertIn("download", self.asked[n].categories)
        self.assertIn("برغي", Path(r.data["saved"]).read_text(encoding="utf-8"))
        # a plain link navigates; a screenshot is a real image
        els = self.run_tool("browser_read").data["elements"]
        r = self.run_tool("browser_click", ref=self.ref(els, "من نحن"))
        self.assertTrue(r.data["navigated"] and "مصنع سعودي" in r.data["text"])
        shot = self.run_tool("browser_screenshot").data["path"]
        self.assertEqual(Path(shot).read_bytes()[:4], b"\x89PNG")

    def test_offline_mode_disables_the_browser(self):
        self.app.set_offline(True, persist=False)
        self.assertFalse(self.run_tool("browser_open", url=self.url).ok)


if __name__ == "__main__":
    unittest.main()
