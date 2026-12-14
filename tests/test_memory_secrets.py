"""Secret/sensitive-data detection for memory storage: refuse, log, never store (not even redacted-with-context)."""
import unittest

from helpers import make_app, cleanup
from wonba.memory import filter as memfilter


class SecretDetectionTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["jobs", "memory"])

    def tearDown(self):
        cleanup(self.app)

    def test_looks_sensitive_catches_common_secret_shapes(self):
        cases = [
            "my password is correcthorsebattery",
            "here's my api key: sk-ant-abcdefghijklmnopqrstuvwxyz0123456789",
            "github token ghp_abcdefghijklmnopqrstuvwxyzABCDEFGHIJ",
            "AKIAABCDEFGHIJKLMNOP is my aws access key",
            "national id: 29001011234567",
            "card number 4111 1111 1111 1111",
        ]
        for text in cases:
            self.assertIsNotNone(memfilter.looks_sensitive(text), text)

    def test_ordinary_preferences_pass(self):
        for text in ["I prefer dark mode", "my project uses FastAPI and Postgres", "I want to learn Rust"]:
            self.assertIsNone(memfilter.looks_sensitive(text), text)

    def test_refused_candidate_is_logged_but_never_stored(self):
        mem = self.app.memory
        before_audit = len(self.app.audit.path.read_text(encoding="utf-8").splitlines()) if self.app.audit.path.exists() else 0
        cand = {"category": "user_profile", "content": "api_key: sk-ant-abcdefghijklmnopqrstuvwxyz0123456789",
                "importance": 0.9, "confidence": 0.9, "status": "confirmed", "persistence": "long_term",
                "project": "", "method": "fallback"}
        res = mem._store_candidate(cand)
        self.assertEqual(res["action"], "refuse")
        self.assertEqual(mem.list_items(), [], "a refused secret must not be stored, redacted or otherwise")
        after = self.app.audit.path.read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(after), before_audit, "the refusal must be logged")
        self.assertIn("memory_candidate_refused", after[-1])

    def test_manual_correction_also_refuses_secrets(self):
        mem = self.app.memory
        res = mem._store_candidate({"category": "user_profile", "content": "I prefer dark mode", "importance": 0.6,
                                    "confidence": 0.6, "status": "inferred", "persistence": "long_term", "project": "",
                                    "method": "fallback"})
        self.assertFalse(mem.correct_item(res["id"], "my password is hunter2hunter2"))
        self.assertEqual(mem.list_items()[0]["content"], "I prefer dark mode")


if __name__ == "__main__":
    unittest.main()
