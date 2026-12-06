"""Real computer-control tests: windows, apps, processes, downloads, screen description.

Linux runs on a real X server (Xvfb) with a real X11 client (a small Xlib program that draws text and handles
WM_DELETE_WINDOW). Nothing is simulated: windows are listed, moved, minimized and closed through the real X protocol.
"""
import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.control.downloads import Downloader

LINUX = sys.platform.startswith("linux")

X_APP = r'''
import os, sys
from Xlib import X, Xatom, display
from PIL import Image, ImageDraw, ImageFont
title, text, ready, mode = sys.argv[1:5]
W, H = 560, 160
d = display.Display(); s = d.screen()
w = s.root.create_window(50, 60, W, H, 0, s.root_depth, X.InputOutput, X.CopyFromParent,
                         background_pixel=s.white_pixel, event_mask=X.ExposureMask | X.StructureNotifyMask)
w.set_wm_name(title)
w.change_property(d.intern_atom("_NET_WM_NAME"), d.intern_atom("UTF8_STRING"), 8, title.encode())
w.change_property(d.intern_atom("_NET_WM_PID"), Xatom.CARDINAL, 32, [os.getpid()])
DEL = d.intern_atom("WM_DELETE_WINDOW")
w.set_wm_protocols([DEL])
img = Image.new("RGB", (W, H), "white")
ImageDraw.Draw(img).text((20, 40), text, fill="black",
                         font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 48))
data = img.convert("RGBX").tobytes("raw", "BGRX")
gc = w.create_gc()
w.map()
while True:
    ev = d.next_event()
    if ev.type == X.Expose and ev.count == 0:
        for y0 in range(0, H, 40):                                  # X requests are limited to 256 KB
            w.put_image(gc, 0, y0, W, 40, X.ZPixmap, s.root_depth, 0, data[y0 * W * 4:(y0 + 40) * W * 4])
        d.flush()
        if not os.path.exists(ready):
            open(ready, "w").write("1")
    elif ev.type == X.ClientMessage and ev.data[1][0] == DEL and mode != "ignore":
        sys.exit(0)
'''

CHILD_BUSY = "import time\nx=bytearray(30*2**20)\nt=time.time()\nwhile time.time()-t<60:\n    sum(range(20000))\n"


def start_xvfb():
    """Private Xvfb on a display number chosen by the X server itself (other test runs may share this machine)."""
    if not LINUX or not shutil.which("Xvfb"):
        return None, None
    old = os.environ.get("DISPLAY")
    r, w = os.pipe()
    proc = subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
                            pass_fds=(w,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(w)
    num = b""
    deadline = time.time() + 15
    while not num.endswith(b"\n") and time.time() < deadline:
        chunk = os.read(r, 32)
        if not chunk:
            break
        num += chunk
    os.close(r)
    if not num.strip():
        proc.kill()
        raise unittest.SkipTest("Xvfb did not start")
    os.environ["DISPLAY"] = ":" + num.decode().strip()
    return proc, old


class Base(unittest.TestCase):
    modules = ["system", "desktop", "downloads"]

    def run_tool(self, _tool, **args):
        return self.app.executor.execute(_tool, args, self.ctx)

    def setUp(self):
        self.app = make_app(approve=True, modules=[m for m in self.modules if m != "downloads"])
        if "downloads" in self.modules:             # not in App.MODULES yet: plug it in exactly as App will
            self.app.downloads = Downloader(self.app)
            self.app.downloads.register_tools(self.app.tools)
        self.ctx = ToolContext(self.app, task_id="more")

    def tearDown(self):
        cleanup(self.app)


class XTests(Base):
    """Windows, apps and screen description on a real X server."""
    xvfb, old_display = None, None

    @classmethod
    def setUpClass(cls):
        if not LINUX or not shutil.which("Xvfb"):
            raise unittest.SkipTest("needs Linux + Xvfb")
        try:
            import Xlib  # noqa: F401
            import psutil  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("python-xlib/psutil missing")
        cls.xvfb, cls.old_display = start_xvfb()

    @classmethod
    def tearDownClass(cls):
        if cls.xvfb:
            cls.xvfb.terminate()
            cls.xvfb.wait(5)
        if cls.old_display is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = cls.old_display

    def setUp(self):
        super().setUp()
        self.script = self.app._tmp / "xapp.py"
        self.script.write_text(X_APP)
        self.asked = []
        self.app.approvals.interactive = self._approver
        self.allow = True
        self.pids = []

    def tearDown(self):
        import psutil
        for pid in self.pids:
            try:
                psutil.Process(pid).kill()
            except Exception:
                pass
        super().tearDown()

    def _approver(self, req):
        self.asked.append((req.tool, list(req.categories)))
        return self.allow, "once"

    def open_window(self, title, text="WONBA OCR 2026", mode="normal"):
        ready = self.app._tmp / f"ready-{title}"
        out = self.run_tool("app_open", name=sys.executable, args=[str(self.script), title, text, str(ready), mode], wait=8)
        self.assertTrue(out.ok, out.error)
        self.pids.append(out.data["pid"])
        for _ in range(60):
            if ready.exists():
                break
            time.sleep(0.1)
        self.assertTrue(ready.exists(), "X client never drew its window")
        return out

    def find(self, title):
        return next((w for w in self.app.desktop.window_list(100)["windows"] if w["title"] == title), None)

    def test_app_open_classification(self):
        t = self.app.tools.get("app_open")
        self.assertEqual(t.assess({"name": "notepad", "args": ["notes.txt"]}, self.ctx).categories, {"execute"})
        self.assertIn("system_change", t.assess({"name": "notepad", "args": ["-evil"]}, self.ctx).categories)
        self.assertIn("system_change", t.assess({"name": "python3", "args": ["x.py"]}, self.ctx).categories)
        self.assertIn("system_change", t.assess({"name": "bash"}, self.ctx).categories)
        out = self.run_tool("app_open", name="definitely-not-a-program-xyz")
        self.assertFalse(out.ok)
        self.assertIn("not found", out.error)

    def test_open_list_move_resize_minimize_maximize_close(self):
        out = self.open_window("WONBA Test Window")
        self.assertIn("system_change", self.asked[0][1])               # python is not a safe viewer
        d = out.data
        self.assertTrue(d["running"])
        self.assertEqual(d["exit_code"], None)
        self.assertEqual(d["windows"][0]["title"], "WONBA Test Window")
        self.assertEqual(d["windows"][0]["pid"], d["pid"])
        w = self.find("WONBA Test Window")
        self.assertEqual(w["process"].lower().startswith("python"), True)
        h = w["handle"]

        r = self.run_tool("window_manage", action="move", handle=h, x=300, y=200)
        self.assertTrue(r.ok, r.error)
        self.assertEqual(r.data["after"]["rect"][:2], [300, 200])
        self.assertNotEqual(r.data["before"]["rect"][:2], [300, 200])
        r = self.run_tool("window_manage", action="resize", title="WONBA Test", width=700, height=300)
        self.assertTrue(r.ok, r.error)
        self.assertEqual((r.data["after"]["width"], r.data["after"]["height"]), (700, 300))

        r = self.run_tool("window_manage", action="minimize", handle=h)
        self.assertTrue(r.ok, r.error)
        self.assertTrue(r.data["after"]["minimized"])
        self.assertEqual(self.find("WONBA Test Window")["state"], "minimized")
        r = self.run_tool("window_manage", action="restore", handle=h)
        self.assertTrue(r.ok, r.error)
        self.assertFalse(r.data["after"]["minimized"])
        self.assertEqual(self.find("WONBA Test Window")["state"], "normal")

        r = self.run_tool("window_manage", action="maximize", handle=h)
        self.assertTrue(r.ok, r.error)
        self.assertTrue(r.data["after"]["maximized"])
        self.assertEqual(r.data["after"]["rect"], [0, 0, 1280, 800])
        r = self.run_tool("window_manage", action="restore", handle=h)
        self.assertTrue(r.ok, r.error)
        self.assertEqual((r.data["after"]["width"], r.data["after"]["height"]), (700, 300))

        # destructive close: denial blocks it, the window and process stay
        self.allow = False
        r = self.run_tool("window_manage", action="close", handle=h)
        self.assertEqual(r.status, "denied")
        self.assertIn("destructive", self.asked[-1][1])
        self.assertIsNotNone(self.find("WONBA Test Window"))
        self.assertTrue(self.app.system._children[d["pid"]].poll() is None)
        # move needs only ui_control (not destructive)
        self.allow = True
        r = self.run_tool("window_manage", action="close", handle=h)
        self.assertTrue(r.ok, r.error)
        self.assertTrue(r.data["closed"])
        self.assertFalse(r.data["after"]["exists"])
        self.assertEqual(self.app.system._children[d["pid"]].wait(5), 0)   # the program really exited by itself
        self.assertIsNone(self.find("WONBA Test Window"))
        self.assertEqual(self.run_tool("window_manage", action="move", handle=h, x=1, y=1).status, "error")

    def test_window_actions_denied_do_not_move(self):
        self.open_window("WONBA Deny")
        h = self.find("WONBA Deny")["handle"]
        before = self.find("WONBA Deny")["rect"]
        self.allow = False
        r = self.run_tool("window_manage", action="move", handle=h, x=500, y=400)
        self.assertEqual(r.status, "denied")
        self.assertEqual(self.find("WONBA Deny")["rect"], before)

    def test_app_close_graceful_then_forced_needs_separate_approval(self):
        out = self.open_window("WONBA Stubborn", mode="ignore")
        pid = out.data["pid"]
        r = self.run_tool("app_close", pid=pid, timeout=1.5)
        self.assertFalse(r.ok)                                     # the program ignores WM_DELETE_WINDOW
        self.assertEqual(r.data["still_running"], [pid])
        self.assertIn("force=true", r.error)
        self.assertEqual(r.data["windows_closed"][0]["title"], "WONBA Stubborn")
        self.assertIn(("app_close", ["destructive"]), self.asked)

        # force requested but the second (separate) approval is denied -> still running
        self.asked.clear()
        self.app.approvals.interactive = lambda req: (self.asked.append(req.tool) or req.tool != "app_close_force", "once")
        r = self.run_tool("app_close", pid=pid, force=True, timeout=1.0)
        self.assertEqual(self.asked, ["app_close", "app_close_force"])
        self.assertFalse(r.ok)
        self.assertIn("not approved", r.error)
        import psutil
        self.assertTrue(psutil.pid_exists(pid))
        self.assertIsNotNone(self.find("WONBA Stubborn"))

        # approved -> killed, evidence includes the exit code
        self.app.approvals.interactive = lambda req: (True, "once")
        r = self.run_tool("app_close", pid=pid, force=True, timeout=1.0)
        self.assertTrue(r.ok, r.error)
        self.assertTrue(r.data["forced"])
        self.assertEqual(r.data["still_running"], [])
        self.assertIn(int(r.data["exit_codes"][pid]), (15, 9, 1) if os.name == "nt" else (-15, -9))  # SIGTERM, then SIGKILL

    def test_app_close_refuses_critical_and_self(self):
        r = self.run_tool("app_close", pid=os.getpid(), force=True)
        self.assertFalse(r.ok)
        self.assertIn("refused", r.error)
        r = self.run_tool("app_close", pid=1)
        self.assertFalse(r.ok)

    def test_screen_describe_returns_ocr_text_with_coordinates(self):
        if not shutil.which("tesseract"):
            self.skipTest("tesseract missing")
        self.open_window("WONBA Describe", text="WONBA OCR 2026")
        time.sleep(0.5)
        r = self.run_tool("screen_describe")
        self.assertTrue(r.ok, r.error)
        d = r.data
        self.assertTrue(Path(d["screenshot"]).is_file())
        self.assertIn("WONBA Describe", [w["title"] for w in d["windows"]])
        self.assertIn("WONBA Describe", d["description"])
        blocks = [b for b in d["text_blocks"] if "OCR" in b["text"] or "2026" in b["text"]]
        self.assertTrue(blocks, d["text_blocks"])
        x1, y1, x2, y2 = blocks[0]["box"]
        wx1, wy1, wx2, wy2 = self.find("WONBA Describe")["rect"]
        self.assertTrue(wx1 <= x1 < x2 <= wx2 + 5 and wy1 <= y1 < y2 <= wy2 + 5, (blocks[0], (wx1, wy1, wx2, wy2)))
        self.assertIn("WONBA", d["description"])
        self.assertLessEqual(len(d["description"]), 4000)


class ProcessTests(Base):
    modules = ["system"]

    def test_list_watch_kill_child_process(self):
        import psutil
        child = subprocess.Popen([sys.executable, "-c", CHILD_BUSY])
        try:
            time.sleep(0.4)
            r = self.run_tool("process_list", pid=child.pid)
            self.assertTrue(r.ok, r.error)
            row = r.data["processes"][0]
            self.assertEqual(row["pid"], child.pid)
            self.assertGreater(row["cpu"], 5)
            self.assertGreater(row["mem_mb"], 20)
            self.assertIn("mem_percent", r.data["system"])

            w = self.run_tool("process_watch", pid=child.pid, seconds=1.5, interval=0.3)
            self.assertTrue(w.ok, w.error)
            s = w.data["summary"]
            self.assertGreaterEqual(s["samples"], 3)
            self.assertGreater(s["cpu_max"], 5)
            self.assertGreater(s["mem_mb_min"], 20)
            self.assertFalse(w.data["ended"])
            self.assertEqual(w.data["targets"][0]["pid"], child.pid)
            self.assertFalse(self.run_tool("process_watch", pid=99999999).ok)

            asked = []
            self.app.approvals.interactive = lambda req: (asked.append(req.categories) or False, "once")
            r = self.run_tool("process_kill", pid=child.pid)
            self.assertEqual(r.status, "denied")
            self.assertIn("destructive", asked[0])
            self.assertTrue(psutil.pid_exists(child.pid) and child.poll() is None)

            self.app.approvals.interactive = lambda req: (True, "once")
            r = self.run_tool("process_kill", pid=child.pid)
            self.assertTrue(r.ok, r.error)
            self.assertEqual(r.data["killed"], [child.pid])
            self.assertFalse(r.data["exists_after"])
            self.assertEqual(r.data["exit_code"], 15 if os.name == "nt" else -15)
            child.wait(5)
            self.assertIn("python", r.data["target"]["name"].lower())
        finally:
            child.kill()
            child.wait()

    def test_watch_reports_exit(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.8)"])
        self.app.system._children[child.pid] = child
        w = self.run_tool("process_watch", pid=child.pid, seconds=5, interval=0.2)
        self.assertTrue(w.ok, w.error)
        self.assertTrue(w.data["ended"])
        self.assertEqual(w.data["exit_code"], 0)

    def test_refuses_self_parent_and_system(self):
        for pid in (os.getpid(), 1, os.getppid()):
            r = self.run_tool("process_kill", pid=pid)
            self.assertFalse(r.ok, pid)
            self.assertIn("refused", r.error)


class Handler(http.server.BaseHTTPRequestHandler):
    blobs = {}
    flaky_done = False

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        cls = type(self)
        if path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "file:///etc/passwd")
            self.end_headers()
            return
        if path == "/nolength":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            try:
                for _ in range(40):
                    self.wfile.write(b"x" * 100000)
            except OSError:
                pass
            return
        data = cls.blobs.get(path)
        if data is None:
            self.send_error(404)
            return
        ctype = "application/x-msdownload" if path.endswith(".exe") else "application/octet-stream"
        rng = self.headers.get("Range")
        start = 0
        if rng and rng.startswith("bytes="):
            start = int(rng[6:].split("-")[0])
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            self.send_response(200)
        body = data[start:]
        self.send_header("Content-Type", ctype)
        self.send_header("ETag", '"v1"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if path == "/flaky" and not rng:
            body = body[: len(body) // 2]                         # connection drops half-way
        try:
            self.wfile.write(body)
        except OSError:
            pass


class DownloadTests(Base):
    modules = ["downloads"]

    @classmethod
    def setUpClass(cls):
        os.urandom(1)
        Handler.blobs = {"/small.bin": os.urandom(300_000), "/flaky": os.urandom(2_000_000),
                         "/big.bin": os.urandom(3 * 2**20), "/tool.exe": b"MZ" + os.urandom(2000),
                         "/note.txt": b"hello"}
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_registration_and_policy(self):
        t = self.app.tools.get("download_file")
        self.assertTrue(t.network)
        a = t.assess({"url": self.base + "/small.bin", "dest": "d/x.bin"}, self.ctx)
        self.assertIn("download", a.categories)
        self.assertIn("network", a.categories)

    def test_download_sha256_content_type_and_events(self):
        events = []
        self.app.events.subscribe(events.append)
        data = Handler.blobs["/small.bin"]
        asked = []
        self.app.approvals.interactive = lambda req: (asked.append(req.categories) or True, "once")
        r = self.run_tool("download_file", url=self.base + "/small.bin", dest="dl/small.bin",
                          expected_sha256=hashlib.sha256(data).hexdigest())
        self.assertTrue(r.ok, r.error)
        self.assertIn("download", asked[0])
        d = r.data
        self.assertEqual(d["sha256"], hashlib.sha256(data).hexdigest())
        self.assertTrue(d["verified"])
        self.assertEqual(d["size"], len(data))
        self.assertEqual(Path(d["path"]).read_bytes(), data)
        self.assertEqual(d["content_type"], "application/octet-stream")
        self.assertFalse(d["executable"])
        self.assertFalse((Path(d["path"]).parent / "small.bin.part").exists())
        types = [e["type"] for e in events]
        self.assertIn("download_started", types)
        self.assertIn("download_finished", types)
        audit = (self.app.data_dir / "audit" / "audit.jsonl").read_text()
        self.assertIn("download_done", audit)

    def test_wrong_hash_deletes_file(self):
        r = self.run_tool("download_file", url=self.base + "/small.bin", dest="dl/bad.bin", expected_sha256="0" * 64)
        self.assertFalse(r.ok)
        self.assertIn("mismatch", r.error)
        self.assertEqual(r.data["sha256"], hashlib.sha256(Handler.blobs["/small.bin"]).hexdigest())
        self.assertFalse((self.app.workspace / "dl" / "bad.bin").exists())

    def test_size_cap_by_content_length_and_while_streaming(self):
        self.app.settings.set("downloads.max_mb", 1)
        r = self.run_tool("download_file", url=self.base + "/big.bin", dest="dl/big.bin")
        self.assertFalse(r.ok)
        self.assertIn("size cap", r.error)
        self.assertEqual(r.data["content_length"], 3 * 2**20)
        self.assertFalse((self.app.workspace / "dl" / "big.bin").exists())
        r = self.run_tool("download_file", url=self.base + "/nolength", dest="dl/stream.bin")      # no Content-Length
        self.assertFalse(r.ok)
        self.assertIn("while streaming", r.error)
        self.assertFalse((self.app.workspace / "dl" / "stream.bin").exists())
        self.assertEqual(list((self.app.workspace / "dl").glob("stream*")), [])
        self.app.settings.set("downloads.max_mb", 5)
        self.assertTrue(self.run_tool("download_file", url=self.base + "/big.bin", dest="dl/big.bin").ok)

    def test_resume_with_range(self):
        data = Handler.blobs["/flaky"]
        r = self.run_tool("download_file", url=self.base + "/flaky", dest="dl/flaky.bin")
        self.assertFalse(r.ok)
        self.assertIn("resume", r.error)
        self.assertTrue(r.data["resumable"])
        part = self.app.workspace / "dl" / "flaky.bin.part"
        self.assertEqual(part.stat().st_size, len(data) // 2)
        self.assertFalse((self.app.workspace / "dl" / "flaky.bin").exists())
        r = self.run_tool("download_file", url=self.base + "/flaky", dest="dl/flaky.bin",
                          expected_sha256=hashlib.sha256(data).hexdigest())
        self.assertTrue(r.ok, r.error)
        self.assertTrue(r.data["resumed"])
        self.assertEqual(r.data["resumed_from"], len(data) // 2)
        self.assertEqual(r.data["bytes_transferred"], len(data) - len(data) // 2)
        self.assertTrue(r.data["verified"])
        self.assertEqual(Path(r.data["path"]).read_bytes(), data)
        self.assertFalse(part.exists())

    def test_executable_flagged_not_run(self):
        r = self.run_tool("download_file", url=self.base + "/tool.exe", dest="dl/")
        self.assertTrue(r.ok, r.error)
        self.assertTrue(r.data["executable"])
        self.assertIn("extension", r.data["executable_reason"])
        self.assertTrue(r.data["path"].endswith("tool.exe"))
        self.assertIn("NOT run", r.data["warning"])
        r = self.run_tool("download_file", url=self.base + "/note.txt", dest="dl/note.txt")
        self.assertFalse(r.data["executable"])
        self.assertFalse(self.run_tool("download_file", url=self.base + "/note.txt", dest="dl/note.txt").ok)   # exists
        self.assertTrue(self.run_tool("download_file", url=self.base + "/note.txt", dest="dl/note.txt", overwrite=True).ok)

    def test_scheme_redirect_and_http_errors(self):
        for url in ("file:///etc/passwd", "ftp://example.com/x", "http://user:pw@127.0.0.1/x"):
            r = self.run_tool("download_file", url=url, dest="dl/x")
            self.assertFalse(r.ok, url)
        r = self.run_tool("download_file", url=self.base + "/redirect", dest="dl/r")
        self.assertFalse(r.ok)
        r = self.run_tool("download_file", url=self.base + "/missing", dest="dl/m")
        self.assertFalse(r.ok)
        self.assertIn("404", r.error)

    def test_denied_and_offline(self):
        self.app.approvals.interactive = lambda req: (False, "once")
        r = self.run_tool("download_file", url=self.base + "/small.bin", dest="dl/denied.bin")
        self.assertEqual(r.status, "denied")
        self.assertFalse((self.app.workspace / "dl" / "denied.bin").exists())
        off = make_app(approve=True, modules=[], offline=True)
        Downloader(off).register_tools(off.tools)
        try:
            r = off.executor.execute("download_file", {"url": self.base + "/small.bin", "dest": "x.bin"}, ToolContext(off))
            self.assertEqual(r.status, "blocked")
            self.assertIn("offline", r.error)
            self.assertFalse((off.workspace / "x.bin").exists())
            self.assertNotIn("download_file", [t.name for t in off.tools.list(offline=True)])
        finally:
            cleanup(off)


@unittest.skipUnless(sys.platform == "win32", "Windows APIs (Notepad, user32)")
class WindowsOnly(Base):
    def test_notepad_open_manage_close(self):
        out = self.run_tool("app_open", name="notepad", wait=6)
        self.assertTrue(out.ok, out.error)
        self.assertEqual(out.risk["categories"], ["execute"])           # known safe viewer
        h = out.data["windows"][0]["handle"]
        r = self.run_tool("window_manage", action="minimize", handle=h)
        self.assertTrue(r.data["after"]["minimized"])
        r = self.run_tool("window_manage", action="restore", handle=h)
        self.assertFalse(r.data["after"]["minimized"])
        r = self.run_tool("window_manage", action="resize", handle=h, width=640, height=480)
        self.assertEqual(r.data["after"]["width"], 640)
        self.assertTrue(self.run_tool("app_close", pid=out.data["pid"], force=True).ok)
        d = self.run_tool("screen_describe")
        self.assertTrue(d.ok, d.error)
        self.assertIn("ui_elements", d.data)


if __name__ == "__main__":
    unittest.main()
