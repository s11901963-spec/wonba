"""SaaS accounts over real HTTP + real SQLite. Email delivery is replaced by a capturing mailer (labelled test double)
so the tests can read the one-time tokens; the auth logic, hashing, sessions and HTTP layer are the real ones."""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wonba.saas.server import serve  # noqa: E402


class CapturingMailer:
    """TEST DOUBLE: records template + context instead of sending SMTP mail."""
    def __init__(self):
        self.sent = []

    def send_template(self, to, template, ctx, locale="ar"):
        self.sent.append((to, template, dict(ctx)))
        return {"ok": True, "status": "captured"}

    def token(self, to, template):
        return [c["token"] for t, tpl, c in self.sent if t == to and tpl == template][-1]


class Client:
    """Minimal browser-like client: keeps cookies, sends X-CSRF from the wonba_csrf cookie."""
    def __init__(self, base):
        self.base, self.cookies = base, {}
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def req(self, method, path, body=None, csrf=True, headers=None):
        h = {"Content-Type": "application/json", **(headers or {})}
        if self.cookies:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if csrf and "wonba_csrf" in self.cookies:
            h["X-CSRF"] = urllib.parse.unquote(self.cookies["wonba_csrf"])
        data = json.dumps(body).encode() if body is not None else (b"{}" if method == "POST" else None)
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            resp = self.opener.open(r, timeout=10)
            status, raw, hdrs = resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            status, raw, hdrs = e.code, e.read(), e.headers
        for c in hdrs.get_all("Set-Cookie") or []:
            k, v = c.split(";", 1)[0].split("=", 1)
            if "Max-Age=0" in c:
                self.cookies.pop(k, None)
            else:
                self.cookies[k] = v
        try:
            return status, json.loads(raw.decode())
        except Exception:
            return status, {"raw": raw.decode(errors="replace")}


import urllib.parse  # noqa: E402


class SaasAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wonba-saas-")
        self.app, self.srv = serve(self.tmp, port=0)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.mail = CapturingMailer()
        self.app.auth.mailer = self.mail

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.app.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _register(self, c, email="sara@example.com", pw="Secret123"):
        return c.req("POST", "/api/auth/register", {"email": email, "password": pw, "name": "سارة"})

    def test_register_verify_login_me(self):
        c = Client(self.base)
        st, d = self._register(c)
        self.assertEqual(st, 200, d)
        self.assertIn("wonba_sid", c.cookies)
        st, d = c.req("GET", "/api/auth/me")
        self.assertEqual(d["user"]["email"], "sara@example.com")
        self.assertEqual(d["user"]["email_verified"], 0)
        self.assertNotIn("pw_hash", d["user"])
        tok = self.mail.token("sara@example.com", "verify")
        st, d = c.req("POST", "/api/auth/verify", {"token": tok})
        self.assertEqual(st, 200, d)
        self.assertEqual(c.req("GET", "/api/auth/me")[1]["user"]["email_verified"], 1)
        self.assertEqual(c.req("POST", "/api/auth/verify", {"token": tok})[0], 400)        # single use
        self.assertEqual(c.req("POST", "/api/auth/logout")[0], 200)
        self.assertIsNone(c.req("GET", "/api/auth/me")[1]["user"])
        st, d = c.req("POST", "/api/auth/login", {"email": "SARA@example.com", "password": "Secret123"})
        self.assertEqual(st, 200, d)
        self.assertEqual(c.req("GET", "/api/auth/me")[1]["user"]["name"], "سارة")
        self.assertEqual(self._register(Client(self.base))[1]["code"], "exists")
        self.assertEqual(Client(self.base).req("POST", "/api/auth/register", {"email": "x@y.co", "password": "short"})[1]["code"], "weak_password")
        row = self.app.store.one("SELECT pw_hash FROM users WHERE email='sara@example.com'")
        self.assertTrue(row["pw_hash"].startswith("scrypt$") and "Secret123" not in row["pw_hash"])

    def test_lockout_after_five_failures(self):
        self._register(Client(self.base))
        c = Client(self.base)
        for _ in range(5):
            st, d = c.req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "wrong-1"})
            self.assertEqual((st, d["code"]), (401, "bad_credentials"))
        st, d = c.req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "Secret123"})
        self.assertEqual((st, d["code"]), (401, "locked"))

    def test_csrf_required_on_writes(self):
        c = Client(self.base)
        self._register(c)
        st, d = c.req("POST", "/api/account/profile", {"name": "X"}, csrf=False)
        self.assertEqual((st, d["code"]), (403, "csrf"))
        st, d = c.req("POST", "/api/account/profile", {"name": "Sara A", "locale": "en"})
        self.assertEqual(st, 200, d)
        self.assertEqual((d["user"]["name"], d["user"]["locale"]), ("Sara A", "en"))
        self.assertEqual(Client(self.base).req("POST", "/api/account/profile", {"name": "Y"})[1]["code"], "login_required")
        st, d = Client(self.base).req("POST", "/api/auth/login", {"email": "a@b.co", "password": "x"},
                                      headers={"Origin": "https://evil.example"})
        self.assertEqual((st, d["code"]), (403, "origin"))

    def test_sessions_list_and_revoke(self):
        a, b = Client(self.base), Client(self.base)
        self._register(a)
        b.req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "Secret123"})
        st, d = a.req("GET", "/api/account/sessions")
        self.assertEqual(len(d["sessions"]), 2)
        other = [s for s in d["sessions"] if not s["current"]][0]
        self.assertEqual(a.req("POST", "/api/account/sessions/revoke", {"id": other["id"]})[0], 200)
        self.assertIsNone(b.req("GET", "/api/auth/me")[1]["user"])
        self.assertIsNotNone(a.req("GET", "/api/auth/me")[1]["user"])
        self.assertEqual(a.req("POST", "/api/account/sessions/revoke", {"id": "nope"})[0], 404)

    def test_password_change_signs_out_other_sessions(self):
        a, b = Client(self.base), Client(self.base)
        self._register(a)
        b.req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "Secret123"})
        self.assertEqual(a.req("POST", "/api/account/password", {"old": "nope", "new": "NewPass456"})[1]["code"], "bad_password")
        self.assertEqual(a.req("POST", "/api/account/password", {"old": "Secret123", "new": "NewPass456"})[0], 200)
        self.assertIsNone(b.req("GET", "/api/auth/me")[1]["user"])
        self.assertIsNotNone(a.req("GET", "/api/auth/me")[1]["user"])
        self.assertTrue(any(tpl == "security" for _, tpl, _ in self.mail.sent))

    def test_reset_flow(self):
        self._register(Client(self.base))
        c = Client(self.base)
        n = len(self.mail.sent)
        self.assertEqual(c.req("POST", "/api/auth/forgot", {"email": "nobody@example.com"})[1]["message"], "if_account_exists")
        self.assertEqual(len(self.mail.sent), n)                         # nothing sent, same answer
        c.req("POST", "/api/auth/forgot", {"email": "sara@example.com"})
        tok = self.mail.token("sara@example.com", "reset")
        self.assertEqual(c.req("POST", "/api/auth/reset", {"token": tok, "password": "weak"})[1]["code"], "weak_password")
        self.assertEqual(c.req("POST", "/api/auth/reset", {"token": tok, "password": "Brand9New"})[0], 200)
        self.assertEqual(c.req("POST", "/api/auth/reset", {"token": tok, "password": "Brand9New2"})[1]["code"], "bad_token")
        self.assertEqual(c.req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "Secret123"})[0], 401)
        self.assertEqual(c.req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "Brand9New"})[0], 200)

    def test_delete_account(self):
        c = Client(self.base)
        self._register(c)
        self.assertEqual(c.req("POST", "/api/account/delete", {"password": "bad"})[1]["code"], "bad_password")
        st, d = c.req("POST", "/api/account/delete", {"password": "Secret123"})
        self.assertEqual(st, 200, d)
        self.assertNotIn("wonba_sid", c.cookies)
        self.assertEqual(Client(self.base).req("POST", "/api/auth/login", {"email": "sara@example.com", "password": "Secret123"})[0], 401)
        row = self.app.store.one("SELECT email, status, pw_hash FROM users WHERE id=1")
        self.assertEqual((row["status"], row["pw_hash"]), ("deleted", ""))
        self.assertNotIn("sara", row["email"])

    def test_owner_bootstrap_from_env(self):
        tmp = tempfile.mkdtemp()
        os.environ["WONBA_OWNER_EMAIL"], os.environ["WONBA_OWNER_PASSWORD"] = "owner@example.com", "Owner12345"
        try:
            app, srv = serve(tmp, port=0)
        finally:
            os.environ.pop("WONBA_OWNER_EMAIL"); os.environ.pop("WONBA_OWNER_PASSWORD")
        try:
            c = Client(f"http://127.0.0.1:{srv.server_address[1]}")
            st, d = c.req("POST", "/api/auth/login", {"email": "owner@example.com", "password": "Owner12345"})
            self.assertEqual(st, 200, d)
            self.assertEqual(d["user"]["role"], "owner")
            self.assertEqual(c.req("POST", "/api/account/delete", {"password": "Owner12345"})[1]["code"], "owner")
        finally:
            srv.shutdown(); srv.server_close(); app.store.close(); shutil.rmtree(tmp, ignore_errors=True)

    def test_static_pages_and_headers(self):
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for path in ("/", "/signup", "/login", "/forgot", "/reset", "/verify", "/account", "/style.css", "/api.js"):
            r = op.open(self.base + path, timeout=10)
            self.assertEqual(r.status, 200, path)
            self.assertIn("default-src 'self'", r.headers.get("Content-Security-Policy", ""))

    def test_pages_in_real_browser(self):
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            self.skipTest("playwright not installed")
        if not os.path.exists("/usr/bin/google-chrome"):
            self.skipTest("chrome not available")
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
            try:
                pg = b.new_page(viewport={"width": 390, "height": 860})
                errors = []
                pg.on("pageerror", lambda e: errors.append(str(e)))
                pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "fonts.g" not in m.text
                      and "Failed to load resource" not in m.text else None)
                pg.goto(self.base + "/"); pg.wait_for_selector("#nav .brand")
                self.assertIn("WONBA", pg.inner_text("#nav"))
                pg.goto(self.base + "/signup"); pg.wait_for_selector("#f")
                pg.fill("input[name=name]", "Browser User"); pg.fill("input[name=email]", "web@example.com")
                pg.fill("input[name=password]", "Webpass123"); pg.fill("input[name=password2]", "Webpass123")
                pg.click("#f button[type=submit]")
                pg.wait_for_url(re.compile(r".*/(workspace|account)$"), timeout=10000)   # workspace page if installed
                pg.goto(self.base + "/account")
                pg.wait_for_function("document.getElementById('acc-email').textContent.includes('web@example.com')")
                pg.wait_for_selector("#sess tr")
                pg.click("#nav .tools button:last-child")                 # sign out
                pg.wait_for_url("**/login", timeout=10000)
                pg.fill("input[name=email]", "web@example.com"); pg.fill("input[name=password]", "wrong-pass1")
                pg.click("#f button[type=submit]"); pg.wait_for_selector(".msg.err")
                pg.fill("input[name=password]", "Webpass123"); pg.click("#f button[type=submit]")
                pg.wait_for_url(re.compile(r".*/(workspace|account)$"), timeout=10000)
                pg.goto(self.base + "/account"); pg.wait_for_selector("#nav .brand")
                pg.click("#nav .tools button:first-child")                # language toggle
                self.assertEqual(pg.get_attribute("html", "dir"), "ltr")
                self.assertEqual(errors, [])
            finally:
                b.close()


if __name__ == "__main__":
    unittest.main()
