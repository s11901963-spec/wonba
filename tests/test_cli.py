"""CLI smoke tests: run the real `python -m wonba` process."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wonba-cli-"))
        self.env = {**os.environ, "WONBA_ALLOW_ADMIN": "1", "PYTHONPATH": str(ROOT)}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wonba(self, *args, timeout=120):
        cmd = [sys.executable, "-m", "wonba", "--data-dir", str(self.tmp / "d"), "--workspace", str(self.tmp / "w"), *args]
        return subprocess.run(cmd, cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)

    def test_help_and_version(self):
        r = self.wonba("--version")
        self.assertEqual(r.returncode, 0)
        self.assertIn("WONBA", r.stdout)
        self.assertIn("serve", self.wonba().stdout)

    def test_config_offline_audit(self):
        self.assertEqual(self.wonba("config", "set", "llm.model", "qwen2.5:3b").returncode, 0)
        r = self.wonba("config", "get", "llm.model")
        self.assertEqual(json.loads(r.stdout), "qwen2.5:3b")
        self.wonba("config", "set", "llm.api_key", "secret-key-123")
        self.assertNotIn("secret-key-123", self.wonba("config", "get").stdout)
        self.assertTrue(json.loads(self.wonba("offline", "on").stdout)["offline"])
        self.assertTrue(json.loads(self.wonba("config", "get", "offline").stdout))
        r = self.wonba("audit", "verify")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
        self.assertIn("config_changed", self.wonba("audit", "tail", "-n", "50").stdout)

    def test_doctor_json(self):
        r = self.wonba("doctor", "--json", "--no-llm")
        rep = json.loads(r.stdout)
        names = {c["name"] for c in rep["checks"]}
        self.assertIn("audit_chain", names)
        self.assertIn("module:terminal", names)

    def test_undo_list(self):
        self.assertEqual(self.wonba("undo", "list").returncode, 0)

    def test_term_runs_real_command(self):
        r = self.wonba("term", "echo CLI_$((3*14))", "--json")
        if "module 'terminal' not available" in r.stdout:
            self.skipTest("terminal module not available")
        self.assertIn("CLI_42", r.stdout)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.wonba("term", "ls /definitely-missing-wonba-dir")      # read-only command, real non-zero exit
        self.assertNotEqual(r.returncode, 0)
        r = self.wonba("term", "python3 -c 'print(1)'")                  # needs approval; no TTY -> refused
        self.assertIn("approval", r.stdout)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
