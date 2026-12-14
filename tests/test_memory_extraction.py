"""System 1.2/1.3/1.4: extraction (model + deterministic fallback), filtering, dedup, conflict, block-list."""
import unittest

from helpers import make_app, cleanup
from wonba.memory import extraction, filter as memfilter


class _StubLLM:
    """A stub standing in for the real local model client, so the 'model' path is exercised without a GPU/network."""
    available = True

    def __init__(self, items):
        self._items = items

    def chat(self, messages, **kw):
        import json
        class R:
            content = json.dumps(self._items, ensure_ascii=False)
        return R()


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["jobs", "memory"])

    def tearDown(self):
        cleanup(self.app)

    def test_fallback_used_when_no_model(self):
        self.assertFalse(getattr(self.app.llm, "available", False), "test apps point at a closed port: no real model available")
        msgs = [{"role": "user", "content": "I prefer building apps with Python and FastAPI.", "ts": 1.0}]
        cands = extraction.extract_candidates(self.app, msgs, "c1", "")
        self.assertTrue(cands)
        self.assertEqual(cands[0]["method"], "fallback")
        self.assertEqual(cands[0]["category"], "communication_preferences")

    def test_model_path_used_and_labelled_when_available(self):
        self.app.llm = _StubLLM([{"category": "project_memory", "content": "Building an AI coding platform",
                                  "importance": 0.8, "confidence": 0.8, "status": "confirmed", "persistence": "long_term"}])
        cands = extraction.extract_candidates(self.app, [{"role": "user", "content": "x", "ts": 1}], "c1", "")
        self.assertEqual(cands[0]["method"], "model")
        self.assertEqual(cands[0]["category"], "project_memory")

    def test_blocklist_refuses_secrets(self):
        self.assertIsNotNone(memfilter.looks_sensitive("my password is hunter2hunter2"))
        self.assertIsNotNone(memfilter.looks_sensitive("api_key: sk-abcdefghijklmnopqrstuvwx"))
        self.assertIsNotNone(memfilter.looks_sensitive("my national id is 123456789012"))
        self.assertIsNone(memfilter.looks_sensitive("I prefer dark mode in the UI"))

    def test_store_candidate_refuses_and_does_not_store_secret(self):
        mem = self.app.memory
        cand = {"category": "user_profile", "content": "my password is hunter2hunter2", "importance": 0.9,
                "confidence": 0.9, "status": "confirmed", "persistence": "long_term", "project": "", "method": "fallback"}
        res = mem._store_candidate(cand)
        self.assertEqual(res["action"], "refuse")
        self.assertEqual(mem.list_items(), [])

    def test_dedup_merges_instead_of_duplicating(self):
        mem = self.app.memory
        base = {"category": "communication_preferences", "content": "I prefer building apps with Python and FastAPI",
                "importance": 0.6, "confidence": 0.6, "status": "inferred", "persistence": "long_term",
                "project": "", "method": "fallback"}
        mem._store_candidate(base)
        dup = dict(base, content="I prefer to build apps with Python and FastAPI", confidence=0.8, status="confirmed")
        mem._store_candidate(dup)
        items = mem.list_items()
        self.assertEqual(len(items), 1, "near-duplicate must merge, not create a second row")
        self.assertEqual(items[0]["status"], "confirmed")  # merge upgrades confidence/status, never downgrades

    def test_conflict_never_lets_weaker_inference_beat_confirmed_fact(self):
        mem = self.app.memory
        fact = {"category": "technical_knowledge", "content": "the backend uses PostgreSQL for storage",
                "importance": 0.7, "confidence": 0.9, "status": "confirmed", "persistence": "long_term",
                "project": "p1", "method": "fallback"}
        mem._store_candidate(fact)
        weaker_guess = {"category": "technical_knowledge", "content": "the backend probably uses SQLite for storage",
                        "importance": 0.5, "confidence": 0.4, "status": "inferred", "persistence": "long_term",
                        "project": "p1", "method": "fallback"}
        res = mem._store_candidate(weaker_guess)
        self.assertEqual(res["action"], "conflict_kept_existing")
        items = mem.list_items(project="p1")
        self.assertEqual(len(items), 1)
        self.assertIn("PostgreSQL", items[0]["content"])
        hist = mem.item_history(items[0]["id"])
        self.assertTrue(any(h["reason"] == "rejected_conflict" for h in hist), "the rejected candidate is kept in history, not silently dropped")

    def test_version_history_kept_on_update(self):
        mem = self.app.memory
        cand = {"category": "user_profile", "content": "works as a backend developer", "importance": 0.6,
                "confidence": 0.5, "status": "inferred", "persistence": "long_term", "project": "", "method": "fallback"}
        res = mem._store_candidate(cand)
        mid = res["id"]
        self.assertTrue(mem.correct_item(mid, "works as a senior backend developer"))
        hist = mem.item_history(mid)
        self.assertGreaterEqual(len(hist), 2)
        self.assertEqual(mem.list_items()[0]["status"], "confirmed")  # a user correction is a confirmed fact


if __name__ == "__main__":
    unittest.main()
