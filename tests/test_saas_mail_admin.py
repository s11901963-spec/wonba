"""SaaS email + owner dashboard: real SMTP over TCP, real HTTP API, real SQLite rows."""
import base64
import email
import email.policy
import json
import os
import shutil
import socketserver
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from helpers import ROOT  # noqa: F401  (puts the project on sys.path)
from wonba.saas.mailer import TEMPLATES
from wonba.saas.server import serve

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _SMTPHandler(socketserver.StreamRequestHandler):
    """Minimal real SMTP server (RFC 5321 subset) used as the receiving side in tests."""

    def handle(self):
        def w(line):
            self.wfile.write((line + "\r\n").encode())
            self.wfile.flush()
        w("220 wonba-test ESMTP")
        mail = {"from": "", "rcpt": [], "auth": None}
        while True:
            raw = self.rfile.readline()
            if not raw:
                break
            cmd = raw.decode("utf-8", "replace").strip()
            up = cmd.upper()
            if up.startswith("EHLO"):
                w("250-wonba-test")
                w("250-AUTH PLAIN")
                w("250 8BITMIME")
            elif up.startswith("HELO"):
                w("250 wonba-test")
            elif up.startswith("AUTH PLAIN"):
                parts = cmd.split(" ", 2)
                data = parts[2] if len(parts) == 3 else (w("334 ") or self.rfile.readline().decode().strip())
                mail["auth"] = base64.b64decode(data).split(b"\0")
                w("235 2.7.0 authenticated")
            elif up.startswith("MAIL FROM"):
                mail["from"] = cmd[10:]
                w("250 ok")
            elif up.startswith("RCPT TO"):
                mail["rcpt"].append(cmd[8:])
                w("250 ok")
            elif up == "DATA":
                w("354 end with <CRLF>.<CRLF>")
                buf = b""
                while True:
                    line = self.rfile.readline()
                    if not line or line in (b".\r\n", b".\n"):
                        break
                    buf += line[1:] if line.startswith(b"..") else line
                self.server.messages.append({**mail, "data": buf})
                w("250 queued")
            elif up == "QUIT":
                w("221 bye")
                break
            elif up in ("RSET", "NOOP"):
                w("250 ok")
            else:
                w("502 not implemented")


class _SMTPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _parse(m):
    return email.message_from_bytes(m["data"], policy=email.policy.default)


def call(base, method, path, body=None, sess=None, csrf=True):
    headers = {}
    if sess:
        headers["Cookie"] = f"wonba_sid={sess['token']}; wonba_csrf={sess['csrf']}"
        if csrf and method == "POST":
            headers["X-CSRF"] = sess["csrf"]
    data = None
    if method == "POST":
        data = json.dumps(body or {}).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        r = OPENER.open(req, timeout=15)
        raw = r.read().decode()
        return r.status, json.loads(raw), raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        return e.code, (json.loads(raw) if raw.startswith("{") else {}), raw


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.smtp = _SMTPServer(("127.0.0.1", 0), _SMTPHandler)
        cls.smtp.messages = []
        threading.Thread(target=cls.smtp.serve_forever, daemon=True).start()
        cls.tmp = tempfile.mkdtemp(prefix="wonba-saas-")
        cls.app, cls.srv = serve(cls.tmp, port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.app.set_config({"smtp_host": "127.0.0.1", "smtp_port": cls.smtp.server_address[1], "smtp_security": "none",
                            "smtp_user": "mailer@wonba.test", "smtp_from": "WONBA <noreply@wonba.test>"})
        cls.app.set_secret("smtp_password", "smtp-pass-123")
        a = cls.app.auth
        a.ensure_owner("owner@wonba.test", "Owner12345")
        for em in ("admin@wonba.test", "admin2@wonba.test", "user@wonba.test", "user2@wonba.test"):
            a.register(em, "Passw0rd1", em.split("@")[0])
        for em in ("admin@wonba.test", "admin2@wonba.test"):
            cls.app.store.x("UPDATE users SET role='admin' WHERE email=?", (em,))
        cls.ids = {r["email"]: r["id"] for r in cls.app.store.q("SELECT id, email FROM users")}
        cls.owner = a.login("owner@wonba.test", "Owner12345", "10.0.0.1")
        cls.admin = a.login("admin@wonba.test", "Passw0rd1", "10.0.0.2")
        cls.user = a.login("user@wonba.test", "Passw0rd1", "10.0.0.3")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.smtp.shutdown()
        cls.app.store.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)


class MailerTests(_Base):
    def test_templates_render_in_both_languages(self):
        ctx = {"name": "<script>x</script>سامي", "link": "https://w.test/verify?token=abc", "event": "login", "plan": "Pro",
               "status": "active", "period_end": time.time() + 86400, "amount_halalas": 2500, "reference": "R1",
               "invoice_no": "INV-7", "date": time.time()}
        m = self.app.mailer
        for t in TEMPLATES:
            for loc in ("ar", "en"):
                subj, text, html = m.render(t, ctx, loc)
                self.assertTrue(subj and text, (t, loc))
                self.assertIn(f'dir="{"rtl" if loc == "ar" else "ltr"}"', html)
                self.assertNotIn("<script>x", html)
        self.assertIn("25.00", m.render("payment", ctx, "ar")[1])
        self.assertIn("https://w.test/verify?token=abc", m.render("verify", ctx, "en")[2])

    def test_real_smtp_delivery_arabic_and_english(self):
        self.smtp.messages.clear()
        r1 = self.app.mailer.send_template("user@wonba.test", "verify", {"name": "سامي", "link": "https://w.test/v?t=1"}, "ar")
        r2 = self.app.mailer.send_template("user@wonba.test", "invoice", {"invoice_no": "INV-9", "amount_halalas": 2500,
                                                                          "plan": "Pro", "date": time.time()}, "en")
        self.assertEqual((r1["status"], r2["status"]), ("sent", "sent"), (r1, r2))
        self.assertEqual(len(self.smtp.messages), 2)
        ar, en = _parse(self.smtp.messages[0]), _parse(self.smtp.messages[1])
        self.assertEqual(ar["Subject"], "تأكيد بريدك الإلكتروني في WONBA")
        self.assertIn("https://w.test/v?t=1", ar.get_body(("plain",)).get_content())
        self.assertIn("rtl", ar.get_body(("html",)).get_content())
        self.assertEqual(en["Subject"], "Your WONBA invoice INV-9")
        self.assertEqual(self.smtp.messages[0]["auth"][1:], [b"mailer@wonba.test", b"smtp-pass-123"])
        rows = self.app.store.q("SELECT status FROM outbox WHERE id IN (?,?)", (r1["outbox_id"], r2["outbox_id"]))
        self.assertEqual({r["status"] for r in rows}, {"sent"})

    def test_registration_emails_are_really_sent(self):
        self.smtp.messages.clear()
        self.app.auth.register("new@wonba.test", "Passw0rd1", "جديد")
        subjects = {_parse(m)["Subject"] for m in self.smtp.messages}
        self.assertIn("مرحباً بك في WONBA", subjects)
        self.assertIn("تأكيد بريدك الإلكتروني في WONBA", subjects)

    def test_not_configured_and_failed_are_recorded_honestly(self):
        tmp = tempfile.mkdtemp()
        try:
            app, srv = serve(tmp, port=0)
            r = app.mailer.send_template("x@wonba.test", "welcome", {"name": "x"})
            self.assertEqual((r["ok"], r["status"]), (False, "not_configured"))
            app.set_config({"smtp_host": "127.0.0.1", "smtp_port": 9, "smtp_security": "none", "smtp_from": "a@wonba.test"})
            r = app.mailer.send("x@wonba.test", "s", "t")
            self.assertEqual((r["ok"], r["status"]), (False, "failed"))
            self.assertTrue(r["error"])
            self.assertEqual(app.mailer.send("bad\r\nBcc: y@z.com", "s", "t")["status"], "failed")
            st = [x["status"] for x in app.store.q("SELECT status FROM outbox ORDER BY id")]
            self.assertEqual(st, ["not_configured", "failed", "failed"])
            srv.shutdown()
            app.store.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AdminApiTests(_Base):
    def test_rbac(self):
        b = self.base
        self.assertEqual(call(b, "GET", "/api/admin/stats")[0], 401)
        self.assertEqual(call(b, "GET", "/api/admin/stats", sess=self.user)[0], 403)
        self.assertEqual(call(b, "GET", "/api/admin/stats", sess=self.admin)[0], 200)
        self.assertEqual(call(b, "GET", "/api/admin/stats", sess=self.owner)[0], 200)
        self.assertEqual(call(b, "GET", "/api/admin/settings", sess=self.admin)[0], 403)
        self.assertEqual(call(b, "GET", "/api/admin/models", sess=self.admin)[0], 403)
        uid = self.ids["user2@wonba.test"]
        self.assertEqual(call(b, "POST", f"/api/admin/users/{uid}/role", {"role": "admin"}, self.admin)[0], 403)
        self.assertEqual(call(b, "POST", f"/api/admin/users/{uid}/role", {"role": "admin"}, self.owner, csrf=False)[1]["code"], "csrf")
        st, j, _ = call(b, "POST", f"/api/admin/users/{uid}/role", {"role": "admin"}, self.owner)
        self.assertEqual((st, j["role"]), (200, "admin"))
        self.assertEqual(self.app.store.one("SELECT role FROM users WHERE id=?", (uid,))["role"], "admin")
        call(b, "POST", f"/api/admin/users/{uid}/role", {"role": "user"}, self.owner)
        self.assertEqual(call(b, "POST", f"/api/admin/users/{self.ids['owner@wonba.test']}/role", {"role": "user"}, self.owner)[0], 400)

    def test_suspend_logged_and_enforced(self):
        b, uid = self.base, self.ids["user@wonba.test"]
        sess = self.app.auth.login("user@wonba.test", "Passw0rd1", "10.0.0.9")
        st, j, _ = call(b, "POST", f"/api/admin/users/{uid}/suspend", {"reason": "spam"}, self.admin)
        self.assertEqual((st, j["status"]), (200, "suspended"))
        self.assertIsNone(self.app.auth.session(sess["token"]))                       # logged out everywhere
        self.assertEqual(call(b, "GET", "/api/admin/stats", sess=sess)[0], 401)
        self.assertEqual(call(b, "POST", f"/api/admin/users/{self.ids['owner@wonba.test']}/suspend", {}, self.admin)[0], 403)
        self.assertEqual(call(b, "POST", f"/api/admin/users/{self.ids['admin2@wonba.test']}/suspend", {}, self.admin)[0], 403)
        logs = call(b, "GET", "/api/admin/logs?action=user_suspend", sess=self.admin)[1]["logs"]
        self.assertTrue(any(l["target"] == str(uid) and l["actor_id"] == self.ids["admin@wonba.test"] for l in logs))
        self.assertEqual(call(b, "POST", f"/api/admin/users/{uid}/unsuspend", {}, self.admin)[1]["status"], "active")
        self.assertEqual(self.app.store.one("SELECT status FROM users WHERE id=?", (uid,))["status"], "active")
        users = call(b, "GET", "/api/admin/users?q=user%40wonba", sess=self.admin)[1]
        self.assertEqual([u["email"] for u in users["users"]], ["user@wonba.test"])

    def test_secrets_never_returned(self):
        b = self.base
        secrets = {"smtp_password": "SMTP-SECRET-XYZ", "payment_secret_key": "sk_live_SECRET123",
                   "payment_webhook_secret": "whsec_SECRET456"}
        st, j, raw = call(b, "POST", "/api/admin/settings", {**secrets, "smtp_host": "127.0.0.1", "smtp_port": self.smtp.server_address[1],
                                                             "smtp_security": "none", "owner_email": "boss@wonba.test",
                                                             "payment_provider": "manual"}, self.owner)
        self.assertEqual(st, 200, raw)
        self.assertTrue(all(j["secrets_set"].values()))
        st, j2, raw2 = call(b, "GET", "/api/admin/settings", sess=self.owner)
        self.assertEqual(j2["settings"]["owner_email"], "boss@wonba.test")
        st, _, raw3 = call(b, "POST", "/api/admin/models", {"id": "core", "kind": "openai", "base_url": "https://api.openai.com/v1",
                                                             "model": "gpt-x", "api_key": "MODEL-KEY-777", "default": True}, self.owner)
        st, j4, raw4 = call(b, "GET", "/api/admin/models", sess=self.owner)
        self.assertTrue(j4["models"][0]["key_set"])
        raw5 = call(b, "GET", "/api/admin/logs", sess=self.owner)[2]
        cfg = open(os.path.join(self.tmp, "saas_config.json"), encoding="utf-8").read()
        for blob in (raw, raw2, raw3, raw4, raw5, cfg):
            for s in list(secrets.values()) + ["MODEL-KEY-777"]:
                self.assertNotIn(s, blob)
        self.assertEqual(self.app.secret("payment_secret_key"), "sk_live_SECRET123")
        if os.name == "posix":
            self.assertEqual(os.stat(os.path.join(self.tmp, "saas_secrets.json")).st_mode & 0o777, 0o600)
        self.app.set_secret("smtp_password", "smtp-pass-123")
        self.assertEqual(call(b, "POST", "/api/admin/settings", {"unknown": 1}, self.owner)[0], 400)

    def test_test_email_endpoint_sends_for_real(self):
        self.smtp.messages.clear()
        st, j, _ = call(self.base, "POST", "/api/admin/test-email", {"to": "ops@wonba.test"}, self.owner)
        self.assertEqual((st, j["result"]["status"]), (200, "sent"))
        self.assertIn("ops@wonba.test", self.smtp.messages[-1]["rcpt"][0])
        out = call(self.base, "GET", "/api/admin/outbox", sess=self.admin)[1]["outbox"]
        self.assertEqual(out[0]["template"], "test")

    def test_plans_and_payments_through_billing(self):
        st, j, _ = call(self.base, "GET", "/api/admin/plans", sess=self.admin)
        if self.app.billing is None:
            self.assertEqual(st, 503)
            self.assertEqual(call(self.base, "POST", "/api/admin/payments/x/confirm", {}, self.admin)[0], 503)
        else:
            self.assertEqual(st, 200)
            self.assertIsInstance(j["plans"], list)


class StatsTests(unittest.TestCase):
    """Stats are compared with rows inserted directly into a fresh database."""

    def test_stats_match_rows(self):
        tmp = tempfile.mkdtemp()
        try:
            app, srv = serve(tmp, port=0)
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            db, now = app.store, time.time()
            t = time.localtime()
            ms = time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))
            app.auth.ensure_owner("o@wonba.test", "Owner12345")
            owner = app.auth.login("o@wonba.test", "Owner12345", "1.1.1.1")
            ins = "INSERT INTO users(email, name, pw_hash, role, status, created, last_login) VALUES(?,?,?,?,?,?,?)"
            u2 = db.x(ins, ("u2@x.co", "u2", "", "user", "active", now, now - 10 * 86400)).lastrowid
            u3 = db.x(ins, ("u3@x.co", "u3", "", "user", "active", now - 60 * 86400, now - 40 * 86400)).lastrowid
            u4 = db.x(ins, ("u4@x.co", "u4", "", "user", "suspended", now, now)).lastrowid
            db.x(ins, ("u5@x.co", "u5", "", "user", "deleted", now, now))
            u6 = db.x(ins, ("u6@x.co", "u6", "", "user", "active", now, now - 86400)).lastrowid
            db.x("INSERT OR REPLACE INTO plans(id, name_ar, name_en, price_halalas, limits, features) VALUES('free','مجاني','Free',0,'{}','[]')")
            db.x("INSERT OR REPLACE INTO plans(id, name_ar, name_en, price_halalas, limits, features) VALUES('pro','احترافي','Pro',2500,'{}','[]')")
            sub = "INSERT INTO subscriptions(user_id, plan_id, status, period_start, period_end, cancel_at_period_end, updated) VALUES(?,?,?,?,?,?,?)"
            db.x(sub, (u2, "pro", "active", now, now + 20 * 86400, 0, now))
            db.x(sub, (u3, "free", "active", now, None, 0, now))
            db.x(sub, (u4, "pro", "canceled", now - 40 * 86400, now - 10 * 86400, 0, now))
            db.x(sub, (u6, "pro", "active", now, now + 30 * 86400, 0, now))
            pay = "INSERT INTO payments(id, user_id, plan_id, amount_halalas, status, provider, created, paid_at) VALUES(?,?,?,?,?,?,?,?)"
            db.x(pay, ("p1", u2, "pro", 2500, "paid", "manual", ms - 10 * 86400, ms - 10 * 86400))
            db.x(pay, ("p2", u2, "pro", 2500, "paid", "manual", now, now))
            db.x(pay, ("p3", u6, "pro", 2500, "paid", "manual", now, now))
            db.x(pay, ("p4", u3, "pro", 2500, "failed", "manual", now, None))
            db.x("INSERT INTO devices(id, user_id, name, revoked, created) VALUES('d1', ?, 'pc', 0, ?)", (u2, now))
            db.x("INSERT INTO devices(id, user_id, name, revoked, created) VALUES('d2', ?, 'pc', 1, ?)", (u2, now))
            db.x("INSERT INTO outbox(ts, to_addr, subject, template, status) VALUES(?, 'a@x.co', 's', 't', 'failed')", (now,))
            db.x("INSERT INTO outbox(ts, to_addr, subject, template, status) VALUES(?, 'a@x.co', 's', 't', 'sent')", (now,))
            st, s, raw = call(base, "GET", "/api/admin/stats", sess=owner)
            self.assertEqual(st, 200, raw)
            expected = {"users_total": 5, "users_active_30d": 3, "users_suspended": 1, "users_registered_month": 4,
                        "paid_users": 2, "free_users": 3, "revenue_month_halalas": 5000, "revenue_month_sar": 50.0,
                        "new_subscriptions_month": 1, "canceled_subscriptions_month": 1, "failed_payments_month": 1,
                        "devices_active": 1, "emails_failed_month": 1}
            self.assertEqual({k: s[k] for k in expected}, expected)
            srv.shutdown()
            app.store.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AdminPageTests(_Base):
    @staticmethod
    def _wait(pred, timeout=10):
        end = time.time() + timeout          # polled from Python: the page CSP forbids eval-based waits
        while time.time() < end:
            if pred():
                return
            time.sleep(0.1)
        raise AssertionError("condition not met in time")

    def test_dashboard_page_in_real_browser(self):
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            self.skipTest("playwright not installed")
        if not os.path.exists("/usr/bin/google-chrome"):
            self.skipTest("no Chrome")
        with sync_playwright() as p:
            br = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
            ctx = br.new_context()
            ctx.add_cookies([{"name": "wonba_sid", "value": self.owner["token"], "url": self.base},
                             {"name": "wonba_csrf", "value": self.owner["csrf"], "url": self.base}])
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.base + "/admin")
            pg.wait_for_selector("#st-users_total")
            total = self.app.store.one("SELECT count(*) c FROM users WHERE status != 'deleted'")["c"]
            self.assertEqual(pg.inner_text("#st-users_total"), str(total))
            pg.click("#tabs button[data-p=users]")
            pg.wait_for_selector("#urows tr")
            self.assertGreaterEqual(pg.locator("#urows tr").count(), 4)
            pg.click("#tabs button[data-p=settings]")
            self._wait(lambda: pg.inner_text("#k_smtp_password").strip())
            pg.fill("#tm_to", "browser@wonba.test")
            n = len(self.smtp.messages)
            pg.click("#testMail button")
            self._wait(lambda: pg.inner_text("#tm_res").startswith("sent"))
            self.assertEqual(len(self.smtp.messages), n + 1)
            pg.click("#lang")
            self.assertEqual(pg.inner_text("#tabs button[data-p=users]"), "Users")
            self.assertEqual(errors, [])
            br.close()


if __name__ == "__main__":
    unittest.main()
