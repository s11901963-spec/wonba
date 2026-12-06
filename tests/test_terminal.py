import os
import sys
import time
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.exec.terminal import clean_output

POSIX = os.name != "nt"


def wait_for(fn, timeout=10.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=["terminal"])
        self.t = self.app.terminal
        self.assertIsNotNone(self.t, self.app.module_errors)

    def tearDown(self):
        cleanup(self.app)

    def test_exit_codes_and_output(self):
        r = self.t.run("echo hello-wonba; exit 3" if POSIX else "Write-Output hello-wonba; exit 3")
        self.assertEqual((r["status"], r["exit_code"], r["ok"]), ("exited", 3, False))
        self.assertIn("hello-wonba", r["output"])
        self.assertTrue(self.t.run("true" if POSIX else "exit 0")["ok"])
        self.assertEqual(self.t.run("exit 1")["exit_code"], 1)

    @unittest.skipUnless(POSIX, "posix shell syntax")
    def test_streaming_order_offsets_and_log(self):
        seq0 = self.app.events.last_seq
        r = self.t.run("for i in 1 2 3; do echo line$i; sleep 0.4; done", background=True)
        sid = r["session_id"]
        self.assertEqual(r["status"], "running")
        res = self.t.wait(sid, 15)
        self.assertEqual(res["exit_code"], 0)
        time.sleep(0.1)
        evs = [e for e in self.app.events.since(seq0) if e.get("session_id") == sid]
        types = [e["type"] for e in evs]
        self.assertEqual(types[0], "term_start")
        self.assertEqual(types[-1], "term_exit")
        outs = [e for e in evs if e["type"] == "term_output"]
        self.assertGreaterEqual(len(outs), 2, "output must arrive incrementally, not all at the end")
        expect = 0
        for e in outs:                                  # contiguous offsets, no gaps / duplicates
            self.assertEqual(e["offset"], expect)
            expect += len(e["data"])
        streamed = "".join(e["data"] for e in outs)
        self.assertEqual(clean_output(streamed).split(), ["line1", "line2", "line3"])
        self.assertEqual(Path(res["output_path"]).read_bytes().decode("utf-8"), streamed)
        self.assertLess(outs[0]["ts"], outs[-1]["ts"] - 0.3)   # first line shown well before the end

    def test_timeout_kills(self):
        t0 = time.time()
        r = self.t.run("sleep 30" if POSIX else "Start-Sleep 30", timeout=1)
        self.assertEqual(r["status"], "timeout")
        self.assertLess(time.time() - t0, 10)

    @unittest.skipUnless(POSIX, "process groups")
    def test_emergency_stop_kills_process_tree(self):
        import psutil
        r = self.t.run("sleep 60 & sleep 60 & wait", background=True)
        root = psutil.Process(r["pid"])
        kids = wait_for(lambda: root.children(recursive=True) if len(root.children(recursive=True)) >= 2 else None)
        self.assertTrue(kids)
        self.app.stop.trigger("test")
        res = self.t.wait(r["session_id"], 10)
        self.assertEqual(res["status"], "killed")
        self.assertTrue(wait_for(lambda: all(not k.is_running() or k.status() == "zombie" for k in kids), 5))
        self.assertEqual(self.t.run("echo x")["status"], "stopped")      # nothing new runs while stopped
        self.app.stop.reset()
        self.assertTrue(self.t.run("echo x")["ok"])

    @unittest.skipUnless(POSIX, "bash")
    def test_interactive_shell_real_io(self):
        sh = self.t.open_shell("bash")
        sid = sh["session_id"]
        self.t.write(sid, "echo WONBA_$((40+2))\n")
        self.assertTrue(wait_for(lambda: "WONBA_42" in self.t.read(sid)["data"]), self.t.read(sid)["data"][-500:])
        self.assertTrue(self.t.resize(sid, 100, 30)["ok"])
        self.t.write(sid, "exit 7\n")
        res = self.t.wait(sid, 10)
        self.assertEqual((res["status"], res["exit_code"]), ("exited", 7))
        self.assertTrue(any(r["type"] == "terminal_input" and "WONBA_" in r.get("line", "") for r in self.app.audit.tail(50)))

    def test_arabic_utf8_roundtrip(self):
        txt = "مرحبا يا ونبا ✓"
        r = self.t.run(f"print({txt!r})", shell="python")
        self.assertEqual(r["exit_code"], 0, r)
        self.assertIn(txt, r["output"])
        if POSIX:
            self.assertIn(txt, self.t.run(f"echo '{txt}'")["output"])

    def test_history_and_audit(self):
        r = self.t.run("echo persisted")
        rows = self.t.history(5)
        row = next(x for x in rows if x["id"] == r["command_id"])
        self.assertEqual((row["exit_code"], row["status"]), (0, "exited"))
        self.assertIn("persisted", Path(row["output_path"]).read_text(encoding="utf-8"))
        types = [a["type"] for a in self.app.audit.tail(20)]
        self.assertIn("command_start", types)
        self.assertIn("command_exit", types)

    def test_kill_api(self):
        r = self.t.run("sleep 30" if POSIX else "Start-Sleep 30", background=True)
        k = self.t.kill(r["session_id"], "test")
        self.assertEqual(k["status"], "killed")
        self.assertTrue(k["ok"])

    def test_python_shell_and_pipes_fallback(self):
        self.assertIn("42", self.t.run("print(6*7)", shell="python")["output"])
        self.app.caps.pty = "none"
        r = self.t.run("echo via-pipes" if POSIX else "Write-Output via-pipes")
        self.assertIn("via-pipes", r["output"])
        if POSIX:
            self.assertEqual(r["backend"], "pipes")

    def test_failed_start_and_bad_cwd(self):
        self.assertEqual(self.t.run("echo x", cwd="/definitely/not/here")["status"], "invalid")
        self.assertEqual(self.t.run("echo x", shell="nope")["status"], "failed_to_start")
        self.assertEqual(self.t.run("   ")["status"], "invalid")

    def test_clean_output(self):
        self.assertEqual(clean_output("\x1b[32mok\x1b[0m\r\n10%\r50%\r100%\ndone"), "ok\n100%\ndone")


class GatingTests(unittest.TestCase):
    def test_denied_command_never_runs(self):
        app = make_app(approve=False, modules=["terminal"])
        try:
            marker = Path(app.workspace) / "marker.txt"
            ctx = ToolContext(app, task_id="t1")
            code = f"import pathlib; pathlib.Path({str(marker)!r}).write_text('x')"
            out = app.executor.execute("run_command", {"command": f'"{sys.executable}" -c "{code}"'}, ctx)
            self.assertEqual(out.status, "denied")
            time.sleep(0.3)
            self.assertFalse(marker.exists())
            self.assertEqual(app.terminal.history(5), [])
            r = app.terminal.run(f'"{sys.executable}" -c "{code}"')          # internal callers are gated too
            self.assertEqual(r["status"], "denied")
            self.assertFalse(marker.exists())
            ok = app.executor.execute("run_command", {"command": "echo read-only" if POSIX else "Get-Date"}, ctx)
            self.assertEqual(ok.status, "ok")                                  # read-only => auto
            self.assertIn("write_outside", app.terminal.assess_command("touch x", "bash", "/tmp").categories)
            blocked = app.executor.execute("run_command", {"command": "cat ~/.ssh/id_rsa"}, ctx)
            self.assertEqual(blocked.status, "blocked")
        finally:
            cleanup(app)

    def test_tools_registered_and_code_run(self):
        app = make_app(approve=True, modules=["terminal"])
        try:
            for name in ("run_command", "terminal_read", "terminal_stop", "terminal_list", "code_run"):
                self.assertIsNotNone(app.tools.get(name), name)
            ctx = ToolContext(app, task_id="t2")
            os.environ["WONBA_TEST_API_KEY"] = "sk-test-" + "x" * 30
            os.environ["WONBA_TEST_PLAIN"] = "visible"
            try:
                out = app.executor.execute("code_run", {"language": "python", "code":
                                           "import os;print(os.environ.get('WONBA_TEST_API_KEY'), os.environ.get('WONBA_TEST_PLAIN'))"}, ctx)
            finally:
                os.environ.pop("WONBA_TEST_API_KEY"); os.environ.pop("WONBA_TEST_PLAIN")
            self.assertEqual(out.status, "ok", out.error)
            self.assertIn("None visible", out.data["output"])
            if POSIX:
                out = app.executor.execute("code_run", {"language": "node", "code": "console.log(21*2)"}, ctx)
                self.assertIn("42", out.data["output"])
                bg = app.executor.execute("run_command", {"command": "sleep 20", "background": True}, ctx)
                sid = bg.data["session_id"]
                self.assertTrue(any(s["session_id"] == sid for s in app.executor.execute("terminal_list", {}, ctx).data["sessions"]))
                self.assertEqual(app.executor.execute("terminal_stop", {"session_id": sid}, ctx).data["status"], "killed")
        finally:
            cleanup(app)


if __name__ == "__main__":
    unittest.main()
