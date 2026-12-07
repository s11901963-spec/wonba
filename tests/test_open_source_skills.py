import json
import unittest
from pathlib import Path

B = Path(__file__).resolve().parents[1] / "wonba" / "skills" / "builtin"


class OpenSourceSkillsTests(unittest.TestCase):
    def test_every_vendored_skill_is_complete_licensed_and_neutral(self):
        dirs = sorted(B.glob("os-*"))
        self.assertGreaterEqual(len(dirs), 20)
        for d in dirs:
            meta = json.loads((d / "skill.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["name"], d.name)
            self.assertEqual(meta["license"], "MIT")
            self.assertTrue(meta["triggers"] and meta["description"])
            text = (d / "SKILL.md").read_text(encoding="utf-8")
            self.assertGreater(len(text), 500, d.name)
            self.assertIn("MIT License", text + (Path(__file__).resolve().parents[1] / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8"))
            for f in d.glob("*"):
                if f.suffix in (".md", ".json"):
                    self.assertNotIn("claude", f.read_text(encoding="utf-8").lower(), f"{f}")

    def test_project_and_third_party_licenses_exist(self):
        root = B.parents[2]
        self.assertIn("MIT License", (root / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("Addy Osmani", (root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
