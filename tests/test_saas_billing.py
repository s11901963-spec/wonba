"""Billing: real SQLite + real HTTP server. The Moyasar API is a local stand-in server (wire shape only)."""
import base64
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wonba.saas.server import ApiError, serve  # noqa: E402

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
YEAR = time.strftime("%Y")


class MockMoyasar(BaseHTTPRequestHandler):
    """LOCAL STAND-IN for api.moyasar.com/v1/invoices (not the real gateway): same JSON shape for create/fetch."""
    invoices: dict = {}
    auth_seen: list = []

    def log_message(self, *a):
        pass

    def _j(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self.auth_seen.append(self.headers.get("Authorization", ""))
        if self.path != "/v1/invoices":
            return self._j(404, {"message": "not found"})
        iid = str(uuid.uuid4())
        inv = {"id": iid, "status": "initiated", "amount": body["amount"], "currency": body["currency"],
               "description": body.get("description"), "url": f"http://127.0.0.1:{self.server.server_address[1]}/pay/{iid}",
               "callback_url": body.get("callback_url"), "metadata": body.get("metadata", {}), "payments": []}
        self.invoices[iid] = inv
        self._j(201, inv)

    def do_GET(self):
        iid = self.path.rsplit("/", 1)[-1]
        if not self.path.startswith("/v1/invoices/") or iid not in self.invoices:
            return self._j(404, {"message": "not found"})
        self._j(200, self.invoices[iid])


class BillingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wonba-billing-")
        self.app, self.srv = serve(self.tmp, port=0)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.b = self.app.billing
        self.assertIsNotNone(self.b, self.app.module_errors)
        self.uid, self.sess = self._user("ali@example.com")
        self.owner = self.app.auth.ensure_owner("owner@example.com", "Owner12345")["id"]

    def tearDown(self):
        self.srv.shutdown()
        self.app.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _user(self, email):
        u = self.app.auth.register(email, "Passw0rd!", email.split("@")[0])
        s = self.app.auth.login(email, "Passw0rd!", "127.0.0.1", "test")
        return u["id"], s

    def http(self, method, path, body=None, sess=None, csrf=True, raw=False):
        h = {"Content-Type": "application/json"}
        if sess:
            h["Cookie"] = f"wonba_sid={sess['token']}; wonba_csrf={sess['csrf']}"
            if csrf:
                h["X-CSRF"] = sess["csrf"]
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method, headers=h)
        try:
            with OPENER.open(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def pay_manual(self, uid, plan):
        r = self.b.checkout(uid, plan)
        return self.b.confirm_manual_payment(r["payment_id"], self.owner, "bank-ref")

    # ------------------------------------------------------------------ plans & limits
    def test_public_plans_and_seed(self):
        st, r = self.http("GET", "/api/billing/plans")
        self.assertEqual(st, 200)
        self.assertEqual([p["id"] for p in r["plans"]], ["free", "pro"])
        self.assertEqual(r["plans"][1]["price_halalas"], 2500)
        self.assertEqual({p["id"] for p in self.b.plans(include_inactive=True)}, {"free", "pro", "plus", "max"})

    def test_limits_enforced_exactly(self):
        for _ in range(10):
            self.b.check_and_count(self.uid, "task")
        with self.assertRaises(ApiError) as cm:
            self.b.check_and_count(self.uid, "task")
        self.assertEqual((cm.exception.status, cm.exception.code), (402, "limit"))
        self.assertEqual(self.b.usage(self.uid)["today"]["task"], 10)          # the refused call was not counted
        self.b.upsert_plan("free", limits={"tasks_per_day": 100, "tasks_per_month": 12}, actor_id=self.owner)
        self.b.check_and_count(self.uid, "task", 2)
        with self.assertRaises(ApiError):
            self.b.check_and_count(self.uid, "task")                            # month limit 12 reached
        self.b.check_quota(self.uid, "devices", 0)
        with self.assertRaises(ApiError):
            self.b.check_quota(self.uid, "devices", 1)                         # free: 1 device

    # ------------------------------------------------------------------ manual payments
    def test_checkout_manual_confirm_activates_and_raises_limits(self):
        self.app.set_config({"bank_iban": "SA0000000000000000000000", "bank_name": "Test Bank", "bank_account_name": "WONBA"})
        st, r = self.http("POST", "/api/billing/checkout", {"plan_id": "pro"}, self.sess)
        self.assertEqual(st, 200, r)
        self.assertEqual(r["status"], "pending")
        self.assertEqual(r["instructions"]["reference"], r["payment_id"])
        self.assertEqual(self.http("GET", "/api/billing/me", sess=self.sess)[1]["subscription"]["plan_id"], "free")
        st2, again = self.http("POST", "/api/billing/checkout", {"plan_id": "pro"}, self.sess)
        self.assertEqual(again["payment_id"], r["payment_id"])                 # idempotent open checkout
        res = self.b.confirm_manual_payment(r["payment_id"], self.owner, "TRX-1")
        self.assertEqual(res["invoice_no"], f"INV-{YEAR}-000001")
        me = self.http("GET", "/api/billing/me", sess=self.sess)[1]
        self.assertEqual(me["subscription"]["plan_id"], "pro")
        self.assertEqual(me["limits"]["tasks_per_day"], 100)
        with self.assertRaises(ApiError):
            self.b.confirm_manual_payment(r["payment_id"], self.owner)          # cannot confirm twice
        st, inv = self.http("GET", f"/api/billing/invoices/INV-{YEAR}-000001", sess=self.sess)
        self.assertEqual((st, inv["invoice"]["amount_halalas"], inv["invoice"]["vat_halalas"] + inv["invoice"]["subtotal_halalas"]),
                         (200, 2500, 2500))
        other_uid, other = self._user("sara@example.com")
        self.assertEqual(self.http("GET", f"/api/billing/invoices/INV-{YEAR}-000001", sess=other)[0], 404)
        self.pay_manual(other_uid, "pro")
        self.assertTrue(any(p["invoice_no"] == f"INV-{YEAR}-000002" for p in self.b.payments(other_uid)))

    def test_csrf_required(self):
        st, r = self.http("POST", "/api/billing/checkout", {"plan_id": "pro"}, self.sess, csrf=False)
        self.assertEqual((st, r["code"]), (403, "csrf"))
        self.assertEqual(self.http("GET", "/api/billing/me")[0], 401)

    def test_renewal_upgrade_downgrade(self):
        self.b.upsert_plan("plus", active=True, actor_id=self.owner)
        self.pay_manual(self.uid, "pro")
        end1 = self.b.subscription(self.uid)["period_end"]
        self.pay_manual(self.uid, "pro")                                         # renewal adds 30 days
        self.assertAlmostEqual(self.b.subscription(self.uid)["period_end"] - end1, 30 * 86400, delta=5)
        self.pay_manual(self.uid, "plus")                                        # upgrade now with credit days
        s = self.b.subscription(self.uid)
        self.assertEqual(s["plan_id"], "plus")
        self.assertGreater(s["period_end"] - time.time(), 30 * 86400 + 20 * 86400)
        self.pay_manual(self.uid, "pro")                                         # downgrade waits for period end
        s = self.b.subscription(self.uid)
        self.assertEqual((s["plan_id"], s["scheduled"]["plan_id"]), ("plus", "pro"))
        self.app.store.x("UPDATE subscriptions SET period_end=? WHERE user_id=?", (time.time() - 5, self.uid))
        s = self.b.subscription(self.uid)
        self.assertEqual((s["plan_id"], s["status"], s["scheduled"]), ("pro", "active", None))

    def test_expiry_downgrade_and_cancel_at_period_end(self):
        self.pay_manual(self.uid, "pro")
        st, r = self.http("POST", "/api/billing/cancel", {}, self.sess)
        self.assertEqual(st, 200)
        self.assertTrue(r["subscription"]["cancel_at_period_end"])
        self.assertEqual(r["subscription"]["plan_id"], "pro")                    # benefits until period end
        self.assertEqual(self.http("POST", "/api/billing/resume", {}, self.sess)[1]["subscription"]["cancel_at_period_end"], False)
        self.http("POST", "/api/billing/cancel", {}, self.sess)
        self.app.store.x("UPDATE subscriptions SET period_end=? WHERE user_id=?", (time.time() - 1, self.uid))
        me = self.http("GET", "/api/billing/me", sess=self.sess)[1]
        self.assertEqual((me["subscription"]["plan_id"], me["subscription"]["status"]), ("free", "expired"))
        self.assertEqual(me["limits"]["tasks_per_day"], 10)
        self.assertTrue(self.app.store.one("SELECT 1 FROM admin_log WHERE action='subscription_expired'"))

    def test_maintenance_reminder_once(self):
        self.pay_manual(self.uid, "pro")
        self.app.store.x("UPDATE subscriptions SET period_end=? WHERE user_id=?", (time.time() + 86400, self.uid))
        self.assertEqual(self.b.maintenance()["reminders_sent"], 1)
        self.assertEqual(self.b.maintenance()["reminders_sent"], 0)
        self.assertEqual(self.b.stats()["revenue_halalas"], 2500)

    # ------------------------------------------------------------------ Moyasar (local stand-in)
    def test_moyasar_flow_with_local_standin(self):
        mock = ThreadingHTTPServer(("127.0.0.1", 0), MockMoyasar)
        threading.Thread(target=mock.serve_forever, daemon=True).start()
        try:
            self.app.set_config({"payment_provider": "moyasar", "moyasar_api_base": f"http://127.0.0.1:{mock.server_address[1]}/v1"})
            self.app.set_secret("moyasar_secret_key", "sk_test_abc")
            self.app.set_secret("moyasar_webhook_secret", "whsec_123")
            st, r = self.http("POST", "/api/billing/checkout", {"plan_id": "pro"}, self.sess)
            self.assertEqual(st, 200, r)
            self.assertIn("/pay/", r["checkout_url"])
            self.assertEqual(MockMoyasar.auth_seen[-1], "Basic " + base64.b64encode(b"sk_test_abc:").decode())
            pay = self.b.payment(r["payment_id"])
            hook = {"type": "payment_paid", "secret_token": "whsec_123",
                    "data": {"id": "p_1", "status": "paid", "amount": 2500, "currency": "SAR", "invoice_id": pay["provider_ref"]}}
            st, bad = self.http("POST", "/api/billing/webhook/moyasar", {**hook, "secret_token": "wrong"})
            self.assertEqual((st, bad["code"]), (401, "bad_webhook"))
            st, w = self.http("POST", "/api/billing/webhook/moyasar", hook)      # body says paid, API says initiated
            self.assertEqual((st, w["status"]), (200, "pending"))
            self.assertEqual(self.b.subscription(self.uid)["plan_id"], "free")
            MockMoyasar.invoices[pay["provider_ref"]].update(
                status="paid", payments=[{"id": "p_1", "status": "paid", "amount": 2500, "currency": "SAR"}])
            st, w = self.http("POST", "/api/billing/webhook/moyasar", hook)
            self.assertEqual(w["status"], "paid")
            self.assertEqual(self.b.subscription(self.uid)["plan_id"], "pro")
            end = self.b.subscription(self.uid)["period_end"]
            self.http("POST", "/api/billing/webhook/moyasar", hook)                # replay: exactly once
            self.assertEqual(self.b.subscription(self.uid)["period_end"], end)
            self.assertEqual(self.app.store.one("SELECT COUNT(*) c FROM invoices")["c"], 1)
            self.assertEqual(self.http("GET", f"/api/billing/return?payment={pay['id']}", sess=self.sess)[1]["status"], "paid")
            # amount mismatch is refused
            self.b.upsert_plan("plus", active=True, actor_id=self.owner)
            r2 = self.http("POST", "/api/billing/checkout", {"plan_id": "plus"}, self.sess)[1]
            p2 = self.b.payment(r2["payment_id"])
            MockMoyasar.invoices[p2["provider_ref"]].update(
                status="paid", payments=[{"id": "p_2", "status": "paid", "amount": 100, "currency": "SAR"}])
            self.assertEqual(self.b.sync_payment(p2["id"])["status"], "failed")
            self.assertEqual(self.b.subscription(self.uid)["plan_id"], "pro")
            _, stranger = self._user("x@example.com")
            self.assertEqual(self.http("GET", f"/api/billing/return?payment={pay['id']}", sess=stranger)[0], 404)
        finally:
            mock.shutdown()

    def test_moyasar_without_key_is_unavailable_not_faked(self):
        self.app.set_config({"payment_provider": "moyasar", "moyasar_api_base": "http://127.0.0.1:9/v1"})
        st, r = self.http("POST", "/api/billing/checkout", {"plan_id": "pro"}, self.sess)
        self.assertEqual((st, r["code"]), (503, "payment_unavailable"))
        self.assertEqual(self.b.payments(self.uid)[0]["status"], "failed")

    def test_owner_routes(self):
        _, owner_sess = None, self.app.auth.login("owner@example.com", "Owner12345", "127.0.0.1", "t")
        r = self.b.checkout(self.uid, "pro")
        self.assertEqual(self.http("POST", f"/api/billing/owner/payments/{r['payment_id']}/confirm", {}, self.sess)[0], 403)
        st, res = self.http("POST", f"/api/billing/owner/payments/{r['payment_id']}/confirm", {"reference": "T1"}, owner_sess)
        self.assertEqual((st, res["status"]), (200, "paid"))
        st, p = self.http("POST", "/api/billing/owner/plans", {"id": "max", "active": True, "price_sar": 99}, owner_sess)
        self.assertEqual((st, p["plan"]["price_halalas"], p["plan"]["active"]), (200, 9900, True))
        self.assertEqual(self.http("GET", "/api/billing/owner/stats", sess=owner_sess)[1]["revenue_sar"], "25.00")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(Path("/usr/bin/google-chrome").exists(), "needs Chrome")
class BillingPageTests(unittest.TestCase):
    def test_page_renders_real_data_and_checkout(self):
        from playwright.sync_api import sync_playwright
        tmp = tempfile.mkdtemp(prefix="wonba-billing-ui-")
        app, srv = serve(tmp, port=0)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            app.auth.register("ui@example.com", "Passw0rd!", "UI")
            s = app.auth.login("ui@example.com", "Passw0rd!", "127.0.0.1", "t")
            with sync_playwright() as p:
                b = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
                ctx = b.new_context()
                ctx.add_cookies([{"name": "wonba_sid", "value": s["token"], "url": base},
                                 {"name": "wonba_csrf", "value": s["csrf"], "url": base}])
                pg = ctx.new_page()
                errs = []
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.goto(base + "/billing")
                pg.wait_for_selector("#plans article")
                self.assertEqual(pg.locator("#plans article").count(), 2)
                self.assertIn("25.00", pg.inner_text("#plans"))
                pg.locator("#plans article").nth(1).locator("button").click()
                pg.wait_for_selector("#pendInfo table")
                self.assertEqual(errs, [])
                b.close()
            self.assertEqual(app.billing.payments(app.store.one("SELECT id FROM users")["id"])[0]["status"], "pending")
        finally:
            srv.shutdown()
            app.store.close()
            shutil.rmtree(tmp, ignore_errors=True)
