"""The site is an installable app: manifest, icons and a service worker that registers in a real Chrome."""
import functools, http.server, json, os, shutil, threading, unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None


class ManifestTests(unittest.TestCase):
    def test_manifest_icons_exist(self):
        m = json.loads((SITE / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(m["display"], "standalone")
        sizes = {i["sizes"] for i in m["icons"]}
        self.assertTrue({"192x192", "512x512"} <= sizes)
        self.assertTrue(any(i.get("purpose") == "maskable" for i in m["icons"]))
        for i in m["icons"]:
            self.assertTrue((SITE / i["src"]).is_file(), i["src"])
        self.assertNotIn("claude", json.dumps(m).lower())
        app = (SITE / "app.html").read_text(encoding="utf-8")
        self.assertIn('rel="manifest"', app)
        self.assertIn("sw.js", app)

    def test_sw_never_caches_api(self):
        sw = (SITE / "sw.js").read_text(encoding="utf-8")
        self.assertIn('"/api/"', sw)


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class ServiceWorkerTests(unittest.TestCase):
    def test_registers_and_serves_offline(self):
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
        h.log_message = lambda *a, **k: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
                ctx = b.new_context()
                pg = ctx.new_page()
                pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/app.html", wait_until="domcontentloaded")
                pg.wait_for_function("() => navigator.serviceWorker.getRegistration().then(r => !!(r && r.active))", timeout=20000)
                pg.reload(wait_until="load")                      # now the worker controls the page
                pg.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=20000)
                pg.wait_for_timeout(1500)
                ctx.set_offline(True)
                pg.reload(wait_until="domcontentloaded")
                self.assertIn("WONBA", pg.title())
                b.close()
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
