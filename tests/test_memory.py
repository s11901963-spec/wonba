import unittest

from helpers import make_app, cleanup
from wonba.agent.tools import ToolContext
from wonba.memory.store import normalize, stem


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["memory"])
        self.m = self.app.memory

    def tearDown(self):
        cleanup(self.app)

    def test_normalize_and_stem(self):
        self.assertEqual(normalize("إِطَارٌ"), "اطار")
        self.assertEqual(normalize("مدرسة مُستشفى"), "مدرسه مستشفي")
        self.assertEqual(stem("والمشروع"), "مشروع")

    def test_arabic_search_variants(self):
        self.assertTrue(self.app.db.fts)
        mid = self.m.remember("مشروع الموقع يستخدم إطار Vite ويعمل على المنفذ 5173", kind="project", tags="ويب")
        self.m.remember("المستخدم يفضّل الوضع الداكن في الواجهة", kind="preference")
        for q in ["المشروع", "مشروع", "وَالمَشْرُوعُ", "أطار", "اطار", "VITE", "منفذ"]:
            ids = [r["id"] for r in self.m.search(q)]
            self.assertIn(mid, ids, q)
        self.assertEqual(self.m.search("بطيخ"), [])
        self.assertEqual(self.m.search("الداكن")[0]["kind"], "preference")
        self.assertTrue(self.m.forget(mid))
        self.assertEqual([r for r in self.m.search("Vite")], [])

    def test_tools_through_executor(self):
        ctx = ToolContext(self.app, task_id="t")
        out = self.app.executor.execute("memory_save", {"content": "Remember: backups go to D:/Backups"}, ctx)
        self.assertTrue(out.ok, out.error)
        out = self.app.executor.execute("memory_search", {"query": "backups"}, ctx)
        self.assertEqual(len(out.data["results"]), 1)
        out = self.app.executor.execute("task_list", {}, ctx)
        self.assertTrue(out.ok)


if __name__ == "__main__":
    unittest.main()
