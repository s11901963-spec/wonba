import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.skills.manager import SkillManager


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["terminal", "skills", "agent"])
        self.sk = self.app.skills

    def tearDown(self):
        cleanup(self.app)

    def test_builtins_and_state(self):
        names = {s["name"] for s in self.sk.list()}
        self.assertTrue({"website-builder", "excel", "blender", "github-workflow", "windows-automation"} <= names)
        self.assertTrue(self.sk.disable("blender")["ok"])
        self.assertFalse(SkillManager(self.app).is_enabled("blender"))      # persisted in the DB
        self.sk.enable("blender")
        self.assertTrue(SkillManager(self.app).is_enabled("blender"))
        self.assertFalse(self.sk.enable("nope")["ok"])

    def test_create_and_instructions(self):
        r = self.sk.create("arabic-reports", "Write reports in Arabic", "- use RTL", ["تقرير", "report"])
        self.assertTrue(r["ok"], r)
        self.assertTrue(Path(r["path"]).is_relative_to(self.app.data_dir))
        self.assertFalse(self.sk.create("Bad Name!", "x")["ok"])
        self.assertIn("arabic-reports", self.sk.triggered("اكتب تقرير شهري"))
        self.assertIn("Website builder", self.sk.instructions_for("ابن لي موقعاً لمطعم"))
        self.assertIn("excel", self.sk.triggered("حوّل الجدول إلى ملف Excel"))

    def test_install_requires_approval(self):
        src = Path(tempfile.mkdtemp()) / "my-skill"
        src.mkdir()
        (src / "skill.json").write_text(json.dumps({"name": "my-skill", "description": "d"}), encoding="utf-8")
        self.app.approvals.interactive = lambda req: (False, "once")
        with self.assertRaises(PermissionError):
            self.sk.install_from_path(str(src))
        self.app.approvals.interactive = lambda req: (True, "once")
        self.assertTrue(self.sk.install_from_path(str(src))["ok"])
        shutil.rmtree(src.parent, ignore_errors=True)

    def test_excel_skill_real_file(self):
        ctx = ToolContext(self.app, task_id="t")
        p = Path(self.app.workspace) / "sales.xlsx"
        rows = [["المنتج", "الكمية"], ["قهوة", 3], ["شاي", 5]]
        out = self.app.executor.execute("excel_write", {"path": str(p), "rows": rows, "sheet": "مبيعات"}, ctx)
        self.assertTrue(out.ok, out.error)
        back = self.app.executor.execute("excel_read", {"path": str(p)}, ctx)
        self.assertEqual(back.data["rows"], rows)
        self.assertTrue(self.app.undo.undo(out.data["undo_id"])["ok"])
        self.assertFalse(p.exists())

    def test_blender_reports_missing_install(self):
        out = self.app.executor.execute("blender_run_script", {"script": "import bpy"}, ToolContext(self.app))
        if shutil.which("blender"):
            self.skipTest("blender installed here")
        self.assertFalse(out.ok)
        self.assertIn("not installed", out.error)


if __name__ == "__main__":
    unittest.main()
