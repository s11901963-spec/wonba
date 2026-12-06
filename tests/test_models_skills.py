"""Model Provider Manager + automatic skills (real HTTP server, real files, real CLI)."""
import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import make_app, cleanup, ROOT
from wonba.agent.tools import ToolContext


class _OpenAIish(BaseHTTPRequestHandler):
    """Minimal local OpenAI-compatible endpoint (wire format only, not a model)."""
    def log_message(self, *a):
        pass

    def _j(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            return self._j({"data": [{"id": "stub-model"}]})
        if self.path.endswith("/health"):
            return self._j({"status": "ok"})
        self.send_response(404); self.end_headers()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.auth.append(self.headers.get("Authorization", ""))
        self._j({"choices": [{"message": {"role": "assistant", "content": "مرحبا"}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 7, "completion_tokens": 3}})


class ModelProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _OpenAIish)
        cls.srv.auth = []
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.app = make_app(modules=[])
        self.m = self.app.models

    def tearDown(self):
        cleanup(self.app)

    def test_default_is_local_and_keys_never_in_config(self):
        items = {p["id"]: p for p in self.m.list()}
        self.assertIn("local", items)
        self.assertFalse(items["local"]["paid"])
        self.assertFalse(self.m.add("bad", "openai", key_env="sk-abcdefghijklmnop")["ok"])
        self.assertTrue(self.m.add("ds", "deepseek", model="deepseek-chat")["ok"])
        self.assertTrue(self.m.set_key("ds", "sk-SECRET-123456789")["ok"])
        cfg = (Path(self.app.data_dir) / "config.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET", cfg)
        self.assertNotIn("SECRET", self.app.audit.path.read_text(encoding="utf-8"))
        self.assertTrue({p["id"]: p for p in self.m.list()}["ds"]["key_set"])
        self.assertTrue({p["id"]: p for p in self.m.list()}["ds"]["paid"])

    def test_routing_metering_and_limit(self):
        self.m.add("stub", "custom", self.url, "stub-model", daily_token_limit=15)
        self.m.set_key("stub", "local-key")
        self.m.set_route("code", "stub")
        cl = self.m.client("code")
        self.assertEqual(cl.provider_id, "stub")
        self.assertEqual(cl.chat([{"role": "user", "content": "hi"}]).content, "مرحبا")
        self.assertEqual(self.srv.auth[-1], "Bearer local-key")
        self.assertEqual(self.m.usage("stub")["prompt_tokens"], 7)
        cl.chat([{"role": "user", "content": "hi"}])            # 20 tokens now >= 15
        with self.assertRaises(Exception):
            cl.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(self.m.client("chat").provider_id, "local")   # chat still on the user's default

    def test_no_silent_paid_fallback(self):
        self.m.update("local", base_url="http://127.0.0.1:9/v1")    # default is down
        self.m.add("paid", "openai", model="gpt-x")                  # configured but NOT in fallback
        self.assertEqual(self.m.client("chat", check_health=True).provider_id, "local")
        self.m.add("stub", "custom", self.url, "stub-model")
        self.m.set_fallback(["stub"])                                # user-chosen local fallback
        self.assertEqual(self.m.client("chat", check_health=True).provider_id, "stub")
        self.assertTrue(any(r["type"] == "model_fallback" for r in self.app.audit.tail(20)))

    def test_offline_refuses_cloud_provider(self):
        self.m.add("g", "gemini", model="gemini-x")
        self.app.set_offline(True, persist=False)
        with self.assertRaises(Exception):
            self.m.client("chat") and self.m.check_limit("g")
        self.m.check_limit("local")                                 # local stays usable offline

    def test_cli_models(self):
        env = {**os.environ, "WONBA_HOME": str(self.app.data_dir), "WONBA_WORKSPACE": str(self.app.workspace)}
        r = subprocess.run([sys.executable, "-m", "wonba", "models", "add", "lm", "--kind", "lmstudio", "--model", "qwen"],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        r = subprocess.run([sys.executable, "-m", "wonba", "models", "list"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertIn("lmstudio", r.stdout)


class AutoSkillTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(modules=["skills"])
        self.sk = self.app.skills

    def tearDown(self):
        cleanup(self.app)

    def test_domain_skill_created_automatically(self):
        made = self.sk.ensure_for("أنشئ لي ملف وورد فيه تقرير المبيعات")
        self.assertEqual(made, ["word-documents"])
        self.assertIn("python-docx", self.sk.instructions_for("أنشئ لي ملف وورد"))
        self.assertEqual(self.sk.ensure_for("أنشئ لي ملف وورد ثاني"), [])     # no duplicates
        self.assertTrue(any(r["type"] == "skill_auto_created" for r in self.app.audit.tail(20)))

    def test_agent_creates_instruction_skill(self):
        out = self.app.executor.execute("skill_create", {"name": "invoice-format", "description": "Saudi invoices",
                                                         "instructions": "- VAT 15%", "triggers": ["فاتورة"]},
                                        ToolContext(self.app, "t1"))
        self.assertTrue(out.ok, out.error)
        self.assertIn("VAT 15%", self.sk.instructions_for("اعمل فاتورة"))

    def test_code_skill_needs_approval_then_loads(self):
        code = ("from wonba.agent.tools import Tool\n"
                "def register(reg, app):\n"
                "    reg.register(Tool('double_it', 'x2', {'type':'object','properties':{'n':{'type':'integer'}},'required':['n']},"
                " lambda a, c: {'value': a['n'] * 2}))\n")
        args = {"name": "doubler", "description": "d", "instructions": "-", "tools_py": code}
        self.app.approvals.interactive = lambda req: (False, "once")
        out = self.app.executor.execute("skill_create", dict(args), ToolContext(self.app, "t2"))
        self.assertFalse(out.ok)
        self.assertIsNone(self.app.tools.get("double_it"))
        self.app.approvals.interactive = lambda req: (True, "once")
        out = self.app.executor.execute("skill_create", dict(args), ToolContext(self.app, "t2"))
        self.assertTrue(out.ok, out.error)
        res = self.app.executor.execute("double_it", {"n": 21}, ToolContext(self.app, "t2"))
        self.assertEqual(res.data["value"], 42)


if __name__ == "__main__":
    unittest.main()


class LocalSetupTests(unittest.TestCase):
    def test_setup_reports_missing_ollama_honestly(self):
        import shutil
        if shutil.which("ollama"):
            self.skipTest("ollama installed here")
        from wonba.llm.providers import setup_local_models
        asked = []
        app = make_app(modules=["terminal"], approve=lambda req: (asked.append(req.summary) or False, "once"))
        try:
            if sys.platform == "win32":           # Windows: offers winget install, asks first, stops when refused
                with self.assertRaises(PermissionError):
                    setup_local_models(app)
                self.assertTrue(asked and "Ollama" in asked[0], asked)
                self.assertIsNone(shutil.which("ollama"))
                return
            res = setup_local_models(app)
            self.assertFalse(res["ok"])
            self.assertIn("Ollama", res["error"])
        finally:
            cleanup(app)


class SkillPackageTests(unittest.TestCase):
    def test_install_skill_zip(self):
        import tempfile
        import zipfile
        app = make_app(modules=["skills"])
        try:
            d = Path(tempfile.mkdtemp())
            z = d / "inv.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("invoice-maker/SKILL.md", "---\nname: invoice-maker\ndescription: Saudi VAT invoices\n---\n# Steps\n- add 15% VAT\n")
                zf.writestr("invoice-maker/references/vat.md", "VAT 15")
            app.approvals.interactive = lambda req: (False, "once")
            with self.assertRaises(PermissionError):
                app.skills.install_package(str(z))
            app.approvals.interactive = lambda req: (True, "once")
            res = app.skills.install_package(str(z))
            self.assertTrue(res["ok"], res)
            self.assertIn("15% VAT", app.skills.instructions_for("invoice maker please"))
            self.assertTrue((Path(res["path"]) / "references" / "vat.md").is_file())
            bad = d / "bad.zip"
            with zipfile.ZipFile(bad, "w") as zf:
                zf.writestr("../evil/SKILL.md", "---\nname: evil\n---\nx")
            self.assertFalse(app.skills.install_package(str(bad))["ok"])
        finally:
            cleanup(app)
