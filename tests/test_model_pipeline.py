"""Model pipeline pieces without a model: license decisions, the data engine (formats, cleaning, duplicates,
contamination, secrets and personal data, fixed splits with hashes, the conversation opt-in), the hardware plan,
the registry (decision, approval, rollback, sha256 re-check) and tool-call parsing."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from wonba.evolution import data_engine as DE
from wonba.evolution import datasets as DS
from wonba.evolution import hardware as HW
from wonba.evolution import model_registry as MR
from wonba.evolution.trainer import parse_tool_call

SUITES = Path(__file__).resolve().parents[1] / "wonba" / "evolution" / "suites"


def xlam(i, query=None, args=None):
    return {"query": query or f"What is the weather in city number {i} tomorrow morning, please?",
            "tools": json.dumps([{"name": "get_weather", "description": "Weather for a city",
                                  "parameters": {"city": {"type": "str", "description": "City"}}},
                                 {"name": "get_time", "description": "Time", "parameters": {"tz": {"type": "str, optional", "default": "UTC"}}}]),
            "answers": json.dumps([{"name": "get_weather", "arguments": args or {"city": f"City{i}"}}])}


class Licenses(unittest.TestCase):
    def test_decisions(self):
        self.assertEqual(DS.license_decision("apache-2.0")["decision"], "accepted")
        self.assertEqual(DS.license_decision("cc-by-4.0")["decision"], "accepted")
        self.assertEqual(DS.license_decision("odc-by")["decision"], "accepted")
        self.assertEqual(DS.license_decision("cc-by-nc-4.0")["decision"], "non-commercial")
        self.assertEqual(DS.license_decision("")["decision"], "refused")
        self.assertEqual(DS.license_decision("other")["decision"], "refused")
        self.assertEqual(DS.license_decision("llama3")["decision"], "refused")

    def test_search_with_a_stand_in_hub(self):
        pages = {"list": [{"id": "a/tools", "downloads": 50}, {"id": "b/nc", "downloads": 90}, {"id": "c/gated", "downloads": 10}],
                 "a/tools": {"id": "a/tools", "sha": "abc123", "cardData": {"license": "apache-2.0"}, "siblings": [{"rfilename": "train.jsonl", "size": 100}]},
                 "b/nc": {"id": "b/nc", "sha": "def456", "tags": ["license:cc-by-nc-4.0"], "siblings": []},
                 "c/gated": {"id": "c/gated", "sha": "0f0f", "gated": "auto", "cardData": {"license": "mit"}, "siblings": []}}

        def fetch(url):
            if "/api/datasets?" in url:
                return pages["list"]
            return pages[url.split("/api/datasets/")[1].split("?")[0]]
        res = DS.search("tools", limit=5, fetch=fetch, pause=0)
        by = {c["id"]: c for c in res["candidates"]}
        self.assertEqual(by["a/tools"]["decision"], "accepted")
        self.assertEqual(by["a/tools"]["revision"], "abc123")
        self.assertEqual(by["b/nc"]["decision"], "non-commercial")
        self.assertEqual(by["c/gated"]["decision"], "refused")
        self.assertEqual(res["candidates"][0]["id"], "b/nc")          # most downloaded first

    def test_copies_of_gated_datasets_are_refused(self):
        cands = [{"id": "Org/xlam-function-calling-60k", "gated": True, "decision": "refused"},
                 {"id": "someone/xlam-function-calling-60k-parsed", "gated": False, "decision": "accepted"},
                 {"id": "other/glaive-function-calling-v2", "gated": False, "decision": "accepted"}]
        DS.mark_gated_copies(cands)
        self.assertEqual(cands[1]["decision"], "refused")
        self.assertIn("Org/xlam-function-calling-60k", cands[1]["reason"])
        self.assertEqual(cands[2]["decision"], "accepted")


class DataEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_formats(self):
        self.assertEqual(DE.to_example(xlam(1))["call"]["name"], "get_weather")
        hermes = {"conversations": [
            {"from": "system", "value": "You are a function calling AI. <tools> [{'type': 'function', 'function': {'name': 'f', 'description': 'd', "
                                        "'parameters': {'type': 'object', 'properties': {'a': {'type': 'string'}}}}}] </tools>"},
            {"from": "human", "value": "Please run f with a=1"},
            {"from": "gpt", "value": "<tool_call>\n{'arguments': {'a': '1'}, 'name': 'f'}\n</tool_call>"}]}
        ex = DE.to_example(hermes)
        self.assertEqual((ex["call"]["name"], ex["call"]["arguments"]), ("f", {"a": "1"}))
        glaive = {"system": 'SYSTEM: You are a helpful assistant with access to the following functions. Use them if required -\n'
                            '{\n "name": "calc", "description": "x", "parameters": {"type": "object", "properties": {"n": {"type": "number"}}}\n}',
                  "chat": "USER: Calculate for 5\n\n\nASSISTANT: <functioncall> {\"name\": \"calc\", \"arguments\": '{\"n\": 5}'} <|endoftext|>"}
        ex = DE.to_example(glaive)
        self.assertEqual((ex["call"]["name"], ex["call"]["arguments"]), ("calc", {"n": 5}))
        toolace = {"system": '<tools>[{"name": "g", "description": "", "parameters": {"type": "object", "properties": {}}}]</tools>',
                   "conversations": [{"from": "user", "value": "do g"}, {"from": "assistant", "value": '[g(x="1")]'}]}
        self.assertEqual(DE.to_example(toolace)["call"], {"name": "g", "arguments": {"x": "1"}})
        self.assertIsNone(DE.to_example({"text": "plain"}))

    def test_sensitive(self):
        self.assertIn("pii:email", DE.scan_sensitive("mail john.smith@gmail.com now"))
        self.assertEqual(DE.scan_sensitive("mail jane@example.com now"), [])
        self.assertIn("pii:phone", DE.scan_sensitive("call +1 415 555 0134"))
        self.assertIn("pii:card-number", DE.scan_sensitive("card 4111 1111 1111 1111"))
        self.assertIn("secret:credential", DE.scan_sensitive('{"password": "hunter22"}'))
        self.assertTrue(any(k.startswith("secret:") for k in DE.scan_sensitive("key sk-abcdefghijklmnopqrstuvwx123")))
        self.assertEqual(DE.scan_sensitive("What is the weather in Paris on 2026-12-14?"), [])

    def test_build(self):
        rows = [xlam(i) for i in range(400)]
        rows += [xlam(1)] * 3                                                    # exact duplicates
        rows += [xlam(5, query="What is the weather in city number 5 tomorrow morning, please!")]   # near duplicate
        rows += [xlam(900, query="اقرأ لي محتوى الملف notes.txt")]               # a frozen tools-suite item: contamination
        rows += [xlam(901, args={"city": "Paris", "email": "john.smith@gmail.com"})]   # personal data
        rows += [xlam(902, query="hi", args={"city": "x"})] * 0 + [{"query": "x", "tools": "[]", "answers": "[]"}]
        man = DE.build([{"kind": "ready-made", "id": "t/tools", "revision": "r1", "license": "apache-2.0",
                         "license_decision": "accepted", "examples": rows}], self.tmp, SUITES, sizes=(0, 0, 0))
        c = man["counts"]
        self.assertEqual(c["exact_duplicates"], 3)
        self.assertGreaterEqual(c["near_duplicates"], 1)
        self.assertEqual(c["contaminated"], 1)
        self.assertEqual(c["sensitive_removed"].get("pii:email"), 1)
        self.assertFalse(man["blocked"])
        total = sum(s["rows"] for s in man["splits"].values())
        self.assertEqual(total, 401 - c["near_duplicates"])      # 400 + the near-duplicate row, minus near duplicates
        train = (self.tmp / "train.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("notes.txt", train)
        self.assertGreater(man["splits"]["train"]["rows"], man["splits"]["test"]["rows"])
        again = DE.build([{"kind": "ready-made", "id": "t/tools", "revision": "r1", "license": "apache-2.0",
                           "license_decision": "accepted", "examples": list(reversed(rows))}], self.tmp / "b", SUITES, sizes=(0, 0, 0))
        self.assertEqual(again["version"], man["version"])                       # fixed splits: same data, same hashes
        row = json.loads(train.splitlines()[0])
        self.assertEqual(row["messages"][0]["content"], DE.TOOL_SYSTEM)
        self.assertEqual(row["tools"][0]["function"]["parameters"]["type"], "object")

    def test_sources_need_permission(self):
        conv = {"kind": "conversations", "id": "my chats", "examples": [xlam(1)]}
        bad = {"kind": "ready-made", "id": "x/nc", "license": "cc-by-nc-4.0", "license_decision": "non-commercial", "examples": [xlam(2)]}
        man = DE.build([conv, bad], self.tmp, SUITES)
        self.assertEqual(sum(s["rows"] for s in man["splits"].values()), 0)
        self.assertEqual(man["private_conversations"], "not used (no opt-in)")
        self.assertTrue(all(s["used"] is False for s in man["sources"]))

        class On:
            def get(self, k, d=None):
                return True if k == DE.OPT_IN_SETTING else d
        man = DE.build([conv], self.tmp / "on", SUITES, settings=On())
        self.assertEqual(man["private_conversations"], "used (opted in)")
        self.assertEqual(sum(s["rows"] for s in man["splits"].values()), 1)


class Hardware(unittest.TestCase):
    HW = {"cpu": {"cores": 4}, "ram_gb": 16, "ram_available_gb": 14.5, "gpus": [], "disk_free_gb": 20,
          "libraries": {"torch": True, "transformers": True, "peft": True}}

    def test_detect_is_real(self):
        hw = HW.detect()
        self.assertGreater(hw["cpu"]["cores"], 0)
        self.assertGreater(hw["ram_gb"], 0)
        self.assertGreater(hw["disk_free_gb"], 0)

    def test_plans(self):
        p = HW.plan_training(0.8, self.HW, 40)
        self.assertTrue(p["ok"])
        self.assertEqual((p["method"], p["device"], p["dtype"]), ("lora", "cpu", "fp32"))
        self.assertGreater(p["examples_in_budget"], 60)
        self.assertFalse(p["paid_cloud"])
        self.assertFalse(HW.plan_training(35, self.HW, 40)["ok"])             # 35B: refused (disk first)
        big_disk = dict(self.HW, disk_free_gb=500)
        self.assertIn("RAM", HW.plan_training(35, big_disk, 40)["refused"])     # and for memory
        self.assertFalse(HW.plan_training(0.8, self.HW, 40, method="qlora")["ok"])   # no GPU
        self.assertFalse(HW.plan_training(0.8, self.HW, 40, method="sft")["ok"])
        gpu = dict(self.HW, disk_free_gb=100, gpus=[{"kind": "cuda", "vram_gb": 12, "vram_free_gb": 11.5}], libraries={**self.HW["libraries"], "bitsandbytes": True})
        self.assertEqual(HW.plan_training(0.8, gpu, 40)["method"], "lora")
        self.assertEqual(HW.plan_training(9, gpu, 40)["method"], "qlora")
        self.assertFalse(HW.plan_training(0.8, dict(self.HW, disk_free_gb=1), 40)["ok"])
        self.assertFalse(HW.plan_training(4, dict(self.HW, cpu={"cores": 2}), 10)["ok"])    # too slow: refused


def run(scores, suite="tools"):
    return {"suites": {suite: {"items": [{"id": f"i{k}", "score": s} for k, s in enumerate(scores)]}}}


def evals(tools, held, reas, code):
    out = {"suites": {}}
    for name, sc in (("tools", tools), ("heldout", held), ("reasoning", reas), ("coding", code)):
        out["suites"][name] = run(sc, name)["suites"][name]
    return out


class Registry(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_decide(self):
        base = evals([0] * 12 + [1] * 12, [0] * 40 + [1] * 20, [1] * 10 + [0] * 10, [1] * 6 + [0] * 6)
        good = evals([0] * 6 + [1] * 18, [0] * 10 + [1] * 50, [1] * 10 + [0] * 10, [1] * 6 + [0] * 6)
        d = MR.decide(base, good, ["tools", "heldout"], ["reasoning", "coding"])
        self.assertTrue(d["passed"])
        self.assertEqual(d["status"], "awaiting-approval")
        broke = evals([0] * 6 + [1] * 18, [0] * 10 + [1] * 50, [1] * 2 + [0] * 18, [1] * 6 + [0] * 6)
        d = MR.decide(base, broke, ["tools", "heldout"], ["reasoning", "coding"])
        self.assertFalse(d["passed"])
        self.assertTrue(any(r.startswith("regression on reasoning") for r in d["reasons"]))
        same = MR.decide(base, base, ["tools", "heldout"], ["reasoning", "coding"])
        self.assertEqual(same["status"], "rejected")

    def test_versions_approval_rollback_integrity(self):
        reg = MR.ModelRegistry(self.tmp / "registry.json")
        b = reg.add_base("Qwen/Qwen3.5-0.8B", "a" * 40, license="apache-2.0")
        ck = self.tmp / "adapter"
        ck.mkdir()
        (ck / "adapter_model.safetensors").write_bytes(b"weights-1")
        v1 = reg.add_version(b["id"], "adapter", "tool-choice", status="awaiting-approval", checkpoint={"files": MR.hash_dir(ck)})
        rej = reg.add_version(b["id"], "adapter", "tool-choice", status="rejected")
        with self.assertRaises(PermissionError):
            reg.approve(rej["id"], "owner")
        with self.assertRaises(PermissionError):
            reg.approve(v1["id"], "")
        reg.approve(v1["id"], "owner")
        self.assertEqual(reg.data["active"][f"{b['id']}|tool-choice"], v1["id"])
        v3 = reg.add_version(b["id"], "adapter", "tool-choice", status="awaiting-approval")
        reg.approve(v3["id"], "owner")
        self.assertEqual(reg.get(v1["id"])["status"], "retired")
        out = reg.rollback(v3["id"], "owner")
        self.assertEqual(out["active"], v1["id"])
        self.assertEqual(reg.get(v1["id"])["status"], "active")
        self.assertTrue(reg.verify(v1["id"], ck)["ok"])
        (ck / "adapter_model.safetensors").write_bytes(b"tampered")
        self.assertFalse(reg.verify(v1["id"], ck)["ok"])
        self.assertEqual(reg.get(v1["id"])["status"], "unusable")
        reg.save()
        again = MR.ModelRegistry(self.tmp / "registry.json")
        self.assertEqual(len(again.versions()), 3)
        self.assertTrue(again.data["bases"][b["id"]]["original"])


class ToolCalls(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_tool_call('<tool_call>\n{"name": "fs_read", "arguments": {"path": "a"}}\n</tool_call>'),
                         ("fs_read", {"path": "a"}))
        self.assertEqual(parse_tool_call("<tool_call>\n<function=fs_list>\n<parameter=path>\n.\n</parameter>\n</function>\n</tool_call>"),
                         ("fs_list", {"path": "."}))
        self.assertEqual(parse_tool_call('{"name": "memory_save", "arguments": "{\\"text\\": \\"x\\"}"}'), ("memory_save", {"text": "x"}))
        self.assertEqual(parse_tool_call("I would read the file."), ("", {}))


if __name__ == "__main__":
    unittest.main()


class Inventory(unittest.TestCase):
    def test_facts_are_the_same_on_the_server(self):
        root = Path(__file__).resolve().parents[1]
        ts = (root / "server" / "src" / "model-facts.ts").read_text(encoding="utf-8")
        body = ts.split("export const FAMILIES: ReadonlyArray<Family> = ", 1)[1].rsplit(";", 1)[0]
        py = json.loads((root / "wonba" / "evolution" / "model_facts.json").read_text(encoding="utf-8"))["families"]
        self.assertEqual(json.loads(body), py)

    def test_inventory_never_calls_an_api_model_trainable(self):
        from wonba.evolution import inventory as INV
        rows = [{"tier": "medium", "kind": "gemini", "base_url": "", "model": "gemini-flash-latest", "enabled": 1, "priority": 5},
                {"tier": "strong", "kind": "openai", "base_url": "https://api.orcarouter.ai/v1", "model": "kimi/kimi-k3.1-pro", "enabled": 1}]
        inv = INV.inventory(None, rows, {"bases": {"Qwen/Qwen3.5-0.8B@abc": {"model": "Qwen/Qwen3.5-0.8B", "license": "apache-2.0"}},
                                         "versions": [{"id": "qwen3.5-0.8b-tool-choice-v1", "base": "Qwen/Qwen3.5-0.8B@abc", "task": "tool-choice",
                                                       "version": 1, "status": "rejected"}]})
        by = {m["id"]: m for m in inv["models"]}
        self.assertFalse(by["gemini-flash-latest"]["trainable_here"])
        self.assertIs(by["gemini-flash-latest"]["open_weight"], False)
        self.assertFalse(by["kimi/kimi-k3.1-pro"]["trainable_here"])
        self.assertTrue(by["kimi/kimi-k3.1-pro"]["open_weight"])
        self.assertIn("@cf/google/gemma-4-26b-a4b-it", by)
        self.assertEqual(by["Qwen3.5-2B"]["license"], "Apache-2.0")
        self.assertTrue(by["Qwen3.5-2B"]["trainable_here"])
        self.assertFalse(by["Qwen3.6-35B-A3B"]["trainable_here"])
        self.assertEqual(by["qwen3.5-0.8b-tool-choice-v1"]["status"], "rejected")
        for m in inv["models"]:
            if m.get("open_weight") is False:
                self.assertFalse(m["trainable_here"], m["id"])


class Monitor(unittest.TestCase):
    def test_incidents_from_real_records(self):
        import importlib
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "train"))
        monitor = importlib.import_module("monitor")
        reg = {"versions": [
            {"id": "a-v1", "status": "failed", "run": {"url": "https://x/1"}},
            {"id": "a-v2", "status": "rejected", "decision": {"reasons": ["regression on reasoning: 90 -> 60 (0 better, 3 worse)"]}},
            {"id": "a-v3", "status": "active", "decision": {"reasons": ["improved"]}}]}
        levels = [{"day": "2026-12-13", "levels": {"max": {"working": True}, "fast": {"working": False}}}]
        avail = monitor.check_availability(levels)
        self.assertEqual(avail["down"], ["fast"])
        self.assertFalse(avail["ok"])
        failures = monitor.check_training_failures(reg, [])
        self.assertEqual([f["version"] for f in failures], ["a-v1"])
        regs = monitor.check_regressions(reg)
        self.assertEqual([r["version"] for r in regs], ["a-v2"])
        self.assertFalse(any(r["version"] == "a-v3" for r in regs))

    def test_integrity_check_flags_tampered_files_and_missing_downloads(self):
        import importlib
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "train"))
        monitor = importlib.import_module("monitor")
        tmp = Path(tempfile.mkdtemp())
        ck = tmp / "v1"
        ck.mkdir()
        (ck / "adapter_model.safetensors").write_bytes(b"weights")
        from wonba.evolution import model_registry as MR
        reg = {"versions": [{"id": "v1", "checkpoint": {"files": MR.hash_dir(ck)}}, {"id": "v2", "checkpoint": {"files": {"x": "deadbeef"}}}]}
        out = monitor.check_integrity(reg, str(tmp))
        by = {c["version"]: c for c in out}
        self.assertTrue(by["v1"]["ok"])
        self.assertFalse(by["v2"]["checked"])
        (ck / "adapter_model.safetensors").write_bytes(b"tampered")
        out2 = monitor.check_integrity(reg, str(tmp))
        self.assertFalse([c for c in out2 if c["version"] == "v1"][0]["ok"])
        shutil.rmtree(tmp, ignore_errors=True)
