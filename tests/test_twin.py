import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext


class TwinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = make_app(approve=True, modules=["system", "twin"])
        cls.ctx = ToolContext(cls.app, task_id="tt")

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.app)

    def run_tool(self, name, **args):
        return self.app.executor.execute(name, args, self.ctx)

    def test_inventory(self):
        import psutil
        inv = self.run_tool("system_inventory").data
        self.assertEqual(inv["cpu"]["logical"], psutil.cpu_count())
        self.assertAlmostEqual(inv["memory"]["total_gb"], round(psutil.virtual_memory().total / 2**30, 2), places=1)
        self.assertTrue(inv["disks"])
        self.assertEqual(inv["path_tools"].get("git"), shutil.which("git"))

    def test_snapshot_diff_sees_new_process(self):
        a = self.run_tool("twin_snapshot", note="before").data["id"]
        p = subprocess.Popen(["sleep", "30"] if os.name != "nt" else ["ping", "-n", "30", "127.0.0.1"])
        try:
            b = self.run_tool("twin_snapshot", note="after").data["id"]
            d = self.run_tool("twin_diff", a=a, b=b).data
            self.assertIn("sleep" if os.name != "nt" else "PING.EXE", d["processes_started"])
            self.assertEqual((d["from"], d["to"]), (a, b))
        finally:
            p.kill()

    def test_path_impact_exact(self):
        d = Path(tempfile.mkdtemp())
        tool = d / ("wonbatool.cmd" if os.name == "nt" else "wonbatool")
        tool.write_text("@echo ok" if os.name == "nt" else "#!/bin/sh\necho ok\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        res = self.run_tool("predict_impact", action={"type": "modify_path_env", "add": [str(d)]}).data
        self.assertIn("wonbatool", res["gained"])
        self.assertEqual(res["changes"]["wonbatool"]["after"], shutil.which("wonbatool", path=str(d)))
        git_dir = str(Path(shutil.which("git")).parent)
        res = self.run_tool("predict_impact", action={"type": "modify_path_env", "remove": [git_dir]}).data
        expected_after = shutil.which("git", path=os.pathsep.join(
            e for e in os.environ["PATH"].split(os.pathsep) if os.path.normpath(e) != os.path.normpath(git_dir)))
        self.assertEqual(res["changes"].get("git", {}).get("after", shutil.which("git")), expected_after)
        if expected_after is None:
            self.assertIn("git", res["lost"])
        shutil.rmtree(d)

    def test_delete_impact_git_and_counts(self):
        repo = Path(self.app.workspace) / "repo"
        (repo / "src").mkdir(parents=True)
        for i in range(3):
            (repo / "src" / f"f{i}.txt").write_text("x" * 10)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        res = self.run_tool("predict_impact", action={"type": "delete_path", "path": str(repo)}).data
        self.assertEqual(res["files"] - sum(1 for _ in (repo / ".git").rglob("*") if _.is_file()), 3)
        self.assertEqual(res["git"]["uncommitted_changes"], 1)          # untracked src/
        self.assertEqual(res["risk"], "high")
        self.assertTrue(res["reversible"])

    def test_kill_impact_children(self):
        code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); time.sleep(60)"
        p = subprocess.Popen([sys.executable, "-c", code])
        time.sleep(1.0)
        try:
            res = self.run_tool("predict_impact", action={"type": "kill_process", "pid": p.pid}).data
            self.assertEqual(len(res["processes"][0]["children"]), 1)
            self.assertEqual(res["risk"], "medium")
            crit = self.run_tool("predict_impact", action={"type": "kill_process", "pid": os.getpid()}).data
            self.assertEqual(crit["risk"], "critical")
        finally:
            import psutil
            for c in psutil.Process(p.pid).children(recursive=True):
                c.kill()
            p.kill()

    def test_command_and_health(self):
        res = self.run_tool("predict_impact", action={"type": "run_command", "command": "Remove-Item -Recurse C:\\Windows"}).data
        self.assertEqual(res["risk"], "critical")
        h = self.run_tool("health_check").data
        self.assertIn(h["status"], ("ok", "warning", "critical"))
        self.assertIsInstance(h["findings"], list)

    def test_install_impact(self):
        res = self.run_tool("predict_impact", action={"type": "install_app", "name": "git", "size_mb": 10}).data
        self.assertTrue(res["already"])
        self.assertEqual(res["risk"], "low")


if __name__ == "__main__":
    unittest.main()
