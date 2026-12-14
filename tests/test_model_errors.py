"""A model that cannot answer is explained in the person's language, with what they can do about it: the server's own
message when it gave one (the daily limit, "busy"), never a raw JSON reply, an address or "local model error" for a
model that is not on this computer. The technical text still goes to the audit log."""
import unittest

from helpers import make_app, cleanup
from wonba.llm.client import LLMError, explain_error

SERVER = "https://wonba-api.example.workers.dev/api/chat"
LIMIT = '{"error":{"message":"وصلت للحد اليومي للزوار. أنشئ حساباً مجانياً للحصول على المزيد."}}'


class ExplainTests(unittest.TestCase):
    def test_the_servers_own_message_is_shown_as_it_is(self):
        self.assertEqual(explain_error(LLMError(f"HTTP 429 from {SERVER}: {LIMIT}"), ar=True),
                         "وصلت للحد اليومي للزوار. أنشئ حساباً مجانياً للحصول على المزيد.")
        busy = '{"error":{"message":"النماذج غير متاحة الآن: انتهى رصيد اليوم المجاني"}}'
        self.assertIn("انتهى رصيد اليوم", explain_error(LLMError(f"HTTP 503 from {SERVER}: {busy}"), ar=False))

    def test_codes_without_a_message_get_a_plain_reason_and_a_next_step(self):
        cases = {401: "المفتاح", 403: "المفتاح", 402: "الرصيد", 404: "غير موجود", 429: "مشغولة", 502: "لا تستجيب"}
        for code, words in cases.items():
            msg = explain_error(LLMError(f"HTTP {code} from https://api.example.com/v1/chat/completions: <html>bad gateway</html>"), ar=True)
            self.assertIn(words, msg, code)
            self.assertNotIn("http", msg.lower(), code)
            self.assertNotIn("<html>", msg, code)
        self.assertIn("busy", explain_error(LLMError("HTTP 429 from https://api.example.com/v1/x: "), ar=False))

    def test_nothing_reachable_local_and_remote(self):
        local = explain_error(LLMError("cannot reach http://127.0.0.1:11434/v1/chat/completions: [Errno 111] Connection refused"), ar=True)
        self.assertIn("على جهازك", local)
        self.assertIn("Ollama", local)
        remote = explain_error(LLMError(f"cannot reach {SERVER}: timed out"), ar=False)
        self.assertIn("internet", remote)
        self.assertNotIn("workers.dev", remote)

    def test_no_model_and_anything_else(self):
        self.assertIn("Ollama", explain_error(LLMError("no local model configured/available (start Ollama or llama-server, or set llm.model)"), ar=True))
        self.assertEqual(explain_error(ValueError("odd"), ar=False), "The model could not answer: odd")


class FailingLLM:
    """TEST DOUBLE for the model: every call fails the way the given error says (no model runs)."""

    def __init__(self, err):
        self.err, self.available = err, True

    def health(self, refresh=False):
        return {"ok": True, "model": "failing"}

    def chat(self, *a, **kw):
        raise self.err


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=["agent"])

    def tearDown(self):
        self.app.stop.trigger("test end")
        cleanup(self.app)

    def test_a_task_on_the_server_that_hits_the_daily_limit_says_so(self):
        self.app.llm = FailingLLM(LLMError(f"HTTP 429 from {SERVER}: {LIMIT}"))
        r = self.app.agent.run("اكتب لي خطة مذاكرة لأسبوع")
        self.assertEqual(r["status"], "failed")
        self.assertIn("وصلت للحد اليومي", r["message"])
        for raw in ("local model error", "HTTP 429", "workers.dev", '{"error"'):
            self.assertNotIn(raw, r["message"])
        logged = self.app.audit.tail(50, "model_error")              # the technical text stays in the audit log
        self.assertTrue(logged and "HTTP 429" in str(logged[-1]), logged)

    def test_a_local_model_that_is_not_running_in_english(self):
        self.app.llm = FailingLLM(LLMError("cannot reach http://127.0.0.1:11434/v1/chat/completions: [Errno 111] Connection refused"))
        r = self.app.agent.run("write a short plan for my week")
        self.assertEqual(r["status"], "failed")
        self.assertIn("not running", r["message"])
        self.assertNotIn("Errno", r["message"])


if __name__ == "__main__":
    unittest.main()
