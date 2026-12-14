"""The WONBA server (server/, a Cloudflare Worker) run locally by wrangler with its real database: accounts, limits that
hold across every copy of the Worker, the second address, published pages, owner routes (server/test/worker.test.mjs).
Needs the server's own packages (cd server && npm ci); skipped where they are not installed."""
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "server"
WRANGLER = SERVER / "node_modules" / ".bin" / "wrangler"


@unittest.skipIf(sys.platform == "win32", "the server's tests run on Linux and macOS")
@unittest.skipUnless(WRANGLER.exists() and shutil.which("node"), "server packages not installed (cd server && npm ci)")
class ServerWorkerTests(unittest.TestCase):
    def test_server_routes_on_a_local_worker(self):
        env = {**os.environ, "WRANGLER_SEND_METRICS": "false", "NO_UPDATE_NOTIFIER": "1", "CI": "1"}
        r = subprocess.run(["node", "--test", "--test-timeout=240000", "test/worker.test.mjs"], cwd=SERVER, env=env,
                           capture_output=True, text=True, timeout=600)
        tail = (r.stdout + r.stderr)[-6000:]
        self.assertEqual(r.returncode, 0, tail)
        self.assertIn("# fail 0", r.stdout, tail)


if __name__ == "__main__":
    unittest.main()
