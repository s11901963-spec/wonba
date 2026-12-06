"""النموذج المدمج: runtime + GGUF files served from a local HTTP stub (no internet), process management with a stub
llama-server script (and the real binary when build/llama exists next to the repository), provider auto-registration, platform gateway."""
import hashlib
import io
import json
import os
import platform
import shutil
import signal
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import make_app, cleanup
from wonba.llm import embedded as E
from wonba.llm.embedded import EmbeddedModels, platform_key, pick_asset, pick_tier

FAKE_GGUF = b"GGUF" + bytes(range(256)) * 2000          # 512 KB, valid magic
GGUF_SHA = hashlib.sha256(FAKE_GGUF).hexdigest()
REAL_LLAMA = Path(__file__).resolve().parents[2] / "build/llama/bin/llama-server"

STUB_SERVER = f"""#!{sys.executable}
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
a = sys.argv
port = int(a[a.index("--port") + 1]); host = a[a.index("--host") + 1]; alias = a[a.index("-a") + 1] if "-a" in a else "m"
assert host == "127.0.0.1" and "--offline" in a

class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def _j(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/health": return self._j({{"status": "ok"}})
        if self.path.endswith("/models"): return self._j({{"data": [{{"id": alias}}]}})
        self.send_response(404); self.end_headers()
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n))
        self._j({{"choices": [{{"message": {{"role": "assistant", "content": "من النموذج المدمج:" + alias + ":" + str(body.get("model"))}}, "finish_reason": "stop"}}],
                 "usage": {{"prompt_tokens": 4, "completion_tokens": 2}}}})
HTTPServer((host, port), H).serve_forever()
"""


def release_asset_name() -> str:
    key = platform_key()
    return {"win-x64": "llama-b1-bin-win-cpu-x64.zip", "win-arm64": "llama-b1-bin-win-cpu-arm64.zip",
            "ubuntu-x64": "llama-b1-bin-ubuntu-x64.zip", "ubuntu-arm64": "llama-b1-bin-ubuntu-arm64.zip",
            "macos-arm64": "llama-b1-bin-macos-arm64.zip", "macos-x64": "llama-b1-bin-macos-x64.zip"}[key]


def make_release_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        name = "llama-server.exe" if os.name == "nt" else "llama-server"
        z.writestr(f"build/bin/{name}", STUB_SERVER)
        z.writestr("build/bin/libggml.so", b"x")
    return buf.getvalue()


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        s = self.server
        s.hits.append(self.path)
        if self.path == "/api/latest-no-binaries":            # llama.cpp's numbered release: no engines attached
            return self._send(200, json.dumps({"tag_name": "v1.1.1", "assets": [
                {"name": "llama-v1.1.1-source.tar.gz", "size": 1, "browser_download_url": s.url + "/dl/src"}]}).encode(),
                "application/json")
        if self.path == "/api/releases-list":                  # newest first: a build release with the engines
            self.path = "/api/release"
            return self._send(200, json.dumps([json.loads(self._release_body()), {"tag_name": "v1.1.1", "assets": []}]).encode(),
                              "application/json")
        if self.path == "/api/release":
            asset = release_asset_name()
            data = s.zip
            body = json.dumps({"tag_name": "b1", "assets": [
                {"name": "llama-b1-bin-other-thing.zip", "size": 1, "browser_download_url": s.url + "/dl/other.zip"},
                {"name": asset, "size": len(data), "browser_download_url": f"{s.url}/dl/{asset}",
                 "digest": "sha256:" + (s.zip_digest or hashlib.sha256(data).hexdigest())}]}).encode()
            return self._send(200, body, "application/json")
        if self.path.startswith("/dl/"):
            return self._send(200, s.zip, "application/zip")
        if "/resolve/main/" in self.path:
            return self._serve_model()
        self.send_response(404); self.end_headers()

    def _release_body(self) -> bytes:
        s, asset = self.server, release_asset_name()
        return json.dumps({"tag_name": "b1", "assets": [
            {"name": asset, "size": len(s.zip), "browser_download_url": f"{s.url}/dl/{asset}",
             "digest": "sha256:" + (s.zip_digest or hashlib.sha256(s.zip).hexdigest())}]}).encode()

    def _send(self, code, body, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def _serve_model(self):
        s, data = self.server, self.server.gguf
        rng = self.headers.get("Range")
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        self.server.ranges.append(rng)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Linked-Etag", '"' + (s.etag or hashlib.sha256(data).hexdigest()) + '"')
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        chunk = data[start:]
        if s.cut_after and not rng:                      # first attempt: connection dies midway
            self.wfile.write(chunk[:s.cut_after]); self.wfile.flush()
            s.cut_after = 0
            self.close_connection = True
            return
        self.wfile.write(chunk)


def start_stub():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
    srv.hits, srv.ranges, srv.cut_after, srv.etag, srv.zip_digest = [], [], 0, "", ""
    srv.gguf, srv.zip = FAKE_GGUF, make_release_zip()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def stub_binary(tmp: Path) -> Path:
    if os.name == "nt":                                  # no #! on Windows: a .cmd wrapper starts the same script
        (tmp / "stub-llama-server.py").write_text(STUB_SERVER, encoding="utf-8")
        p = tmp / "stub-llama-server.cmd"
        p.write_text(f'@"{sys.executable}" "%~dp0stub-llama-server.py" %*\r\n', encoding="utf-8")
        return p
    p = tmp / ("stub-llama-server")
    p.write_text(STUB_SERVER)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return p


def crash(proc):
    """A server crash: the server process dies (on Windows the stub runs under a .cmd wrapper: kill both)."""
    import psutil
    try:
        for ch in psutil.Process(proc.pid).children(recursive=True):
            ch.kill()
    except psutil.Error:
        pass
    proc.kill()
    proc.wait()


class _Guard:
    def __init__(self, allow=True):
        self.allow, self.calls = allow, []

    def __call__(self, cats, summary, details, task_id=""):
        self.calls.append((set(cats), summary))
        if not self.allow:
            raise PermissionError("denied by test")


class CatalogTests(unittest.TestCase):
    def test_tier_by_ram_and_catalog_fields(self):
        # a "32 GB" machine reports a little less; 16 GB -> the 9B model; 8 GB -> the 4B one; below 6 GB -> the 2B one
        self.assertEqual((pick_tier(64), pick_tier(31.8), pick_tier(15.8), pick_tier(8), pick_tier(3)),
                         ("strong", "strong", "medium", "light", "fast"))
        self.assertEqual([E.tier_for_size(int(g * 2**30)) for g in (22.1, 5.7, 2.74, 1.28)], ["strong", "medium", "light", "fast"])
        self.assertEqual(len(E.CATALOG["fast"]["sha256"]), 64)
        for t, c in E.CATALOG.items():
            self.assertTrue(c["repo"] and c["file"].endswith(".gguf") and c["license"] == "Apache-2.0" and c["size_gb"] > 0)

    def test_release_asset_selection(self):
        names = ["llama-b9-bin-win-cpu-x64.zip", "llama-b9-bin-win-vulkan-x64.zip", "llama-b9-bin-win-cuda-12.4-x64.zip",
                 "cudart-llama-bin-win-cuda-12.4-x64.zip", "llama-b9-bin-ubuntu-x64.tar.gz", "llama-b9-bin-ubuntu-vulkan-x64.tar.gz",
                 "llama-b9-bin-macos-arm64.tar.gz", "llama-b9-bin-macos-x64.tar.gz"]
        a = [{"name": n} for n in names]
        self.assertEqual(pick_asset(a, "win-x64")["name"], "llama-b9-bin-win-cpu-x64.zip")
        self.assertEqual(pick_asset(a, "win-x64", "vulkan")["name"], "llama-b9-bin-win-vulkan-x64.zip")
        self.assertEqual(pick_asset(a, "ubuntu-x64")["name"], "llama-b9-bin-ubuntu-x64.tar.gz")
        self.assertEqual(pick_asset(a, "macos-arm64")["name"], "llama-b9-bin-macos-arm64.tar.gz")
        self.assertIsNone(pick_asset(a, "ubuntu-arm64"))
        self.assertEqual(platform_key("Windows", "AMD64"), "win-x64")
        self.assertEqual(platform_key("Darwin", "arm64"), "macos-arm64")


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub = start_stub()

    @classmethod
    def tearDownClass(cls):
        cls.stub.shutdown()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wonba-emb-"))
        self.guard = _Guard()
        self.emb = EmbeddedModels(self.tmp, guard=self.guard, hf_base=self.stub.url, github_api=self.stub.url + "/api/release")
        self.stub.cut_after, self.stub.etag, self.stub.zip_digest = 0, "", ""
        self.stub.ranges.clear(); self.stub.hits.clear()

    def tearDown(self):
        self.emb.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_runtime_download_extract_and_approval_categories(self):
        r = self.emb.install_runtime()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["tag"], "b1")
        binp = self.emb.runtime_binary()
        self.assertTrue(binp and binp.name.startswith("llama-server"))
        if os.name != "nt":
            self.assertTrue(os.access(binp, os.X_OK))
        self.assertEqual(self.guard.calls[0][0], {"download", "install"})
        self.assertFalse(any(self.emb.root.joinpath("downloads").glob("*.zip")))     # archive cleaned after verification

    def test_runtime_from_build_release_when_latest_has_no_engine(self):
        # December 2026: llama.cpp's "latest" (v1.1.1) has no engines; the bNNNN build releases do
        emb = EmbeddedModels(self.tmp / "b", guard=self.guard, hf_base=self.stub.url,
                             github_api=self.stub.url + "/api/latest-no-binaries", github_releases=self.stub.url + "/api/releases-list")
        try:
            r = emb.install_runtime()
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["tag"], "b1")
            self.assertTrue(emb.runtime_binary())
            self.assertIn("/api/releases-list", self.stub.hits)
        finally:
            emb.close()
        self.assertEqual(EmbeddedModels(self.tmp / "c").github_releases,
                         "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=40")

    def test_runtime_sha256_mismatch_refused(self):
        self.stub.zip_digest = "0" * 64
        r = self.emb.install_runtime()
        self.assertFalse(r["ok"])
        self.assertIn("sha256 mismatch", r["error"])
        self.assertIsNone(self.emb.runtime_binary())

    def test_approval_denied_downloads_nothing(self):
        self.guard.allow = False
        self.assertTrue(self.emb.install_runtime().get("denied"))
        r = self.emb.install_model("medium")
        self.assertTrue(r.get("denied"))
        self.assertEqual(self.emb.installed(), {})
        self.assertFalse(any(p for p in self.stub.hits if "/resolve/" in p or p.startswith("/dl/")))

    def test_offline_mode_blocks_download(self):
        self.emb.is_offline = lambda: True
        r = self.emb.install_model("light")
        self.assertFalse(r["ok"])
        self.assertFalse(self.emb.install_runtime()["ok"])
        self.assertEqual(self.stub.hits, [])

    def test_model_download_verifies_sha_from_hf_etag(self):
        r = self.emb.install_model("medium")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["sha256"], GGUF_SHA)
        self.assertIn("X-Linked-Etag", r["sha256_verified_against"])
        self.assertEqual(self.guard.calls[-1][0], {"download"})
        rec = self.emb.installed()["medium"]
        self.assertEqual(rec["size"], len(FAKE_GGUF))
        self.assertEqual((self.emb.weights_dir / rec["file"]).read_bytes(), FAKE_GGUF)

    def test_interrupted_download_resumes(self):
        self.stub.cut_after = 100_000
        r1 = self.emb.install_model("light")
        self.assertFalse(r1["ok"])
        self.assertIn("resume", r1["error"])
        part = self.emb.weights_dir / (E.CATALOG["light"]["file"] + ".part")
        self.assertTrue(part.exists() and 0 < part.stat().st_size < len(FAKE_GGUF))
        r2 = self.emb.install_model("light")
        self.assertTrue(r2["ok"], r2)
        self.assertEqual(self.stub.ranges[-1], f"bytes={100_000}-")
        self.assertEqual(r2["sha256"], GGUF_SHA)
        self.assertFalse(part.exists())

    def test_sha_mismatch_deletes_file(self):
        self.stub.etag = "f" * 64
        r = self.emb.install_model("light")
        self.assertFalse(r["ok"])
        self.assertIn("sha256 mismatch", r["error"])
        self.assertEqual(list(self.emb.weights_dir.glob("*")), [])

    def test_non_gguf_rejected(self):
        old = self.stub.gguf
        self.stub.gguf = b"<html>not a model</html>" * 100
        try:
            r = self.emb.install_model("light")
        finally:
            self.stub.gguf = old
        self.assertFalse(r["ok"])
        self.assertIn("GGUF", r["error"])


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wonba-emb-"))
        self.emb = EmbeddedModels(self.tmp, offline=lambda: True)         # offline machine: import still works

    def tearDown(self):
        self.emb.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_offline_import_copies_and_hashes(self):
        src = self.tmp / "usb" / "my model.gguf"
        src.parent.mkdir()
        src.write_bytes(FAKE_GGUF)
        r = self.emb.import_model(str(src), "medium")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["sha256"], GGUF_SHA)
        self.assertTrue((self.emb.weights_dir / r["file"]).is_file() and src.is_file())
        self.assertEqual(self.emb.installed()["medium"]["source"], "import")
        self.assertEqual(self.emb.default_tier(), "medium")

    def test_import_rejects_bad_files(self):
        bad = self.tmp / "x.gguf"
        bad.write_bytes(b"nope" * 10)
        self.assertFalse(self.emb.import_model(str(bad))["ok"])
        self.assertFalse(self.emb.import_model(str(self.tmp / "missing.gguf"))["ok"])

    def test_file_copied_by_hand_is_adopted(self):
        self.emb.weights_dir.mkdir(parents=True)
        (self.emb.weights_dir / E.CATALOG["light"]["file"]).write_bytes(FAKE_GGUF)
        self.assertIn("light", self.emb.installed())

    def test_cli_import(self):
        from wonba.cli import main
        src = self.tmp / "m.gguf"
        src.write_bytes(FAKE_GGUF)
        dd = self.tmp / "cli-data"
        rc = main(["--data-dir", str(dd), "models", "import", str(src), "--tier", "light"])
        self.assertEqual(rc, 0)
        self.assertTrue(list((dd / "models" / "weights").glob("m.gguf")))


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wonba-emb-"))
        self.emb = EmbeddedModels(self.tmp)
        self.emb.start_timeout = 30
        self.emb.watch_interval = 0.3
        g = self.tmp / "g.gguf"
        g.write_bytes(FAKE_GGUF)
        self.emb.import_model(str(g), "light")
        self.assertTrue(self.emb.install_runtime(str(stub_binary(self.tmp)))["ok"])

    def tearDown(self):
        self.emb.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _chat(self, url):
        req = urllib.request.Request(url + "/chat/completions", data=json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10).read())

    def test_lazy_start_loopback_health_restart_and_stop(self):
        self.assertEqual(self.emb.status()["processes"], {})                 # nothing runs until first use
        url = self.emb.ensure_running()
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        self.assertIn("wonba-light", self._chat(url)["choices"][0]["message"]["content"])
        self.assertEqual(self.emb.ensure_running(), url)                      # reused, not respawned
        proc = self.emb._procs["light"]["proc"]
        crash(proc)
        for _ in range(60):                                                   # watchdog restarts it on the SAME port
            ent = self.emb._procs.get("light")
            if ent and ent["proc"] is not proc and ent["proc"].poll() is None and self.emb._healthy(ent["port"]):
                break
            time.sleep(0.2)
        else:
            self.fail("not restarted")
        self.assertEqual(self.emb.ensure_running(), url)
        self.assertIn("wonba-light", self._chat(url)["choices"][0]["message"]["content"])
        new = self.emb._procs["light"]["proc"]
        self.assertEqual(self.emb.stop()["stopped"], ["light"])
        self.assertIsNotNone(new.poll())
        self.assertFalse(self.emb._healthy(int(url.split(":")[2].split("/")[0])))

    def test_deliberate_stop_is_not_restarted_and_start_again_works(self):
        self.emb.ensure_running()
        self.emb.stop()
        time.sleep(1)
        self.assertEqual(self.emb._procs, {})
        self.assertTrue(self.emb.start()["ok"])

    def test_missing_model_or_runtime_gives_clear_error(self):
        e2 = EmbeddedModels(Path(tempfile.mkdtemp(prefix="wonba-emb-")))
        r = e2.start()
        self.assertFalse(r["ok"])
        self.assertIn("wonba models", r["error"])
        e2.close()

    @unittest.skipUnless(REAL_LLAMA.is_file(), "real llama-server not built here")
    def test_real_binary_registers_and_rejects_fake_weights(self):
        """The real llama.cpp binary built in this sandbox: it must run, and refuse a fake GGUF (magic only) cleanly."""
        e = EmbeddedModels(Path(tempfile.mkdtemp(prefix="wonba-emb-")))
        e.start_timeout = 40
        try:
            self.assertTrue(e.install_runtime(str(REAL_LLAMA))["ok"])
            g = self.tmp / "fake.gguf"
            g.write_bytes(FAKE_GGUF)
            e.import_model(str(g), "light")
            r = e.start("light")
            self.assertFalse(r["ok"])
            self.assertIn("llama-server", r["error"])
            self.assertTrue((e.root / "server-light.log").stat().st_size > 0)
        finally:
            e.close()


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=True, modules=[])
        self.emb = self.app.models.embedded
        self.emb.start_timeout = 30
        self.src = self.app._tmp / "m.gguf"
        self.src.write_bytes(FAKE_GGUF)

    def tearDown(self):
        cleanup(self.app)

    def test_auto_registered_as_default_and_answers(self):
        cfg = self.app.models._cfg()
        self.assertNotIn("embedded", cfg["items"])
        self.assertEqual(cfg["default"], "local")
        self.emb.import_model(str(self.src), "light")
        self.assertNotIn("embedded", self.app.models._cfg()["items"])         # weights alone are not enough
        self.emb.install_runtime(str(stub_binary(self.app._tmp)))
        cfg = self.app.models._cfg()
        self.assertEqual(cfg["items"]["embedded"]["kind"], "embedded")
        self.assertEqual(cfg["items"]["embedded"]["label"], "مدمج")
        self.assertFalse(cfg["items"]["embedded"]["paid"])
        self.assertEqual(cfg["default"], "embedded")
        self.assertEqual(self.emb.status()["processes"], {})                  # still lazy
        cl = self.app.llm
        res = cl.chat([{"role": "user", "content": "hi"}])
        self.assertIn("wonba-light", res.content)
        self.assertEqual(self.app.models.usage("embedded")["calls"], 1)
        self.assertTrue(self.app.models.test("embedded")["ok"])
        proc = self.emb._procs["light"]["proc"]
        self.app.close()
        self.assertIsNotNone(proc.poll())                                     # clean stop on app.close
        self.app.db = type("D", (), {"close": lambda s: None})()              # cleanup() closes again

    def test_does_not_override_a_default_the_user_chose(self):
        self.app.models.add("mine", "custom", base_url="http://127.0.0.1:9/v1", model="x")
        self.app.models.set_default("mine")
        self.emb.import_model(str(self.src), "light")
        self.emb.install_runtime(str(stub_binary(self.app._tmp)))
        cfg = self.app.models._cfg()
        self.assertIn("embedded", cfg["items"])
        self.assertEqual(cfg["default"], "mine")

    def test_registered_on_next_start_from_files_on_disk(self):
        self.emb.import_model(str(self.src), "light")
        self.emb.install_runtime(str(stub_binary(self.app._tmp)))
        from wonba.app import App
        app2 = App(data_dir=self.app.data_dir, workspace=self.app._tmp / "ws2", modules=[])
        try:
            self.assertEqual(app2.models._cfg()["default"], "embedded")
            self.assertTrue(app2.models.client("chat").provider_id == "embedded")
        finally:
            app2.close()


class PlatformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from wonba.saas.server import serve
        cls.tmp = Path(tempfile.mkdtemp(prefix="wonba-saas-emb-"))
        cls.app, cls.srv = serve(cls.tmp, port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.app.embedded.start_timeout = 30
        cls.app.auth.ensure_owner("owner@wonba.test", "Owner12345")
        cls.owner = cls.app.auth.login("owner@wonba.test", "Owner12345", "10.0.0.1")
        u = cls.app.auth.register("c@x.co", "secret123", "C")
        cls.uid = u["id"]

    @classmethod
    def tearDownClass(cls):
        cls.app.close()
        cls.srv.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _call(self, method, path, body=None, sess=None, auth=None):
        h = {"Content-Type": "application/json"}
        if sess:
            h["Cookie"] = f"wonba_sid={sess['token']}; wonba_csrf={sess['csrf']}"
            if method == "POST":
                h["X-CSRF"] = sess["csrf"]
        if auth:
            h["Authorization"] = auth
        req = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode() if method == "POST" else None,
                                     headers=h, method=method)
        try:
            r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=60)
            return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def test_owner_enables_embedded_and_gateway_answers_without_keys(self):
        st, j = self._call("POST", "/api/admin/models/embedded/enable", {}, sess=self.owner)
        self.assertEqual(st, 409)                                              # nothing installed yet
        g = self.tmp / "m.gguf"
        g.write_bytes(FAKE_GGUF)
        self.assertTrue(self.app.embedded.import_model(str(g), "medium")["ok"])
        self.assertTrue(self.app.embedded.install_runtime(str(stub_binary(self.tmp)))["ok"])
        st, j = self._call("POST", "/api/admin/models/embedded/enable", {}, sess=self.owner)
        self.assertEqual(st, 200, j)
        self.assertEqual(j["enabled_tiers"], ["medium"])
        st, j = self._call("GET", "/api/admin/models/embedded", sess=self.owner)
        self.assertTrue(j["ready"])
        st, j = self._call("POST", "/api/admin/models/embedded-medium/test", {}, sess=self.owner)
        self.assertTrue(j["reachable"], j)
        code = self.app.devices.create_pair_code(self.uid)["code"]
        tok = self.app.devices.pair(code, "pc", "linux", "127.0.0.1")["token"]
        for tier in ("wonba-strong", "wonba-light"):                           # any tier falls to the default embedded item
            st, r = self._call("POST", "/api/ai/v1/chat/completions", {"model": tier, "messages": [{"role": "user", "content": "hi"}]},
                               auth="Bearer " + tok)
            self.assertEqual(st, 200, r)
            self.assertEqual(r["model"], tier)
            text = r["choices"][0]["message"]["content"]
            self.assertIn("من النموذج المدمج", text)
        self.assertNotIn("m.gguf", json.dumps(r))
        st, listing = self._call("GET", "/api/ai/v1/models", auth="Bearer " + tok)
        self.assertEqual(st, 200)
        self.assertNotIn(".gguf", json.dumps(listing))
        st, j = self._call("POST", "/api/admin/models/embedded/enable", {"enabled": False}, sess=self.owner)
        self.assertEqual(j["enabled_tiers"], [])

    def test_embedded_cannot_be_added_as_url_provider_and_needs_owner(self):
        st, j = self._call("POST", "/api/admin/models", {"id": "x", "kind": "embedded", "base_url": "http://127.0.0.1:1/v1"}, sess=self.owner)
        self.assertEqual(st, 400)
        st, _ = self._call("GET", "/api/admin/models/embedded")
        self.assertIn(st, (401, 403))


if __name__ == "__main__":
    unittest.main()
