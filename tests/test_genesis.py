"""Genesis: a model plan with proofs, approval creates a persistent project, assisted mode does not run by itself."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402


class FakeLLM:
    model = "fake"
    available = True

    def chat(self, msgs, **kw):
        plan = {"outcome": "two files", "tasks": [{"title": "A", "detail": "write a", "done_when": "a exists", "minutes": 2},
                                                  {"title": "B", "detail": "write b", "done_when": "b exists", "minutes": 3,
                                                   "depends_on": [1]}]}
        return type("R", (), {"content": "here:\n" + json.dumps(plan)})()


class GenesisTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.app.llm = FakeLLM()

    def tearDown(self):
        cleanup(self.app)

    def test_plan_start_assisted_and_restart(self):
        p = self.app.genesis.preview("make two files")
        self.assertEqual([t["title"] for t in p["tasks"]], ["A", "B"])
        self.assertEqual(p["estimate_min"], 5)
        r = self.app.genesis.start("make two files", p["tasks"], budget_min=10, autonomy="assisted")
        g = self.app.genesis.get(r["id"])
        self.assertEqual(g["state"], "ready")                       # assisted: nothing runs by itself
        self.assertEqual([t["status"] for t in g["tasks"]], ["PENDING", "PENDING"])
        self.assertIn("DONE WHEN", g["tasks"][0]["detail"])
        self.assertIn("Work folder", g["tasks"][0]["detail"])
        self.app.genesis._meta(r["id"], state="running")
        from wonba.agent.genesis import Genesis
        self.assertEqual(Genesis(self.app).get(r["id"])["state"], "interrupted")

    def test_bad_autonomy_and_empty_plan(self):
        self.assertFalse(self.app.genesis.start("x", [{"title": "a"}], autonomy="wild")["ok"])
        self.assertFalse(self.app.genesis.start("x", [])["ok"])


if __name__ == "__main__":
    unittest.main()
