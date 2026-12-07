"""Evolution lab: frozen suites, real grading, weaknesses -> candidates -> paired experiment -> approval -> production,
regression detection with auto-restore of an approved version only, dataset approval gate, knowledge versions.
The model is a scripted stand-in whose skill we control; everything else (grading, sandboxed code tests, registry,
approvals, settings, the agent's prompt) is real."""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402

from wonba.evolution import lab as L  # noqa: E402
from wonba.llm.client import ChatResult, ToolCall  # noqa: E402

SOLUTIONS = {
    "reverse_words": "def reverse_words(s):\n    return ' '.join(reversed(s.split()))",
    "is_palindrome": "def is_palindrome(s):\n    t = [c.lower() for c in s if c.isalnum()]\n    return t == t[::-1]",
    "fizzbuzz": "def fizzbuzz(n):\n    return ['FizzBuzz' if i % 15 == 0 else 'Fizz' if i % 3 == 0 else 'Buzz' if i % 5 == 0 else str(i)"
                " for i in range(1, n + 1)]",
    "second_largest": "def second_largest(nums):\n    u = sorted(set(nums))\n    return u[-2] if len(u) >= 2 else None",
    "flatten": "def flatten(x):\n    out = []\n    for i in x:\n        if isinstance(i, list):\n            out.extend(flatten(i))\n"
               "        else:\n            out.append(i)\n    return out",
    "word_freq": "import re\ndef word_freq(text):\n    d = {}\n    for w in re.findall(r'[^\\W_]+', text.lower()):\n"
                 "        d[w] = d.get(w, 0) + 1\n    return d",
    "merge_intervals": "def merge_intervals(iv):\n    out = []\n    for s, e in sorted(iv):\n        if out and s <= out[-1][1]:\n"
                       "            out[-1][1] = max(out[-1][1], e)\n        else:\n            out.append([s, e])\n    return out",
    "roman_to_int": "def roman_to_int(s):\n    v = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}\n    t = 0\n"
                    "    for i, c in enumerate(s):\n        t += -v[c] if i + 1 < len(s) and v[c] < v[s[i + 1]] else v[c]\n    return t",
    "is_prime": "def is_prime(n):\n    if n < 2:\n        return False\n    i = 2\n    while i * i <= n:\n        if n % i == 0:\n"
                "            return False\n        i += 1\n    return True",
    "binary_search": "def binary_search(nums, target):\n    lo, hi = 0, len(nums) - 1\n    while lo <= hi:\n        m = (lo + hi) // 2\n"
                     "        if nums[m] == target:\n            return m\n        if nums[m] < target:\n            lo = m + 1\n"
                     "        else:\n            hi = m - 1\n    return -1",
    "count_vowels": "def count_vowels(s):\n    return sum(1 for c in s.lower() if c in 'aeiou')",
    "chunk": "def chunk(items, size):\n    return [items[i:i + size] for i in range(0, len(items), size)]",
}
MARK = "Extra rules (learned from evaluation)"


class StandIn:
    """Answers every suite item from its key. `weak` suites are answered wrongly unless learned rules are present;
    with `rules_hurt` the learned rules make every answer wrong (a model update that broke the tuned version)."""
    model = "stand-in"

    def __init__(self, weak=(), rules_hurt=False):
        self.weak, self.rules_hurt, self.calls = set(weak), rules_hurt, 0
        self.items = {}
        for s in L.SUITES:
            for it in L.load_suite(s)[0]:
                self.items[it["input"]] = (s, it)

    def _find(self, text):
        if text in self.items:
            return self.items[text]
        for inp, v in self.items.items():
            if inp in text:
                return v
        return None, None

    def chat(self, messages, tools=None, temperature=0.0, max_tokens=600, **kw):
        self.calls += 1
        blob = "\n".join(str(m.get("content", "")) for m in messages)
        last = messages[-1]["content"]
        if last.startswith("An AI agent failed these tasks"):
            return ChatResult(content="Check the arithmetic twice before answering\nAlways end with the final number\n"
                                      "Prefer the most specific tool for the request")
        suite, it = self._find(last)
        if it is None:
            return ChatResult(content="?")
        ruled = MARK in blob
        right = (suite not in self.weak or ruled) and not (self.rules_hurt and ruled)
        e = it["expect"]
        if suite == "tools":
            name = e["tools"][0] if right else "fs_list" if e["tools"][0] != "fs_list" else "fs_read"
            return ChatResult(tool_calls=[ToolCall("c1", name, {})])
        if suite == "reasoning":
            return ChatResult(content=f"Work...\nANSWER: {e['number'] if right else e['number'] + 1}")
        if suite == "coding":
            return ChatResult(content="```python\n" + (SOLUTIONS[e["function"]] if right else "def nothing():\n    pass") + "\n```")
        if suite == "planning":
            if not right:
                return ChatResult(content="I will do it.")
            groups = e["cover"] + [["review"], ["deliver"]] * (len(e["cover"]) < 3)
            tasks = [{"title": g[0], "detail": "do " + g[0], "done_when": g[0] + " verified",
                      "depends_on": [i] if i else []} for i, g in enumerate(groups)]
            return ChatResult(content=json.dumps({"outcome": "done", "tasks": tasks}, ensure_ascii=False))
        if suite == "screen":
            return ChatResult(content=json.dumps(e if right else {"action": "wait", "seconds": 1}, ensure_ascii=False))
        return ChatResult(content="?")


class Flaky(StandIn):
    """The stand-in behind a busy server: every `every`-th call fails like the server's rate limit."""

    def __init__(self, every=3, daily=False, **kw):
        super().__init__(**kw)
        self.every, self.daily = every, daily

    def chat(self, messages, **kw):
        from wonba.llm.client import LLMError
        self.calls += 1
        if self.daily:
            raise LLMError("HTTP 429 from server: انتهى رصيدك اليومي")
        if self.calls % self.every == 0:
            raise LLMError("HTTP 429 from https://wonba-api/api/chat: busy")
        self.calls -= 1
        return super().chat(messages, **kw)


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.answer = True
        self.app = make_app(approve=lambda req: (self.asked.append(req) or self.answer, "once"))
        self.app.settings.set("evolution.retry_waits", [0, 0])
        self.lab = self.app.evolution

    def tearDown(self):
        cleanup(self.app)

    # ---------------------------------------------------------------- the suites and graders themselves
    def test_suites_are_frozen_and_split(self):
        for s in L.SUITES:
            items, sha = L.load_suite(s)
            self.assertEqual(len(sha), 16)
            splits = {i["split"] for i in items}
            self.assertEqual(splits, {"dev", "test"}, s)
            self.assertEqual(len({i["id"] for i in items}), len(items))
        self.assertEqual(L.load_suite("coding")[1], L.load_suite("coding")[1])

    def test_reference_solutions_pass_and_unsafe_code_is_refused(self):
        for it in L.load_suite("coding")[0]:
            score, note = L._run_python_tests(SOLUTIONS[it["expect"]["function"]], it["expect"]["tests"])
            self.assertEqual(score, 1.0, f"{it['id']}: {note}")
        bad = "import os\ndef reverse_words(s):\n    os.system('echo hi')\n    return s"
        score, note = L._run_python_tests(bad, ["assert True"])
        self.assertEqual(score, 0.0)
        self.assertIn("refused", note)
        score, _ = L._run_python_tests("def f():\n    while True:\n        pass", ["f()"], timeout=1)
        self.assertEqual(score, 0.0)                          # endless code is stopped by the time limit

    def test_statistics(self):
        self.assertLess(L.sign_test(10, 0), 0.01)
        self.assertEqual(L.sign_test(1, 1), 1.0)
        self.assertFalse(L.regressed(-8.3, 0, 1, 5))         # one flipped item is noise
        self.assertTrue(L.regressed(-20, 0, 3, 5))
        self.assertFalse(L.regressed(-3, 0, 3, 5))           # inside the tolerance

    # ---------------------------------------------------------------- the whole loop
    def test_measure_improve_approve_regress_restore(self):
        self.app.llm = StandIn(weak={"reasoning"})
        self.assertEqual(self.lab.production()["id"], "v1")
        self.assertTrue(self.lab.production()["approved"])
        run = self.lab.evaluate("v1", ["reasoning", "tools", "coding", "planning", "screen", "memory"], "test")
        self.assertEqual(run["suites"]["reasoning"]["score"], 0.0)
        for s in ("tools", "coding", "planning", "screen"):
            self.assertEqual(run["suites"][s]["score"], 100.0, s)
        self.assertGreater(run["suites"]["memory"]["score"], 0)
        split = {i["id"]: i["split"] for s in L.SUITES for i in L.load_suite(s)[0]}
        self.assertEqual({split[x["id"]] for s in run["suites"] for x in run["suites"][s]["items"]}, {"test"})
        w = self.lab.weaknesses(run["id"])
        self.assertEqual(w["weakest"][0]["suite"], "reasoning")

        cands = self.lab.propose(run["id"])
        tuned = [c for c in cands if c["kind"] == "agent" and MARK in c["config"]["prompt"]["agent"]]
        self.assertTrue(tuned, cands)
        self.assertTrue(all(c["status"] == "candidate" and not c["approved"] for c in cands))
        self.assertEqual(self.lab.production()["id"], "v1")               # nothing deployed by proposing
        dev_runs = [r for r in self.lab.runs() if r["split"] == "dev"]
        self.assertTrue(dev_runs)                                         # rules were learned on the dev split only

        cand = tuned[0]["id"]
        exp = self.lab.experiment(cand, ["reasoning", "tools"])
        c = exp["compare"]
        self.assertEqual(c["verdict"], "better")
        self.assertEqual(c["suites"]["reasoning"]["wins"], 10)
        self.assertLess(c["p"], 0.05)
        md = Path(exp["report"]).read_text(encoding="utf-8")
        self.assertIn("ليس تدريباً للنموذج", md)                         # honest: weights did not change

        self.answer = False
        r = self.lab.promote(cand)
        self.assertFalse(r["ok"])
        self.assertEqual(self.lab.production()["id"], "v1")
        self.assertIn("system_change", self.asked[-1].categories)
        self.answer = True
        r = self.lab.promote(cand)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.lab.production()["id"], cand)
        from wonba.agent.prompts import system_prompt
        self.assertIn(MARK, system_prompt(self.app, []))                 # the real agent now uses the learned rules
        self.assertNotIn(MARK, self.lab._sys_agent(self.lab.version("v1")["config"]))   # v1 is judged without them

        self.app.llm.rules_hurt = True                                    # the tuned version breaks later
        n_asked = len(self.asked)
        chk = self.lab.regression_check()
        self.assertTrue(chk["regression"], chk)
        self.assertIn("reasoning", chk["drops"])
        self.assertTrue(chk["restore"]["restored"], chk)
        self.assertEqual(chk["restore"]["to"], "v1")
        self.assertEqual(self.lab.production()["id"], "v1")
        self.assertNotIn(MARK, system_prompt(self.app, []))
        self.assertEqual(len(self.asked), n_asked)                        # v1 was approved before: no new question
        hist = self.lab._registry()["history"]
        self.assertEqual(hist[-1]["by"], "auto-restore")
        self.assertTrue(self.lab.checks()[0]["regression"])

    def test_auto_restore_off_only_recommends_and_new_versions_are_never_auto_deployed(self):
        self.app.llm = StandIn(weak={"reasoning"})
        run = self.lab.evaluate("v1", ["reasoning"], "test")
        cand = [c for c in self.lab.propose(run["id"]) if c["kind"] == "agent"][0]["id"]
        self.lab.experiment(cand, ["reasoning", "tools"])
        self.assertTrue(self.lab.promote(cand)["ok"])
        self.lab.set_options(auto_restore=False)
        self.app.llm.rules_hurt = True
        chk = self.lab.regression_check()
        self.assertTrue(chk["regression"])
        self.assertFalse(chk["restore"]["restored"])
        self.assertEqual(chk["restore"]["recommend"], "v1")              # v1 still answers tools right
        self.assertEqual(self.lab.production()["id"], cand)
        other = self.lab.register("agent", self.lab.version("v1")["config"], "never approved")
        self.assertFalse(self.lab.rollback(other["id"])["ok"])           # only approved versions can come back

    def test_promote_needs_an_experiment_without_regression(self):
        self.app.llm = StandIn(rules_hurt=True)
        v = self.lab.register("agent", self.lab.version("v1")["config"], "no experiment yet")
        self.assertFalse(self.lab.promote(v["id"])["ok"])
        self.assertEqual(self.asked, [])                                  # refused before asking anyone
        cfg = json.loads(json.dumps(self.lab.version("v1")["config"]))
        cfg["prompt"]["agent"] = MARK + ":\n- a rule that happens to hurt"
        worse = self.lab.register("agent", cfg, "worse")
        exp = self.lab.experiment(worse["id"], ["tools"])
        self.assertEqual(exp["compare"]["verdict"], "regression")
        self.assertEqual(exp["compare"]["suites"]["tools"]["losses"], 12)
        r = self.lab.promote(worse["id"])
        self.assertFalse(r["ok"])
        self.assertIn("regressed", r["error"])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.lab.production()["id"], "v1")

    def test_experiment_can_reuse_todays_baseline_run(self):
        self.app.llm = StandIn(weak={"reasoning"})
        run = self.lab.evaluate("v1", ["reasoning", "tools"], "test")
        cand = [c for c in self.lab.propose(run["id"]) if c["kind"] == "agent"][0]["id"]
        calls = self.app.llm.calls
        exp = self.lab.experiment(cand, ["reasoning", "tools"], baseline_run=run["id"])
        self.assertTrue(exp["reused_baseline"])
        self.assertEqual(exp["runs"][0], run["id"])
        self.assertEqual(self.app.llm.calls - calls, 22)                 # only the candidate was measured
        self.assertEqual(exp["compare"]["verdict"], "better")
        self.assertIn("قياس الإنتاج مأخوذ", Path(exp["report"]).read_text(encoding="utf-8"))
        other = self.lab.evaluate(cand, ["tools"], "test")
        with self.assertRaises(ValueError):
            self.lab.experiment(cand, ["tools"], baseline_run=other["id"])  # not a run of production

    def test_memory_weakness_gets_a_retrieval_setting_not_instructions(self):
        self.app.llm = StandIn()
        run = self.lab.evaluate("v1", ["memory"], "test")
        run_file = self.lab.dir / "runs" / f"{run['id']}.json"
        data = json.loads(run_file.read_text(encoding="utf-8"))
        data["suites"]["memory"]["score"] = 50.0                        # pretend retrieval was weak
        run_file.write_text(json.dumps(data), encoding="utf-8")
        cands = self.lab.propose(run["id"])
        self.assertTrue(any(c["config"]["memory_k"] > 4 for c in cands))
        self.assertFalse(any("تعليمات محسّنة" in c["note"] for c in cands))

    def test_server_errors_are_retried_and_never_count_as_wrong_answers(self):
        self.app.llm = Flaky(every=2)                                     # every 2nd call is "busy": the retry gets it
        run = self.lab.evaluate("v1", ["tools", "reasoning"], "test")
        self.assertEqual(run["errors"], 0)
        self.assertEqual(run["suites"]["tools"]["score"], 100.0)
        self.app.settings.set("evolution.retry_waits", [])               # no retries: errors stay, but are left out
        run2 = self.lab.evaluate("v1", ["tools", "reasoning"], "test")
        self.assertGreater(run2["errors"], 0)
        self.assertEqual(run2["suites"]["tools"]["score"], 100.0)         # counted only over real answers
        self.assertLess(run2["suites"]["tools"]["n_valid"], run2["suites"]["tools"]["n"])
        w = self.lab.weaknesses(run2["id"])
        self.assertFalse(any(f["error"] for x in w["weakest"] for f in x["failures"]))
        cand = self.lab.register("agent", self.lab.version("v1")["config"], "same as v1")
        self.app.llm = Flaky(every=2)
        rb = self.lab.evaluate(cand["id"], ["tools", "reasoning"], "test")
        c = self.lab.compare(run2["id"], rb["id"])
        self.assertNotEqual(c["verdict"], "regression")                  # errors on one side are not a regression
        self.assertEqual(c["losses"], 0)
        self.assertGreater(c["excluded"], 0)

    def test_backup_answers_are_not_the_levels_answers(self):
        class BackupSometimes(StandIn):
            def chat(self, messages, **kw):
                res = super().chat(messages, **kw)
                if self.calls % 2 == 0:
                    res.backup = True                  # the server's free last resort answered this one
                return res
        self.app.settings.set("evolution.retry_waits", [])
        self.app.llm = BackupSometimes()
        run = self.lab.evaluate("v1", ["tools"], "test")
        x = run["suites"]["tools"]
        self.assertEqual(x["errors"], 6)
        self.assertEqual(x["n_valid"], 6)
        self.assertEqual(x["score"], 100.0)                              # only the level's own answers are scored
        self.assertTrue(all("backup" in i["error"] for i in x["items"] if i["error"]))

    def test_all_errors_is_inconclusive_and_daily_limit_stops(self):
        self.app.llm = Flaky(daily=True)
        a = self.lab.evaluate("v1", ["tools", "reasoning"], "test")
        self.assertIn("daily", a["stopped"])
        self.assertEqual(a["suites"]["tools"]["n"], 1)                    # stopped at the first refusal
        self.assertNotIn("reasoning", a["suites"])
        b = self.lab.evaluate("v1", ["tools"], "test")
        c = self.lab.compare(a["id"], b["id"])
        self.assertEqual(c["verdict"], "inconclusive")

    def test_first_check_sets_the_baseline(self):
        self.app.llm = StandIn()
        chk = self.lab.regression_check(["tools"], limit=4)
        self.assertFalse(chk["regression"])
        self.assertIn("baseline", chk["note"])
        self.assertEqual(self.lab.production()["validated_run"], chk["run"])
        chk2 = self.lab.regression_check(["tools"], limit=4)
        self.assertFalse(chk2["regression"])
        self.assertEqual(chk2["suites"]["tools"]["n"], 4)

    # ---------------------------------------------------------------- training pipeline gates
    def test_dataset_needs_approval_and_never_contains_test_items(self):
        ds = self.lab.build_dataset(("synthetic_screen",), synthetic=40)
        self.assertGreater(ds["rows"], 20)
        self.assertFalse(ds["approved"])
        test_inputs = {i["input"] for i in L.load_suite("screen")[0]}
        rows = [json.loads(x) for x in Path(ds["file"]).read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(r["messages"][1]["content"] in test_inputs for r in rows))
        self.assertEqual({m["role"] for r in rows for m in r["messages"]}, {"system", "user", "assistant"})
        r = self.lab.train(ds["id"])
        self.assertFalse(r["ok"])
        self.assertIn("not approved", r["error"])
        self.answer = False
        self.assertFalse(self.lab.approve_dataset(ds["id"])["ok"])
        self.assertIn("dataset_use", self.asked[-1].categories)
        self.answer = True
        self.assertTrue(self.lab.approve_dataset(ds["id"])["ok"])
        self.assertTrue(self.lab.datasets()[0]["approved"])
        r = self.lab.train(ds["id"])
        if not self.lab.training_ready()["ready"]:
            self.assertFalse(r["ok"])
            self.assertIn("cannot train", r["error"])

    def test_base_model_version_is_reused(self):
        a = self.lab.base_model_version("Qwen/Qwen3-0.6B")
        b = self.lab.base_model_version("Qwen/Qwen3-0.6B")
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(a["kind"], "model")
        self.assertIn("قبل التدريب", a["note"])

    # ---------------------------------------------------------------- knowledge versions
    def test_knowledge_snapshot_and_restore(self):
        ex = self.app.settings.sub("computer") / "examples.jsonl"
        ex.write_text('{"messages": [1]}\n{"messages": [2]}\n', encoding="utf-8")
        v = self.lab.snapshot_knowledge()
        self.assertEqual(v["kind"], "knowledge")
        self.assertEqual(v["knowledge_items"], 2)
        self.assertIn("الأوزان لم تتغير", v["kind_ar"])
        ex.write_text("", encoding="utf-8")
        self.lab._deploy(v["id"], "test", "restore knowledge", approved=True)
        self.assertEqual(len(ex.read_text(encoding="utf-8").splitlines()), 2)

    # ---------------------------------------------------------------- continuous evaluation and the API
    def test_schedule_waits_for_a_first_measurement_then_checks_once_a_day(self):
        self.app.llm = StandIn()
        self.lab.set_options(check_hours=24, check_limit=2)
        self.assertIsNone(self.lab._tick())                              # never measured: the lab spends nothing by itself
        self.assertEqual(self.app.llm.calls, 0)
        self.lab.regression_check(["tools"], limit=2)                    # the user measures once
        self.assertIsNone(self.lab._tick())                              # measured just now
        later = time.time() + 25 * 3600
        job = self.lab._tick(now=later)
        self.assertIsNotNone(job)
        end = time.time() + 60
        while job["status"] == "running" and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(job["status"], "done", job.get("error"))
        self.assertFalse(job["result"]["regression"])
        self.assertIsNone(self.lab._tick(now=later + 60))               # not again the same day
        self.lab.set_options(check_hours=0)
        self.assertIsNone(self.lab._tick(now=later + 10 ** 6))

    def test_api_routes(self):
        from test_ui import req
        from wonba.ui.server import UIServer
        self.app.llm = StandIn()
        ui = UIServer(self.app, "127.0.0.1", 0).start()
        try:
            code, d, _ = req(ui.port, "GET", "/api/evolution", token=ui.token)
            self.assertEqual(code, 200)
            self.assertEqual(d["production"]["id"], "v1")
            self.assertIn("agent", d["kinds"])
            code, d, _ = req(ui.port, "POST", "/api/evolution/evaluate", {"suites": ["tools"], "limit": 3}, token=ui.token)
            self.assertEqual(code, 200, d)
            jid = d["job"]["id"]
            end = time.time() + 60
            while time.time() < end:
                code, j, _ = req(ui.port, "GET", f"/api/evolution/job/{jid}", token=ui.token)
                if j["job"]["status"] != "running":
                    break
                time.sleep(0.2)
            self.assertEqual(j["job"]["status"], "done", j)
            rid = j["job"]["result"]["id"]
            code, d, _ = req(ui.port, "GET", f"/api/evolution/run/{rid}", token=ui.token)
            self.assertEqual(code, 200)
            self.assertEqual(d["run"]["suites"]["tools"]["n"], 3)
            code, d, _ = req(ui.port, "POST", "/api/evolution/promote", {"version": "v99"}, token=ui.token)
            self.assertEqual(code, 400)
            code, d, _ = req(ui.port, "GET", "/api/evolution/run/run-nothing-here", token=ui.token)
            self.assertEqual(code, 400)
        finally:
            ui.stop()


if __name__ == "__main__":
    unittest.main()


def test_model_size_from_name_decides_low_memory_training():
    from wonba.evolution.trainer import billions
    assert billions("Qwen/Qwen3.5-0.8B") == 0.8          # small: plain float32, as before
    assert billions("Qwen/Qwen3.5-2B") == 2.0            # from 1.5B on a CPU: bfloat16 + gradient checkpointing
    assert billions("google/gemma-4-26b-a4b-it") == 26.0
    assert billions("some-model") == 0.0
