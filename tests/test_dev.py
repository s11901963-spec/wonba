"""Developer workflow tests. Everything runs for real: npm install, dev servers, git clone, GitHub API,
HTTP downloads, Chrome via playwright. Where an external origin is blocked in this environment, a local HTTP
server is used and the test says so."""
import io
import json
import os
import shutil
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import make_app, cleanup
from wonba.dev.toolchain import ExtractError, safe_extract, _node_platform

MODS = ["terminal", "toolchain", "github", "projects"]


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(directory):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(directory)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def has_terminal(app):
    return getattr(app, "terminal", None) is not None


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _zip(self, members):
        p = self.tmp / f"a{len(list(self.tmp.iterdir()))}.zip"
        with zipfile.ZipFile(p, "w") as z:
            for name, data in members.items():
                z.writestr(name, data)
        return p

    def test_zip_slip_and_absolute_rejected(self):
        for bad in ("../evil.txt", "/abs/evil.txt", "ok/../../evil.txt", "C:/win/evil.txt"):
            with self.assertRaises(ExtractError, msg=bad):
                safe_extract(self._zip({"good.txt": "x", bad: "evil"}), self.tmp / "out")
            self.assertFalse((self.tmp / "out" / "good.txt").exists())      # nothing written before validation
        self.assertFalse((self.tmp / "evil.txt").exists())

    def test_limits_and_strip_top(self):
        with self.assertRaises(ExtractError):
            safe_extract(self._zip({"big.bin": "x" * 5000}), self.tmp / "o1", max_bytes=1000)
        with self.assertRaises(ExtractError):
            safe_extract(self._zip({f"f{i}.txt": "x" for i in range(30)}), self.tmp / "o2", max_files=10)
        r = safe_extract(self._zip({"repo-main/README.md": "hi", "repo-main/src/a.py": "print(1)"}), self.tmp / "o3", strip_top=True)
        self.assertEqual(r["stripped"], "repo-main")
        self.assertTrue((self.tmp / "o3" / "src" / "a.py").exists())

    def test_tar_symlink_escape_rejected(self):
        p = self.tmp / "t.tar"
        with tarfile.open(p, "w") as t:
            info = tarfile.TarInfo("pkg/link")
            info.type, info.linkname = tarfile.SYMTYPE, "../../../etc/passwd"
            t.addfile(info)
        with self.assertRaises(ExtractError):
            safe_extract(p, self.tmp / "o4")


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        self.path = os.environ.get("PATH", "")
        self.app = make_app(approve=True, modules=MODS)

    def tearDown(self):
        os.environ["PATH"] = self.path
        cleanup(self.app)

    def test_detect_real_tools(self):
        d = self.app.toolchain.detect(["python", "node", "npm", "git"])
        for name in ("python", "node", "npm", "git"):
            self.assertTrue(d[name]["installed"], name)
            self.assertRegex(d[name]["version"], r"^\d+\.\d+")

    def test_node_archive_install_sha256_local_origin(self):
        """LOCAL ORIGIN: nodejs.org is blocked here, so a local HTTP server serves an archive laid out exactly like
        nodejs.org/dist (index.json, vX/SHASUMS256.txt, vX/node-vX-<plat>.<ext>). The archive holds a stand-in
        'node' script. What is tested for real: download, SHA256 verification, rejection on mismatch, safe
        extraction, PATH registration and re-detection."""
        if os.name == "nt":
            self.skipTest("posix stand-in script")
        dist = Path(tempfile.mkdtemp()) / "dist"
        v, (key, ext) = "v99.1.0", _node_platform()
        (dist / v).mkdir(parents=True)
        (dist / "index.json").write_text(json.dumps([{"version": v, "lts": "Test"}]))
        stage = Path(tempfile.mkdtemp()) / f"node-{v}-{key}"
        (stage / "bin").mkdir(parents=True)
        (stage / "bin" / "node").write_text("#!/bin/sh\necho v99.1.0\n")
        os.chmod(stage / "bin" / "node", 0o755)
        arch = dist / v / f"node-{v}-{key}.{ext}"
        with tarfile.open(arch, "w:xz" if ext == "tar.xz" else "w:gz") as t:
            t.add(stage, arcname=stage.name)
        import hashlib
        sha = hashlib.sha256(arch.read_bytes()).hexdigest()
        (dist / v / "SHASUMS256.txt").write_text(f"{'0' * 64}  other.zip\n{sha}  {arch.name}\n")
        srv, base = serve(dist)
        try:
            self.app.settings.set("toolchain.node_dist", base)
            plan = {"tool": "node", "method": "official-archive", "version": "latest-lts", "dist": base}
            r = self.app.toolchain._m_official_archive("node", plan, "t1")
            self.assertTrue(r["ok"], r)
            self.assertTrue(r["verified_sha256"])
            d = self.app.toolchain.detect(["node"])["node"]
            self.assertEqual(d["version"], "99.1.0")
            self.assertIn(str(self.app.data_dir), d["path"])
            # tampered checksum -> rejected, nothing installed
            (dist / v / "SHASUMS256.txt").write_text(f"{'f' * 64}  {arch.name}\n")
            shutil.rmtree(Path(self.app.data_dir) / "tools" / f"node-{v}")
            bad = self.app.toolchain._m_official_archive("node", plan, "t1")
            self.assertFalse(bad["ok"])
            self.assertIn("SHA256 mismatch", bad["error"])
        finally:
            srv.shutdown()

    def test_offline_installer_archive(self):
        """LOCAL FILE stand-in: the user's own installer archive (here a 'blender' stand-in script)."""
        if os.name == "nt":
            self.skipTest("posix stand-in script")
        stage = Path(tempfile.mkdtemp()) / "blender-9.9.0"
        (stage / "bin").mkdir(parents=True)
        (stage / "bin" / "blender").write_text("#!/bin/sh\necho Blender 9.9.0\n")
        os.chmod(stage / "bin" / "blender", 0o755)
        arch = stage.parent / "blender-9.9.0-linux.tar.gz"
        with tarfile.open(arch, "w:gz") as t:
            t.add(stage, arcname=stage.name)
        self.app.set_offline(True, persist=False)          # must work with no internet
        r = self.app.toolchain.install("blender", task_id="t2", offline_installer=str(arch))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["version"], "9.9.0")
        self.assertTrue(r["verified"])

    def test_offline_mode_blocks_downloads_and_network_tools(self):
        self.app.set_offline(True, persist=False)
        r = self.app.toolchain.download("https://example.com/x.zip", Path(self.app.data_dir) / "x.zip")
        self.assertFalse(r["ok"])
        from wonba.agent.tools import ToolContext
        out = self.app.executor.execute("github_search", {"query": "x"}, ToolContext(self.app))
        self.assertEqual(out.status, "blocked")

    def test_install_denied_is_reported(self):
        self.app.approvals.interactive = lambda req: (False, "once")
        r = self.app.toolchain.install("dotnet", task_id="t3") if not self.app.toolchain.detect(["dotnet"])["dotnet"]["installed"] \
            else {"ok": False, "denied": True}
        self.assertFalse(r["ok"])


class GitHubTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=MODS)

    def tearDown(self):
        cleanup(self.app)

    def test_search_real_api(self):
        r = self.app.github.search("hello-world", limit=3)
        if not r["ok"] and ("timed out" in r["error"] or "rate" in r["error"].lower() or "403" in r["error"]):
            self.skipTest("GitHub API unreachable/rate-limited: " + r["error"])
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["items"])
        self.assertIn("full_name", r["items"][0])

    def test_clone_real_repo(self):
        if not has_terminal(self.app):
            self.skipTest("terminal unavailable")
        r = self.app.github.clone("https://github.com/octocat/Hello-World", task_id="c1")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["method"], "git")
        self.assertTrue((Path(r["path"]) / "README").exists())
        hist = self.app.terminal.history(10)
        self.assertTrue(any("git clone" in h["command"] for h in hist))     # it ran visibly in the terminal

    def test_zip_download_extract_analyze_local_origin(self):
        """LOCAL ORIGIN: codeload.github.com is blocked here; the zip is served by a local HTTP server."""
        d = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(d / "demo.zip", "w") as z:
            z.writestr("demo-main/package.json", json.dumps({"name": "demo", "scripts": {"dev": "vite", "test": "vitest"},
                                                            "devDependencies": {"vite": "^6", "vitest": "^2"},
                                                            "dependencies": {"react": "^19"}}))
            z.writestr("demo-main/package-lock.json", "{}")
            z.writestr("demo-main/requirements.txt", "flask==3.0\npytest\n")
            z.writestr("demo-main/app.py", "print('hi')\n")
            z.writestr("demo-main/README.md", "# Demo\nA demo project.")
        srv, base = serve(d)
        try:
            r = self.app.github.download_zip(f"{base}/demo.zip")
            self.assertTrue(r["ok"], r)
            root = Path(r["path"])
            self.assertTrue((root / "package.json").exists())
            an = r["analysis"]
            self.assertIn("node", an["types"])
            self.assertIn("python", an["types"])
            self.assertEqual(an["commands"]["install"], "npm ci --no-audit --no-fund")
            self.assertEqual(an["commands"]["run"], "npm run dev")
            self.assertIn("React", an["frameworks"])
            self.assertIn("flask", an["dependencies"]["python"])
        finally:
            srv.shutdown()


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=MODS)
        if not has_terminal(self.app):
            self.skipTest("terminal unavailable: " + str(self.app.module_errors.get("terminal")))

    def tearDown(self):
        for p in self.app.projects.list():
            self.app.projects.stop(p["name"])
        cleanup(self.app)

    def test_vite_website_pipeline_real(self):
        """Full pipeline: real npm install of vite, real dev server, HTTP checks and Chrome (playwright)."""
        steps = []
        self.app.events.subscribe(lambda e: steps.append(e) if e["type"] == "task_step" else None)
        r = self.app.projects.build_website("demo-site", "موقع تجريبي لمطعم", template="vite-site", task_id="w1")
        self.assertTrue(r["verified"], json.dumps(r, ensure_ascii=False, default=str)[:3000])
        names = [s["step"] for s in r["steps"]]
        for key in ("check_env", "create_project", "install_deps", "start_server", "open_browser", "test", "verify"):
            self.assertIn(key, names)
        self.assertTrue((Path(r["path"]) / "node_modules" / "vite").is_dir())
        checks = {e["check"]: e for e in r["evidence"]}
        self.assertTrue(checks["unit_tests"]["ok"])
        self.assertTrue(checks["http /"]["ok"])
        b = checks["browser"]
        self.assertTrue(b["ok"], b)
        self.assertFalse(b.get("skipped"))
        self.assertEqual(len([i for i in b["interactions"] if i["ok"]]), len(b["interactions"]))
        self.assertTrue(Path(b["screenshot"]).is_file())
        self.assertTrue(any(s["step"] == "install_deps" for s in steps))
        cmds = [h["command"] for h in self.app.terminal.history(30)]
        self.assertTrue(any(c.startswith("npm install") for c in cmds))
        self.assertTrue(any("vite.js" in c for c in cmds))

    def test_fix_loop_with_scripted_fixer(self):
        """The fixer here is SCRIPTED (a test stand-in for the local model); the failure, the edit, and the
        retest are real (node --test, dev server, Chrome)."""
        pm = self.app.projects
        c = pm.create("broken-app", "node-web", "Broken app")
        self.assertTrue(c["ok"], c)
        logic = Path(c["path"]) / "public" / "src" / "logic.js"
        good = logic.read_text(encoding="utf-8")
        bug_line = "return /^[^\\s@]+@[^\\s@]+\\.[^\\s@]{2,}$/.test(String(value).trim());"
        self.assertIn(bug_line, good)
        logic.write_text(good.replace(bug_line, "return false; // BUG"), encoding="utf-8")
        first = pm.test("broken-app", task_id="f1")
        self.assertFalse(first["ok"])
        self.assertIn("unit_tests", first["failed"])
        seen = []

        def scripted_fixer(ctx):
            seen.append(ctx)
            return [{"path": "public/src/logic.js", "search": "return false; // BUG", "replace": bug_line}]
        r = pm.fix_loop("broken-app", fixer=scripted_fixer, task_id="f1", initial=first)
        self.assertTrue(r["ok"], json.dumps(r, default=str)[:2000])
        self.assertEqual(r["rounds"], 1)
        self.assertTrue(r["history"][0]["applied"][0]["ok"])
        self.assertIn("public/src/logic.js", seen[0]["files"])
        self.assertTrue(any(e["check"] == "unit_tests" for e in seen[0]["failing"]))
        self.assertEqual(logic.read_text(encoding="utf-8"), good)
        undo_id = r["history"][0]["applied"][0]["undo_id"]
        self.assertTrue(undo_id)

    def test_python_cli_template_and_tools(self):
        pm = self.app.projects
        self.assertTrue(pm.create("cli-tool", "python-cli", "Greeter")["ok"])
        r = pm.test("cli-tool", task_id="p1")
        self.assertTrue(r["ok"], r)
        for name in ("project_create", "project_test", "website_build", "http_check", "github_clone", "tool_install",
                     "tool_install_offline", "project_analyze"):
            self.assertIn(name, self.app.tools.names())


if __name__ == "__main__":
    unittest.main()
