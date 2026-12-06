import threading
import time
import unittest

from helpers import make_app, cleanup
from wonba.exec.inproc import run_python


class InProcTests(unittest.TestCase):
    def test_output_and_codes(self):
        seen = []
        code, out = run_python("print('مرحبا', 6*7)\nimport sys; print('err', file=sys.stderr)", on_output=seen.append)
        self.assertEqual(code, 0)
        self.assertIn("مرحبا 42", out)
        self.assertIn("err", out)
        self.assertEqual("".join(seen), out)
        self.assertEqual(run_python("import sys; sys.exit(5)")[0], 5)
        c, o = run_python("1/0")
        self.assertEqual(c, 1)
        self.assertIn("ZeroDivisionError", o)

    def test_stop_and_timeout(self):
        ev = threading.Event()
        threading.Timer(0.5, ev.set).start()
        t0 = time.time()
        code, _ = run_python("while True:\n    x = 1", stop_event=ev)
        self.assertEqual(code, 130)
        self.assertLess(time.time() - t0, 5)
        code, _ = run_python("while True:\n    x = 1", timeout=0.5)
        self.assertEqual(code, 124)

    def test_other_threads_not_captured(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            print("outside")
        self.assertIn("outside", buf.getvalue())
        _, out = run_python("print('inside')")
        self.assertNotIn("outside", out)

    def test_terminal_inproc_backend_on_ios_profile(self):
        app = make_app(approve=True, modules=["terminal"])
        try:
            app.platform = "ios"
            app.caps.can_spawn = False
            r = app.terminal.run("print('from-ipad-profile')", shell="python")
            self.assertEqual((r["backend"], r["exit_code"]), ("inproc", 0))
            self.assertIn("from-ipad-profile", r["output"])
            self.assertEqual(app.terminal.run("ls")["status"], "failed_to_start")
            r = app.terminal.run("while True:\n    pass", shell="python", timeout=1)
            self.assertIn(r["status"], ("timeout",))
        finally:
            cleanup(app)


if __name__ == "__main__":
    unittest.main()
