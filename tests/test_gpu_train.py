"""The GPU-training bridge (scripts/gpu_train_ci.py, .github/workflows/gpu-train.yml): what can genuinely be
checked without a live RunPod account or a real GPU -- the cost-estimate math and ceiling, the RunPod call
construction and response handling (a fake responder stands in for the live API), the results-branch fetch, and
that the new workflow is valid YAML wired to the same job names the script expects. See
docs/systems/gpu-training-bridge.md section 6 for exactly what this does and does not prove."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gpu_train_ci", ROOT / "scripts" / "gpu_train_ci.py")
GT = importlib.util.module_from_spec(spec)
sys.modules["gpu_train_ci"] = GT
spec.loader.exec_module(GT)

from wonba.evolution import model_registry as MR


class Quote(unittest.TestCase):
    def test_math(self):
        q = GT.quote("RTX A4000", 60)
        self.assertTrue(q["ok"])
        self.assertAlmostEqual(q["estimated_usd"], 0.17, places=2)
        self.assertFalse(q["over_ceiling"])
        self.assertTrue(q["allowed"])

    def test_unknown_gpu_type_refused(self):
        q = GT.quote("made-up-gpu", 60)
        self.assertFalse(q["ok"])

    def test_ceiling_blocks_without_confirmation(self):
        q = GT.quote("A100 80GB", 600, max_usd=10.0)             # 10 hours * $1.19 = $11.90 > $10 ceiling
        self.assertTrue(q["over_ceiling"])
        self.assertFalse(q["allowed"])
        q2 = GT.quote("A100 80GB", 600, max_usd=10.0, confirm_cost=True)
        self.assertTrue(q2["over_ceiling"])
        self.assertTrue(q2["allowed"], "an explicit confirm_cost overrides the ceiling, never a silent block")

    def test_every_known_gpu_type_within_default_budget_stays_cheap(self):
        for gpu in GT.GPU_RATES_USD_PER_HOUR:
            q = GT.quote(gpu, 60)
            self.assertLess(q["estimated_usd"], GT.DEFAULT_MAX_USD, f"{gpu} at the 60-minute default should not need confirm_cost")


class RunPodCalls(unittest.TestCase):
    """A fake GraphQL responder stands in for the live RunPod API (never reachable from this sandbox); this proves
    the script builds the right request shape and handles both a normal and an error response correctly -- it does
    not prove RunPod's real schema matches (see docs/systems/gpu-training-bridge.md section 6)."""

    def test_create_pod_builds_request_and_parses_id(self):
        seen = {}

        def fake_post(url, body, headers):
            seen["url"] = url
            seen["body"] = body
            self.assertIn("podFindAndDeployOnDemand", body["query"])
            self.assertEqual(body["variables"]["input"]["gpuTypeId"], "RTX A4000")
            self.assertEqual(body["variables"]["input"]["env"], [{"key": "GH_DISPATCH_TOKEN", "value": "secret-value"}])
            return 200, {"data": {"podFindAndDeployOnDemand": {"id": "pod-123", "desiredStatus": "RUNNING", "imageName": "x"}}}

        pod_id = GT.create_pod("fake-key", name="n", image="img", gpu_type="RTX A4000",
                                env={"GH_DISPATCH_TOKEN": "secret-value"}, docker_args="echo hi", post=fake_post)
        self.assertEqual(pod_id, "pod-123")
        self.assertIn("api_key=fake-key", seen["url"])
        self.assertNotIn("secret-value", seen["url"])     # the secret goes only in the POST body, never the URL/log

    def test_graphql_error_raises(self):
        def fake_post(url, body, headers):
            return 200, {"errors": [{"message": "boom"}]}
        with self.assertRaises(RuntimeError):
            GT.runpod_graphql("query {x}", {}, "k", post=fake_post)

    def test_terminate_pod(self):
        def fake_post(url, body, headers):
            self.assertIn("podTerminate", body["query"])
            self.assertEqual(body["variables"]["input"]["podId"], "pod-123")
            return 200, {"data": {"podTerminate": True}}
        self.assertTrue(GT.terminate_pod("fake-key", "pod-123", post=fake_post))

    def test_pod_status(self):
        def fake_post(url, body, headers):
            return 200, {"data": {"pod": {"id": "pod-123", "desiredStatus": "EXITED"}}}
        self.assertEqual(GT.pod_status("fake-key", "pod-123", post=fake_post)["desiredStatus"], "EXITED")


class ResultsBranch(unittest.TestCase):
    def test_fetch_branch_file_present_and_absent(self):
        def fetcher_ok(url):
            self.assertIn("gpu-runs/req-1/result.json", url)
            return 200, b'{"ok": true}'
        self.assertEqual(GT.fetch_branch_file("o/r", "gpu-runs/req-1", "result.json", fetcher=fetcher_ok), b'{"ok": true}')

        def fetcher_404(url):
            return 404, b""
        self.assertIsNone(GT.fetch_branch_file("o/r", "gpu-runs/req-1", "result.json", fetcher=fetcher_404))


class RegistryShapeFromAGpuRun(unittest.TestCase):
    """The registry doesn't know or care whether training ran on a free CPU runner or a rented GPU pod -- this
    proves a record shaped exactly like what gpu-train.yml's register job would produce (real sha256 hashes over
    real files, a real paired()/sign_test() decision) round-trips through the unmodified registry, so nothing
    about this bridge needs a second schema."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip(self):
        reg = MR.ModelRegistry(self.tmp / "registry.json")
        base = reg.add_base("Qwen/Qwen2.5-7B-Instruct", "b" * 40, license="apache-2.0")
        ck = self.tmp / "adapter"
        ck.mkdir()
        (ck / "adapter_model.safetensors").write_bytes(b"gpu-trained-weights")
        (ck / "adapter_config.json").write_text('{"r": 16}', encoding="utf-8")

        def run(scores, suite):
            return {"suites": {suite: {"items": [{"id": f"i{k}", "score": s} for k, s in enumerate(scores)]}}}

        base_eval = {"suites": {**run([0] * 6 + [1] * 6, "tools")["suites"], **run([0] * 20 + [1] * 10, "heldout")["suites"]}}
        cand_eval = {"suites": {**run([0] * 2 + [1] * 10, "tools")["suites"], **run([0] * 5 + [1] * 25, "heldout")["suites"]}}
        decision = MR.decide(base_eval, cand_eval, ["tools", "heldout"], [])
        self.assertTrue(decision["passed"], decision["reasons"])

        v = reg.add_version(base["id"], "adapter", "tool-choice", status=decision["status"],
                             method="lora", checkpoint={"location": "gpu-pod://runpod/pod-123", "files": MR.hash_dir(ck),
                                                        "bytes": sum(p.stat().st_size for p in ck.iterdir()), "original_untouched": True},
                             evaluations={"baseline": base_eval["suites"], "candidate": cand_eval["suites"],
                                          "comparison": decision["suites"], "target_combined": decision["target_combined"]},
                             decision={"passed": decision["passed"], "reasons": decision["reasons"]},
                             hardware={"gpus": [{"name": "RTX A4000", "vram_gb": 16}]},
                             run={"id": "gpu-77", "url": "https://github.com/s11901963-spec/wonba/actions/runs/77"})
        reg.save()
        self.assertEqual(v["status"], "awaiting-approval")
        self.assertTrue(reg.verify(v["id"], ck)["ok"])
        again = MR.ModelRegistry(self.tmp / "registry.json")
        self.assertEqual(again.get(v["id"])["hardware"]["gpus"][0]["name"], "RTX A4000")


class WorkflowYaml(unittest.TestCase):
    def test_parses_and_has_the_expected_jobs(self):
        doc = yaml.safe_load((ROOT / ".github" / "workflows" / "gpu-train.yml").read_text(encoding="utf-8"))
        self.assertEqual(set(doc["jobs"]), {"prepare", "rent-and-train", "register"})
        self.assertEqual(doc["jobs"]["rent-and-train"]["needs"], "prepare")
        self.assertEqual(set(doc["jobs"]["register"]["needs"]), {"prepare", "rent-and-train"})
        # the YAML key "on:" parses (via PyYAML 1.1 rules) to the boolean True, not the string "on" -- this is a
        # harmless, well-known quirk shared by every workflow in this repository, not a mistake in this file
        self.assertIn(True, doc)
        self.assertIn("repository_dispatch", doc[True])
        self.assertEqual(doc[True]["repository_dispatch"]["types"], ["gpu-train"])


if __name__ == "__main__":
    unittest.main()
