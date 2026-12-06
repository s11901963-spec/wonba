"""Real browser test: Chrome (headless) drives the WONBA UI; the terminal must show real process output."""
import os
import shutil
import unittest

from helpers import make_app, cleanup
from wonba.ui.server import UIServer

CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class BrowserUITests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True)
        self.app.approvals.interactive = None
        self.ui = UIServer(self.app, "127.0.0.1", 0).start()
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        self.page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.ui.url)
        self.page.wait_for_selector("body[data-ready='1']", timeout=15000)

    def tearDown(self):
        self.browser.close()
        self.pw.stop()
        self.ui.stop()
        cleanup(self.app)

    def term_text(self):
        return self.page.evaluate("() => { const p = document.querySelector('.term-pane.active .xterm-rows'); return p ? p.textContent : ''; }")

    def test_terminal_shows_real_output_approval_and_stop(self):
        if self.app.terminal is None:
            self.skipTest("terminal module not available")
        p = self.page
        self.assertEqual(p.locator("#conn").inner_text(), "متصل")
        p.click("button[data-tab=terminal]")
        p.fill("#run-cmd", "echo UI_$((7*6))")
        p.click("#run-btn")
        p.wait_for_function("() => { const x = document.querySelector('.term-pane.active .xterm-rows'); return x && x.textContent.includes('UI_42'); }", timeout=20000)
        self.assertIn("echo UI_$((7*6))", p.locator("#term-info").inner_text())   # header is metadata, separate from output
        # a command that needs approval: the card must appear and our click must release it
        p.fill("#run-cmd", "python3 -c \"print('PY_' + str(6*7))\"")
        p.click("#run-btn")
        p.wait_for_selector("#approvals .appr", timeout=15000)
        self.assertIn("execute", p.locator("#approvals").inner_text())
        p.click("#approvals .appr button.yes")
        p.wait_for_function("() => { const x = document.querySelector('.term-pane.active .xterm-rows'); return x && x.textContent.includes('PY_42'); }", timeout=20000)
        p.wait_for_selector("#approvals", state="hidden", timeout=5000)
        # emergency stop button
        p.click("#btn-stop")
        p.wait_for_selector("#stopped-badge:not(.hidden)", timeout=5000)
        self.assertTrue(self.app.stop.stopped)
        p.click("#btn-resume")
        p.wait_for_selector("#stopped-badge", state="hidden", timeout=5000)
        self.assertFalse(self.app.stop.stopped)
        self.assertEqual(self.errors, [])

    def test_tabs_load_real_data(self):
        p = self.page
        (self.app.workspace / "notes.txt").write_text("ملاحظة حقيقية", encoding="utf-8")
        p.click("button[data-tab=files]")
        p.wait_for_selector("#files-list li", timeout=10000)
        p.click("#files-list li:has-text('notes.txt')")
        p.wait_for_function("() => document.querySelector('#file-view').textContent.includes('ملاحظة حقيقية')", timeout=10000)
        p.click("button[data-tab=log]")
        p.click("#audit-verify")
        p.wait_for_function("() => document.querySelector('#verify-result').textContent.includes('✓')", timeout=10000)
        p.click("button[data-tab=settings]")
        p.click("#cfg-offline")
        p.wait_for_selector("#offline-badge:not(.hidden)", timeout=10000)
        self.assertTrue(self.app.offline)
        p.click("#btn-doctor")
        p.wait_for_function("() => document.querySelector('#sys-out').textContent.includes('checks')", timeout=20000)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
