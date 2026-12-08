"""The WONBA browser panel in the app, driven by a real Chrome: open a page, see its elements, click and type through /api/tool."""
import os
import shutil
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from helpers import make_app, cleanup
from wonba.ui.server import UIServer

CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None

PAGE = ("<html><head><title>صفحة الاختبار</title></head><body><h1>أهلاً بك</h1>"
        "<input id='n' placeholder='الاسم'><button onclick=\"document.getElementById('o').textContent='مرحباً '+document.getElementById('n').value\">تحية</button>"
        "<p id='o'>لا شيء بعد</p></body></html>")


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        b = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class BrowserPanelTests(unittest.TestCase):
    def setUp(self):
        self.site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.app = make_app(approve=True)
        self.app.settings.set("browser.headless", True)
        self.ui = UIServer(self.app, "127.0.0.1", 0).start()
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        self.page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.ui.url)
        self.page.wait_for_selector("body[data-ready='1']", timeout=15000)

    def tearDown(self):
        try:
            self.app.browser.close()
        except Exception:  # noqa: BLE001
            pass
        self.browser.close()
        self.pw.stop()
        self.ui.stop()
        self.site.shutdown()
        cleanup(self.app)

    def test_open_read_type_click(self):
        p = self.page
        p.click("button[data-tab='live']")
        p.fill("#wb-url", f"http://127.0.0.1:{self.site.server_address[1]}/")
        p.click("#wb-go")
        p.wait_for_function("() => document.querySelector('#wb-status').textContent.includes('صفحة الاختبار')", timeout=60000)
        self.assertIn("أهلاً بك", p.inner_text("#wb-text"))
        rows = p.locator("#wb-els .toolbar")
        self.assertGreaterEqual(rows.count(), 2)
        p.locator("#wb-els input").first.fill("ونبا")
        p.locator("#wb-els .toolbar").first.locator("button").click()                  # type into the field
        p.wait_for_timeout(1500)
        p.locator("#wb-els .toolbar").nth(1).locator("button").click()                 # click the button
        p.wait_for_function("() => document.querySelector('#wb-status').textContent.length > 0", timeout=30000)
        p.click("#wb-read")
        p.wait_for_function("() => document.querySelector('#wb-text').textContent.includes('مرحباً ونبا')", timeout=30000)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
