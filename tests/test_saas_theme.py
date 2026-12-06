"""Owner can restyle the platform by asking: drafts from a platform model, validation, versions, rollback, public CSS/logo."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import wonba.saas.routes_theme  # noqa: F401  (registers the routes even before server.py lists the module)
from wonba.saas.server import serve

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
DRAFT = {"brand": "ونبا", "vars": {"--pri": "#6d28d9", "--blu": "#0ea5e9"}, "css": "header{border-radius:0 0 18px 18px}",
         "logo_svg": '<svg viewBox="0 0 48 48" onload="alert(1)"><script>alert(2)</script><circle cx="24" cy="24" r="20" fill="#6d28d9"/></svg>',
         "note": "ألوان أعمق وشعار دائري"}


class _Model(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append(body)
        out = json.dumps({"choices": [{"message": {"role": "assistant", "content": "```json\n" + json.dumps(DRAFT, ensure_ascii=False) + "\n```"}}],
                          "usage": {}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


def call(base, method, path, body=None, sess=None):
    headers = {}
    if sess:
        headers["Cookie"] = f"wonba_sid={sess['token']}; wonba_csrf={sess['csrf']}"
        if method == "POST":
            headers["X-CSRF"] = sess["csrf"]
    data = json.dumps(body or {}).encode() if method == "POST" else None
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        r = OPENER.open(req, timeout=20)
        return r.status, r.read().decode("utf-8"), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8"), e.headers.get("Content-Type", "")


class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = ThreadingHTTPServer(("127.0.0.1", 0), _Model); cls.model.seen = []
        threading.Thread(target=cls.model.serve_forever, daemon=True).start()
        cls.app, cls.srv = serve(tempfile.mkdtemp(prefix="wonba-theme-"), port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.app.set_config({"platform_models": {"items": [{"id": "m1", "kind": "custom", "tier": "strong", "default": True,
                            "base_url": f"http://127.0.0.1:{cls.model.server_address[1]}/v1", "model": "real-name"}]}})
        a = cls.app.auth
        a.ensure_owner("owner@wonba.test", "Owner12345")
        a.register("user@wonba.test", "Passw0rd1", "u")
        cls.owner = a.login("owner@wonba.test", "Owner12345", "10.0.0.1")
        cls.user = a.login("user@wonba.test", "Passw0rd1", "10.0.0.2")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.model.shutdown()

    def test_1_public_defaults(self):
        st, body, ct = call(self.base, "GET", "/api/theme.css")
        self.assertEqual((st, ct.split(";")[0]), (200, "text/css"))
        st, body, ct = call(self.base, "GET", "/api/logo.svg")
        self.assertEqual(st, 200); self.assertIn("image/svg+xml", ct); self.assertIn("<svg", body)
        self.assertEqual(json.loads(call(self.base, "GET", "/api/theme")[1])["version"], 0)

    def test_2_only_admins_edit(self):
        self.assertEqual(call(self.base, "POST", "/api/admin/theme", {"data": {"brand": "x"}}, self.user)[0], 403)
        self.assertEqual(call(self.base, "POST", "/api/admin/theme", {"data": {"brand": "x"}})[0], 401)

    def test_3_validation_rejects_unsafe(self):
        for bad in ({"css": "body{background:url(https://evil.test/x.png)}"}, {"vars": {"--pri": "red;}body{x"}},
                    {"css": "@import 'x.css';"}, {"logo_svg": "<html/>"}, {"color": "red"}):
            st, body, _ = call(self.base, "POST", "/api/admin/theme", {"data": bad}, self.owner)
            self.assertEqual(st, 400, (bad, body))

    def test_4_suggest_preview_save_rollback(self):
        before = len(json.loads(call(self.base, "GET", "/api/admin/theme/history", sess=self.owner)[1])["versions"])
        st, body, _ = call(self.base, "POST", "/api/admin/theme/suggest", {"request": "اجعل الواجهة أفخم والشعار دائرياً"}, self.owner)
        self.assertEqual(st, 200, body)
        prev = json.loads(body)
        self.assertEqual(prev["data"]["vars"]["--pri"], "#6d28d9")
        self.assertNotIn("script", prev["data"]["logo_svg"]); self.assertNotIn("onload", prev["data"]["logo_svg"])
        self.assertNotIn("real-name", body)
        self.assertEqual(self.model.seen[-1]["model"], "real-name")
        after = len(json.loads(call(self.base, "GET", "/api/admin/theme/history", sess=self.owner)[1])["versions"])
        self.assertEqual(before, after)                                   # a draft is not saved until approved
        v1 = json.loads(call(self.base, "POST", "/api/admin/theme", {"data": prev["data"], "note": prev["note"]}, self.owner)[1])["version"]
        css = call(self.base, "GET", "/api/theme.css")[1]
        self.assertIn("--pri:#6d28d9", css); self.assertIn("border-radius:0 0 18px 18px", css)
        self.assertIn("<circle", call(self.base, "GET", "/api/logo.svg")[1])
        v2 = json.loads(call(self.base, "POST", "/api/admin/theme", {"data": {"brand": "B2"}, "note": "n2"}, self.owner)[1])["version"]
        self.assertNotIn("--pri", call(self.base, "GET", "/api/theme.css")[1])
        v3 = json.loads(call(self.base, "POST", "/api/admin/theme/rollback", {"version": v1}, self.owner)[1])["version"]
        self.assertTrue(v1 < v2 < v3)
        cur = json.loads(call(self.base, "GET", "/api/theme")[1])
        self.assertEqual((cur["version"], cur["data"]["brand"]), (v3, "ونبا"))
        self.assertEqual(call(self.base, "POST", "/api/admin/theme/rollback", {"version": 9999}, self.owner)[0], 400)


if __name__ == "__main__":
    unittest.main()
