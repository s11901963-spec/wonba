"""Real desktop control tests. On Linux they run on a real X server (Xvfb) with a real Chrome window."""
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.control.desktop import classify_foreground

PAGE = """<html><body style='margin:0;font-family:DejaVu Sans;background:#fff'>
<h1 style='font-size:48px;margin:30px'>مرحبا بالعالم WONBA</h1>
<button onclick='window.clicks=(window.clicks||0)+1' style='font-size:40px;margin:30px;padding:20px'>CLICK ME</button>
<input id=i placeholder='TYPE HERE' style='font-size:36px;margin:30px;width:700px'></body></html>"""


class DesktopTests(unittest.TestCase):
    xvfb = None

    @classmethod
    def setUpClass(cls):
        if sys.platform.startswith("linux"):
            if not shutil.which("Xvfb"):
                raise unittest.SkipTest("Xvfb not installed")
            if not os.environ.get("DISPLAY"):
                if not Path("/tmp/.X11-unix/X97").exists():
                    cls.xvfb = subprocess.Popen(["Xvfb", ":97", "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    for _ in range(50):
                        if Path("/tmp/.X11-unix/X97").exists():
                            break
                        time.sleep(0.1)
                os.environ["DISPLAY"] = ":97"
        cls.app = make_app(approve=True, modules=["desktop"])
        cls.d = cls.app.desktop

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.app)
        if cls.xvfb:
            cls.xvfb.terminate()
            os.environ.pop("DISPLAY", None)

    def test_classify_foreground(self):
        self.assertEqual(classify_foreground("powershell.exe", "Windows PowerShell"), "terminal")
        self.assertEqual(classify_foreground("chrome", "Sign in - Google Accounts"), "credential")
        self.assertEqual(classify_foreground("consent.exe", ""), "credential")
        self.assertEqual(classify_foreground("notepad.exe", "Untitled - Notepad"), "normal")

    def test_screenshot_real(self):
        shot = self.d.screenshot()
        self.assertTrue(Path(shot["path"]).is_file())
        self.assertGreater(shot["width"], 100)

    def test_ocr_arabic_english_image(self):
        if not shutil.which("tesseract") and os.name != "nt":
            self.skipTest("no OCR engine")
        from PIL import Image, ImageDraw, ImageFont
        font = next((f for f in ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"] if Path(f).exists()), None)
        if not font:
            self.skipTest("no font with Arabic glyphs")
        from PIL import features
        shaped = features.check("raqm")        # Arabic needs text shaping (libraqm); Windows Pillow wheels ship without it
        img = Image.new("RGB", (900, 220), "white")
        dr = ImageDraw.Draw(img)
        dr.text((30, 20), "WONBA local agent 2026", fill="black", font=ImageFont.truetype(font, 44))
        if shaped:
            dr.text((30, 110), "مرحبا بالعالم", fill="black", font=ImageFont.truetype(font, 54), direction="rtl", language="ar")
        path = self.app._tmp / "ocr.png"
        img.save(path)
        res = self.d.ocr(str(path))
        self.assertIn("WONBA", res["text"])
        if shaped:                               # Arabic typing + reading on Windows: the Notepad test
            self.assertTrue(self.d.find_text("مرحبا", image=str(path))["matches"], res["text"])

    def test_e2e_click_and_type_in_real_chrome(self):
        if not sys.platform.startswith("linux"):
            self.skipTest("Linux/Xvfb scenario")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright missing")
        chrome = shutil.which("google-chrome") or shutil.which("chromium")
        if not chrome or not shutil.which("tesseract"):
            self.skipTest("chrome/tesseract missing")
        ctx = ToolContext(self.app, task_id="desk")
        asked = []
        self.app.approvals.interactive = lambda r: (asked.append(r.categories) or True, "task")
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, headless=False, env=dict(os.environ),
                                  args=["--window-position=0,0", "--window-size=1280,800", "--kiosk", "--no-first-run"])
            try:
                pg = b.new_page(viewport={"width": 1280, "height": 800})
                pg.set_content(PAGE)
                time.sleep(1.5)
                out = self.app.executor.execute("mouse_click", {"text": "CLICK ME"}, ctx)   # OCR -> real mouse click
                self.assertTrue(out.ok, out.error)
                time.sleep(0.4)
                self.assertEqual(pg.evaluate("window.clicks"), 1)
                self.assertTrue(self.app.executor.execute("mouse_click", {"text": "TYPE HERE"}, ctx).ok)
                out = self.app.executor.execute("keyboard_type", {"text": "Hello مرحبا 123"}, ctx)
                self.assertTrue(out.ok, out.error)
                time.sleep(0.4)
                self.assertEqual(pg.input_value("#i"), "Hello مرحبا 123")
                self.assertEqual(asked, [["ui_control"]])                 # asked once, then granted for the task
                fg = self.d.foreground()
                self.assertIn("chrome", fg.get("process", "").lower())
                self.assertTrue(self.d.window_list()["count"] >= 1)
                found = self.d.find_text("مرحبا بالعالم")
                self.assertTrue(found["matches"])
                obs = self.app.executor.execute("screen_observe", {}, ctx).data
                self.assertIn("CLICK", obs["ocr_text"])
            finally:
                b.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows SendInput + UI Automation")
    def test_windows_notepad_unicode_and_uia(self):
        proc = subprocess.Popen(["notepad.exe"])
        try:
            time.sleep(2)
            self.d.window_focus(title="Notepad")
            self.d.type_text("WONBA مرحبا")
            tree = self.d.ui_tree(depth=6)
            self.assertGreater(tree["elements"], 0)
            from pywinauto import Desktop
            w = Desktop(backend="uia").window(title_re=".*Notepad.*")
            edit = w.child_window(control_type="Document") if w.child_window(control_type="Document").exists() else w.child_window(control_type="Edit")
            seen = []

            def doc_text():                          # Windows 11 Notepad: the text is in the Text/Value pattern, the name is "Text Editor"
                out = []
                for get in (lambda: edit.iface_text.DocumentRange.GetText(-1), edit.get_value, edit.window_text):
                    try:
                        out.append(str(get() or ""))
                    except Exception as e:  # noqa: BLE001
                        out.append(f"<{type(e).__name__}>")
                return out
            deadline = time.time() + 6
            while time.time() < deadline:
                seen = doc_text()
                if any("مرحبا" in s for s in seen):
                    break
                time.sleep(0.3)
            self.assertTrue(any("WONBA مرحبا" in s for s in seen), seen)
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)


if __name__ == "__main__":
    unittest.main()
