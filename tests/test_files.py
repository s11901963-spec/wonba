import os
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext


class FileTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=["files"])
        self.ctx = ToolContext(self.app, task_id="tf")
        self.ws = Path(self.app.workspace)
        self.events = []
        self.app.events.subscribe(lambda e: self.events.append(e))

    def tearDown(self):
        cleanup(self.app)

    def run_tool(self, name, **args):
        return self.app.executor.execute(name, args, self.ctx)

    def test_write_read_undo(self):
        out = self.run_tool("fs_write", path="site/index.html", content="<h1>مرحبا</h1>")
        self.assertTrue(out.ok, out.error)
        self.assertEqual(out.approval, "auto")                        # workspace writes are auto-approved
        p = self.ws / "site/index.html"
        self.assertEqual(p.read_text(encoding="utf-8"), "<h1>مرحبا</h1>")
        self.assertIn("مرحبا", self.run_tool("fs_read", path="site/index.html").data["content"])
        self.assertTrue(any(e["type"] == "file_changed" and e["action"] == "created" for e in self.events))
        self.run_tool("fs_write", path="site/index.html", content="v2")
        self.app.undo.undo_last(1)
        self.assertEqual(p.read_text(encoding="utf-8"), "<h1>مرحبا</h1>")

    def test_edit_blocks_and_pairs(self):
        self.run_tool("fs_write", path="a.py", content="def f():\n    return 1\n\nprint(f())\n")
        blocks = "<<<<<<< SEARCH\n    return 1\n=======\n    return 2\n>>>>>>> REPLACE"
        self.assertTrue(self.run_tool("fs_edit", path="a.py", blocks=blocks).ok)
        self.assertTrue(self.run_tool("fs_edit", path="a.py", edits=[{"search": "print(f())", "replace": "print(f() * 10)"}]).ok)
        self.assertEqual((self.ws / "a.py").read_text(), "def f():\n    return 2\n\nprint(f() * 10)\n")
        bad = self.run_tool("fs_edit", path="a.py", edits=[{"search": "not here", "replace": "x"}])
        self.assertFalse(bad.ok)
        self.assertIn("not found", bad.error)

    def test_delete_quarantine_and_denial(self):
        self.run_tool("fs_write", path="d/keep.txt", content="data")
        self.app.approvals.interactive = lambda r: (False, "once")
        out = self.run_tool("fs_delete", path="d/keep.txt")
        self.assertEqual(out.status, "denied")
        self.assertTrue((self.ws / "d/keep.txt").exists())
        self.app.approvals.interactive = lambda r: (True, "once")
        out = self.run_tool("fs_delete", path="d")
        self.assertTrue(out.ok, out.error)
        self.assertEqual(out.approval, "user")                         # delete always asks
        self.assertFalse((self.ws / "d").exists())
        self.assertTrue(self.app.undo.undo(out.data["undo_id"])["ok"])
        self.assertEqual((self.ws / "d/keep.txt").read_text(), "data")

    def test_move_copy_mkdir_undo(self):
        self.run_tool("fs_write", path="x/a.txt", content="A")
        self.assertTrue(self.run_tool("fs_copy", src="x", dst="y").ok)
        self.assertTrue((self.ws / "y/a.txt").exists())
        mv = self.run_tool("fs_move", src="x/a.txt", dst="z.txt")
        self.assertTrue(mv.ok)
        self.assertTrue(self.app.undo.undo(mv.data["undo_id"])["ok"])
        self.assertTrue((self.ws / "x/a.txt").exists())
        self.assertTrue(self.run_tool("fs_mkdir", path="deep/er/est").ok)
        rows = [r for r in self.app.undo.list(50) if r["kind"] == "dir_create" and r["data"]["path"].endswith("deep")]
        self.assertTrue(self.app.undo.undo(rows[0]["id"], force=True)["ok"])
        self.assertFalse((self.ws / "deep").exists())

    def test_blocks(self):
        fake = self.app._tmp / "home" / ".ssh"
        fake.mkdir(parents=True)
        (fake / "id_rsa").write_text("-----BEGIN OPENSSH PRIVATE KEY-----")
        self.assertEqual(self.run_tool("fs_read", path=str(fake / "id_rsa")).status, "blocked")
        self.assertEqual(self.run_tool("fs_write", path=str(self.app.data_dir / "config.json"), content="{}").status, "blocked")
        with self.assertRaises(PermissionError):                       # direct API is blocked too
            self.app.files.read_text(str(fake / "id_rsa"))

    def test_write_outside_needs_approval(self):
        outside = self.app._tmp / "outside.txt"
        asked = []
        self.app.approvals.interactive = lambda r: (asked.append(r.categories) or False, "once")
        out = self.run_tool("fs_write", path=str(outside), content="x")
        self.assertEqual(out.status, "denied")
        self.assertIn("write_outside", asked[0])
        self.assertFalse(outside.exists())

    def test_search_list_info(self):
        self.run_tool("fs_write", path="s/one.md", content="hello WONBA\nسطر عربي")
        self.run_tool("fs_write", path="s/two.txt", content="nothing")
        res = self.run_tool("fs_search", root="s", content="عربي").data["results"]
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["line"], 2)
        names = [i["name"] for i in self.run_tool("fs_list", path="s").data["items"]]
        self.assertEqual(names, ["one.md", "two.txt"])
        info = self.run_tool("fs_info", path="s/two.txt").data
        import hashlib
        self.assertEqual(info["sha256"], hashlib.sha256(b"nothing").hexdigest())


if __name__ == "__main__":
    unittest.main()
