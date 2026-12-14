"""Real browser test for System 1 Tests A/B/E: idle job -> memory saved -> retrievable in a new conversation,
plus the memory interface tab, and a restart-reliability check for the job queue.

The idle window is overridden to a short test-only delay (`memory.idle_seconds`), never the real 60-120s, to
keep this fast on a shared 2-CPU box, as instructed. This exercises the desktop engine's own UI (wonba/ui); it
does not reach the deployed web app or Cloudflare server (sandbox cannot reach github.io or the WONBA server),
so "a new conversation" here means a new conversation_id inside the same desktop engine, not a cross-device one.
"""
import os
import shutil
import time
import unittest

from helpers import make_app, cleanup
from wonba.ui.server import UIServer

CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class MemoryBrowserTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True)
        self.app.approvals.interactive = None
        self.app.settings.set("memory.idle_seconds", 2)   # test-only short idle window, not the real 60-120s
        if self.app.jobs is not None:
            self.app.jobs.idle_seconds = 2
        self.ui = UIServer(self.app, "127.0.0.1", 0).start()
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        self.page = self.browser.new_page(viewport={"width": 1280, "height": 800})
        self.page.goto(self.ui.url)
        self.page.wait_for_selector("body[data-ready='1']", timeout=15000)

    def tearDown(self):
        self.browser.close()
        self.pw.stop()
        self.ui.stop()
        cleanup(self.app)

    def _send(self, text, conversation_id="conv-a"):
        import urllib.request, json
        req = urllib.request.Request(
            f"{self.ui.base}/api/chat?token={self.ui.token}",
            data=json.dumps({"message": text, "conversation_id": conversation_id}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-WONBA-Token": self.ui.token,
                     "Origin": self.ui.base},
            method="POST")
        return json.loads(urllib.request.urlopen(req, timeout=10).read())

    def test_a_idle_job_runs_and_stores_retrievable_memory(self):
        self._send("I prefer building applications with Python and FastAPI.", "conv-a")
        # Test A step 3: a background analysis job must start within the idle window
        for _ in range(60):
            jobs = self.app.jobs.list(limit=10)
            if any(j["type"] == "idle_conversation_analysis" and j["status"] in ("running", "done") for j in jobs):
                break
            time.sleep(0.1)
        else:
            self.fail("no idle_conversation_analysis job appeared")
        for _ in range(60):
            done = [j for j in self.app.jobs.list(limit=10) if j["type"] == "idle_conversation_analysis" and j["status"] == "done"]
            if done:
                break
            time.sleep(0.1)
        self.assertTrue(done, "the idle job must finish (done), not stay queued/running forever")
        items = self.app.memory.list_items()
        self.assertTrue(items, "useful information must be stored")
        self.assertIn("FastAPI", " ".join(i["content"] for i in items))
        # "open a new conversation, ask a relevant question" -> retrieval must find it. Retrieval here is
        # token-overlap based (documented as partial, not true semantic linking), so the question needs to
        # share real words with what was said, e.g. naming FastAPI itself.
        snippet = self.app.memory.context_snippet("should I use FastAPI for this backend?")
        self.assertIn("FastAPI", snippet)
        # an unrelated question must not pull this memory in (no unrelated injection, System 1.5)
        self.assertEqual(self.app.memory.context_snippet("what's the weather like today"), "")

    def test_a_new_message_postpones_pending_idle_job(self):
        self._send("I prefer dark mode in the interface.", "conv-b")
        time.sleep(1.0)  # well inside the 2s idle window: a job should not have been enqueued+run yet
        self._send("also I like keyboard shortcuts.", "conv-b")
        time.sleep(0.3)
        jobs_right_after = [j for j in self.app.jobs.list(limit=10)
                            if j["conversation_id"] == "conv-b" and j["status"] == "done"]
        self.assertEqual(jobs_right_after, [], "a new message must postpone analysis, not let an old job race it")
        for _ in range(60):
            done = [j for j in self.app.jobs.list(limit=10) if j["conversation_id"] == "conv-b" and j["status"] == "done"]
            if done:
                break
            time.sleep(0.1)
        self.assertTrue(done)

    def test_b_project_memory_accumulates_without_duplication(self):
        self._send("I am developing an AI coding platform.", "conv-p1")
        time.sleep(2.6)
        for _ in range(60):
            if any(j["conversation_id"] == "conv-p1" and j["status"] == "done" for j in self.app.jobs.list(limit=10)):
                break
            time.sleep(0.1)
        self._send("I am developing an AI coding platform, and it uses an agent architecture.", "conv-p2")
        time.sleep(2.6)
        for _ in range(60):
            if any(j["conversation_id"] == "conv-p2" and j["status"] == "done" for j in self.app.jobs.list(limit=10)):
                break
            time.sleep(0.1)
        items = self.app.memory.list_items()
        contents = [i["content"] for i in items]
        self.assertTrue(contents)
        # must not duplicate near-identical facts across the two conversations
        self.assertEqual(len(contents), len(set(contents)))

    def test_memory_tab_shows_items_and_activity(self):
        self._send("I prefer building applications with Python and FastAPI.", "conv-ui")
        for _ in range(60):
            if any(j["conversation_id"] == "conv-ui" and j["status"] == "done" for j in self.app.jobs.list(limit=10)):
                break
            time.sleep(0.1)
        p = self.page
        p.click("button[data-tab=memory]")
        p.wait_for_selector("#mem-list li", timeout=10000)
        self.assertIn("FastAPI", p.locator("#mem-list").inner_text())
        self.assertTrue(p.locator("#mem-activity li").count() > 0)

    def test_e_restart_preserves_job_state_no_duplicate_work(self):
        """Test E: interrupt a background task, 'restart' (new JobQueue over the same DB), verify recovery."""
        import uuid
        jid = uuid.uuid4().hex[:16]
        self.app.db.execute(
            "INSERT INTO jobs(id,type,status,payload,checkpoint,conversation_id,retry_count,max_retries,timeout,created,started)"
            " VALUES(?,?, 'running','{}','{}','conv-restart',0,2,60,?,?)",
            (jid, "idle_conversation_analysis", time.time(), time.time()))
        from wonba.core.jobs import JobQueue
        recovered = JobQueue(self.app)
        row = recovered.get(jid)
        self.assertEqual(row["status"], "queued", "a job left running must be requeued, not lost")
        self.assertEqual(row["retry_count"], 1)
        # no duplicate job for the same conversation+type is created by the restart itself
        same = [j for j in recovered.list(limit=20) if j["type"] == "idle_conversation_analysis" and j["conversation_id"] == "conv-restart"]
        self.assertEqual(len(same), 1)
        recovered.stop()


if __name__ == "__main__":
    unittest.main()
