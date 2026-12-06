"""Pictures in the chat: WONBA shows real pictures (image files, a built site drawn by Chrome/Edge, its browser,
the screen) and the desktop UI serves them from memory; the model only gets an id and a size."""
import io
import json
import shutil
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402
from wonba.agent.tools import ToolContext  # noqa: E402
from wonba.control import pictures as pic  # noqa: E402
from wonba.dev.file_operator import browser_executable  # noqa: E402


def png_bytes(w=64, h=40, color=(30, 120, 255)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class PictureTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.app = make_app(approve=lambda req: (self.asked.append(req) or True, "once"))
        self.ctx = ToolContext(self.app, task_id="pic")
        self.ws = Path(self.app.workspace)
        self.ws.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        cleanup(self.app)

    def show(self, **args):
        return self.app.executor.execute("show_image", args, self.ctx)

    def test_image_file_is_shown_and_kept_in_memory(self):
        (self.ws / "logo.png").write_bytes(png_bytes())
        r = self.show(source="file", path="logo.png", caption="الشعار")
        self.assertTrue(r.ok, r.error)
        self.assertEqual((r.data["width"], r.data["height"]), (64, 40))
        evs = [e for e in self.app.events.since(0) if e["type"] == "chat_image"]
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["caption"], "الشعار")
        self.assertEqual(evs[0]["task_id"], "pic")
        data, mime = self.app.pictures.get(r.data["picture_id"])
        self.assertEqual(mime, "image/png")
        self.assertEqual(data, (self.ws / "logo.png").read_bytes())
        self.assertNotIn("data", json.dumps(r.data))          # the model never gets the picture itself
        self.assertEqual(self.asked, [])                      # a picture inside the workspace needs no question

    def test_bad_requests_fail_clearly(self):
        (self.ws / "notes.txt").write_text("hi", encoding="utf-8")
        for args, word in [({"source": "camera"}, "must be one of"), ({"source": "file"}, "needs a path"),
                           ({"source": "file", "path": "missing.png"}, "not found"),
                           ({"source": "file", "path": "notes.txt"}, "not a picture"),
                           ({"source": "browser"}, "no page open")]:
            r = self.show(**args)
            self.assertFalse(r.ok, args)
            self.assertIn(word, r.error)

    def test_only_the_newest_pictures_are_kept(self):
        first = self.app.pictures.add(png_bytes(), "image/png", "1")
        for i in range(pic.KEEP):
            self.app.pictures.add(png_bytes(), "image/png", str(i))
        self.assertIsNone(self.app.pictures.get(first["id"]))
        self.assertEqual(len(self.app.pictures.list()), pic.KEEP)

    def test_file_outside_the_workspace_asks_like_reading_it(self):
        out = Path(tempfile.mkdtemp(prefix="wonba-user-pics-"))
        try:
            (out / "photo.png").write_bytes(png_bytes())
            r = self.show(source="file", path=str(out / "photo.png"))
            self.assertTrue(r.ok, r.error)
        finally:
            shutil.rmtree(out, ignore_errors=True)
        # the same rule as reading that file: the policy for reading outside the workspace decides
        a = self.app.files.assess(str(out / "photo.png"), "read")
        self.assertTrue(a.categories)

    @unittest.skipUnless(browser_executable(), "needs Chrome or Edge")
    def test_built_site_is_drawn_by_the_real_browser(self):
        site = self.ws / "mysite"
        site.mkdir()
        (site / "index.html").write_text(
            '<!doctype html><html lang="ar" dir="rtl"><body style="margin:0;background:#1d4ed8">'
            '<h1 style="color:#fff;font:48px sans-serif;padding:40px">مطعم الريف</h1></body></html>', encoding="utf-8")
        r = self.show(source="html", path="mysite", caption="الموقع بعد البناء", width=900, height=500)
        self.assertTrue(r.ok, r.error)
        self.assertEqual((r.data["width"], r.data["height"]), (900, 500))
        data, mime = self.app.pictures.get(r.data["picture_id"])
        self.assertEqual(mime, "image/jpeg")
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            px = im.convert("RGB").getpixel((5, 495))
        self.assertTrue(px[2] > 150 and px[0] < 80, px)      # the page's real blue background

    def test_desktop_ui_serves_the_picture_with_the_token_only(self):
        from wonba.ui.server import UIServer
        srv = UIServer(self.app, "127.0.0.1", 0).start()
        try:
            (self.ws / "a.png").write_bytes(png_bytes())
            pid = self.show(source="file", path="a.png").data["picture_id"]
            base = f"http://127.0.0.1:{srv.port}"
            req = urllib.request.Request(f"{base}/api/pictures/{pid}", headers={"X-WONBA-Token": srv.token})
            with urllib.request.urlopen(req, timeout=10) as resp:
                self.assertEqual(resp.headers["Content-Type"], "image/png")
                self.assertEqual(resp.read(), (self.ws / "a.png").read_bytes())
            with self.assertRaises(urllib.error.HTTPError) as no_token:
                urllib.request.urlopen(f"{base}/api/pictures/{pid}", timeout=10)
            self.assertIn(no_token.exception.code, (401, 403))
            req = urllib.request.Request(f"{base}/api/pictures", headers={"X-WONBA-Token": srv.token})
            listed = json.loads(urllib.request.urlopen(req, timeout=10).read())
            self.assertEqual([p["id"] for p in listed["pictures"]], [pid])
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
