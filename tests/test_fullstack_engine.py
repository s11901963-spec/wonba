"""The desktop engine builds full-stack apps too: a `wonba-fullstack` project is created with a working starter (accounts
and notes on SQLite), started with `node server.js`, and its test checks the API end to end on a copy of the data, so
the user's own first account stays the admin."""
import json, sqlite3, unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.dev import fullstack as fs


@unittest.skipIf(fs.node_exe() is None, "Node.js 22.5+ is not installed")
class FullStackEngineTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()

    def tearDown(self):
        try:
            self.app.projects.stop("notes-app")
        finally:
            cleanup(self.app)

    def test_create_start_and_check_a_full_stack_project(self):
        r = self.app.projects.create("notes-app", "wonba-fullstack", "ملاحظاتي")
        self.assertTrue(r.get("ok"), r)
        for need in ("server.js", "server/wonba-runtime.js", "wonba-api.js", "server/api.js", "server/schema.sql", "index.html", "README.md"):
            self.assertIn(need, r["files"])
        t = self.app.projects.test("notes-app", browser=False)
        self.assertTrue(t.get("ok"), json.dumps(t, ensure_ascii=False)[:3000])
        api = next(e for e in t["evidence"] if e["check"] == "api_end_to_end")
        self.assertTrue(api["ok"], api)
        self.assertIn("GET /api/notes (signed in) -> 200", api["passed"])
        self.assertIn("GET /api/notes (signed out) -> 401", api["passed"])
        # the check's account went to a copy: the user's database has no accounts yet
        db = Path(r["path"]) / "data" / "app.db"
        if db.is_file():
            with sqlite3.connect(db) as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
        # a server error in the app's code is found and reported with its line
        api_js = Path(r["path"]) / "server" / "api.js"
        api_js.write_text(api_js.read_text(encoding="utf-8").replace(
            '"GET /api/notes": {', '"GET /api/broken": async () => { throw new Error("broken on purpose"); },\n  "GET /api/notes": {'), encoding="utf-8")
        self.app.projects.stop("notes-app")
        t2 = self.app.projects.test("notes-app", browser=False)
        self.assertFalse(t2["ok"])
        api2 = next(e for e in t2["evidence"] if e["check"] == "api_end_to_end")
        self.assertTrue(any("/api/broken" in p and "500" in p for p in api2["problems"]), api2)
        self.assertTrue(any("broken on purpose" in line for line in api2["server_log_tail"]), api2)


if __name__ == "__main__":
    unittest.main()
