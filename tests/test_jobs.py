"""System 5: persistent job queue -- enqueue/cancel/dedupe, timeout, and restart recovery (Test E)."""
import time
import unittest

from helpers import make_app, cleanup


class JobsTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["jobs"])
        self.jobs = self.app.jobs

    def tearDown(self):
        cleanup(self.app)

    def test_enqueue_runs_and_dedupes(self):
        seen = []
        self.jobs.register_handler("ping", lambda app, job: seen.append(job.payload) or {"ok": True})
        jid1 = self.jobs.enqueue("ping", {"n": 1}, conversation_id="c1")
        jid2 = self.jobs.enqueue("ping", {"n": 2}, conversation_id="c1")  # duplicate while jid1 is queued/running
        self.assertIsNotNone(jid1)
        self.assertIsNone(jid2, "no duplicate job for the same type+conversation")
        for _ in range(50):
            row = self.jobs.get(jid1)
            if row["status"] == "done":
                break
            time.sleep(0.05)
        self.assertEqual(self.jobs.get(jid1)["status"], "done")
        self.assertEqual(seen, [{"n": 1}])

    def test_cancel_prevents_run(self):
        ran = []
        self.jobs.register_handler("slow", lambda app, job: ran.append(1))
        # fill the queue with a long-running job so our target job stays queued long enough to cancel
        self.jobs.register_handler("block", lambda app, job: time.sleep(0.4))
        self.jobs.enqueue("block", {}, conversation_id="b")
        jid = self.jobs.enqueue("slow", {}, conversation_id="s")
        self.assertTrue(self.jobs.cancel(jid))
        time.sleep(0.6)
        self.assertEqual(ran, [])
        self.assertEqual(self.jobs.get(jid)["status"], "cancelled")

    def test_touch_conversation_cancels_pending_idle_job(self):
        jid = self.jobs.enqueue("idle_conversation_analysis", {}, conversation_id="c2", dedupe=False)
        self.app.db.execute("INSERT OR REPLACE INTO conversation_activity(conversation_id,last_message,last_analyzed,pending_job)"
                            " VALUES('c2', ?, 0, ?)", (time.time(), jid))
        self.jobs.touch_conversation("c2")  # a new message arrives -> pending job must be cancelled
        self.assertEqual(self.jobs.get(jid)["status"], "cancelled")

    def test_restart_recovers_running_jobs_without_duplicate_work(self):
        # simulate a job left "running" from a previous process (crash/restart)
        self.app.db.execute(
            "INSERT INTO jobs(id,type,status,payload,checkpoint,conversation_id,retry_count,max_retries,timeout,created,started)"
            " VALUES('abc','idle_conversation_analysis','running','{}','{}','x',0,2,60,?,?)",
            (time.time(), time.time()))
        from wonba.core.jobs import JobQueue
        jq2 = JobQueue(self.app)  # re-run recovery against the same db
        row = jq2.get("abc")
        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["retry_count"], 1)
        jq2.stop()

    def test_running_job_out_of_retries_marked_failed_on_restart(self):
        self.app.db.execute(
            "INSERT INTO jobs(id,type,status,payload,checkpoint,conversation_id,retry_count,max_retries,timeout,created,started)"
            " VALUES('def','idle_conversation_analysis','running','{}','{}','x',2,2,60,?,?)",
            (time.time(), time.time()))
        from wonba.core.jobs import JobQueue
        jq2 = JobQueue(self.app)
        row = jq2.get("def")
        self.assertEqual(row["status"], "failed")
        jq2.stop()


if __name__ == "__main__":
    unittest.main()
