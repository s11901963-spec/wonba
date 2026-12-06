"""Billing in Saudi Riyals: plans, subscriptions, real usage limits, payments (Manual / Moyasar), invoices.

Rules: prices are integers in halalas (1 SAR = 100). Card data is never received or stored (hosted payment pages
only). A payment becomes "paid" only after the provider confirms it (owner confirmation for bank transfers,
server-side API check for Moyasar) - a webhook body or a redirect alone never activates anything.
"""
from __future__ import annotations

import base64
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from .server import ApiError

PERIOD = 30 * 86400
REMIND_BEFORE = 3 * 86400
UNLIMITED = None

SEED_PLANS = [
    # id, name_ar, name_en, price_halalas, limits, features, active, sort
    ("free", "المجانية", "Free", 0, {"tasks_per_day": 10, "tasks_per_month": 100, "devices": 1},
     {"local_models": True, "cloud_models": False, "auto_skills": True, "priority": 0, "pro_features": False}, 1, 0),
    ("pro", "الاحترافية", "Pro", 2500, {"tasks_per_day": 100, "tasks_per_month": 2000, "devices": 3},
     {"local_models": True, "cloud_models": True, "auto_skills": True, "priority": 1, "pro_features": False}, 1, 1),
    ("plus", "المتقدمة", "Plus", 5000, {"tasks_per_day": 300, "tasks_per_month": 6000, "devices": 5},
     {"local_models": True, "cloud_models": True, "auto_skills": True, "priority": 2, "pro_features": True}, 0, 2),
    ("max", "القصوى", "Max", 10000, {"tasks_per_day": 1000, "tasks_per_month": 20000, "devices": 10},
     {"local_models": True, "cloud_models": True, "auto_skills": True, "priority": 3, "pro_features": True}, 0, 3),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices(no TEXT PRIMARY KEY, year INTEGER, seq INTEGER, payment_id TEXT UNIQUE,
  user_id INTEGER, plan_id TEXT, amount_halalas INTEGER, vat_halalas INTEGER, issued REAL, data TEXT);
CREATE TABLE IF NOT EXISTS billing_scheduled(user_id INTEGER PRIMARY KEY, plan_id TEXT, payment_id TEXT, starts_at REAL);
CREATE TABLE IF NOT EXISTS billing_notices(user_id INTEGER, period_end REAL, kind TEXT,
  PRIMARY KEY(user_id, period_end, kind));
"""


def sar(halalas: int) -> str:
    return f"{(halalas or 0) / 100:.2f}"


def _limit_keys(kind: str) -> tuple[str, str]:
    base = kind if kind.endswith("s") else kind + "s"
    return f"{base}_per_day", f"{base}_per_month"


# ------------------------------------------------------------------------------------------- providers
class ManualProvider:
    """Bank transfer: the customer transfers with the payment reference; the owner confirms receipt."""
    name = "manual"

    def __init__(self, billing):
        self.b = billing

    def create(self, pay: dict, user: dict, plan: dict) -> dict:
        cfg = self.b.app.config()
        return {"instructions": {
            "method": "bank_transfer", "reference": pay["id"], "amount_sar": sar(pay["amount_halalas"]), "currency": "SAR",
            "bank_name": cfg.get("bank_name", ""), "account_name": cfg.get("bank_account_name", ""),
            "iban": cfg.get("bank_iban", ""),
            "note": "اكتب رقم المرجع في وصف التحويل؛ يُفعَّل الاشتراك بعد تأكيد المالك لاستلام المبلغ."}}

    def fetch(self, pay: dict) -> dict:
        return {"status": "pending", "reason": "awaiting owner confirmation"}


class MoyasarProvider:
    """Moyasar hosted invoices (https://moyasar.com). Secret key from app.secret('moyasar_secret_key')."""
    name = "moyasar"

    def __init__(self, billing):
        self.b = billing

    @property
    def api(self) -> str:
        return (self.b.app.config().get("moyasar_api_base") or "https://api.moyasar.com/v1").rstrip("/")

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        key = self.b.app.secret("moyasar_secret_key")
        if not key:
            raise ApiError(503, "payment_unavailable", "بوابة الدفع غير مهيأة بعد (مفتاح Moyasar مفقود)")
        url = self.api + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Basic " + base64.b64encode(f"{key}:".encode()).decode(),
            "Content-Type": "application/json", "Accept": "application/json"})
        host = urllib.parse.urlsplit(url).hostname or ""
        opener = (urllib.request.build_opener(urllib.request.ProxyHandler({}))
                  if host in ("127.0.0.1", "localhost") else urllib.request.build_opener())
        try:
            with opener.open(req, timeout=30) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise ApiError(502, "provider_error", f"Moyasar {e.code}: {detail}")
        except urllib.error.URLError as e:
            raise ApiError(502, "provider_unreachable", f"تعذر الاتصال ببوابة الدفع: {e.reason}")

    def create(self, pay: dict, user: dict, plan: dict) -> dict:
        base = self.b.app.base_url
        inv = self._call("POST", "/invoices", {
            "amount": pay["amount_halalas"], "currency": "SAR",
            "description": f"WONBA {plan['name_en']} – {pay['id']}",
            "callback_url": f"{base}/api/billing/webhook/moyasar",
            "success_url": f"{base}/billing?payment={pay['id']}",
            "back_url": f"{base}/billing",
            "metadata": {"payment_id": pay["id"], "user_id": str(user["id"])}})
        if not inv.get("id") or not inv.get("url"):
            raise ApiError(502, "provider_error", "رد غير متوقع من بوابة الدفع")
        return {"checkout_url": inv["url"], "provider_ref": inv["id"]}

    def fetch(self, pay: dict) -> dict:
        if not pay.get("provider_ref"):
            return {"status": "pending", "reason": "no provider reference"}
        inv = self._call("GET", f"/invoices/{urllib.parse.quote(pay['provider_ref'])}")
        st = (inv.get("status") or "").lower()
        paid = [p for p in inv.get("payments") or [] if (p.get("status") or "").lower() in ("paid", "captured")]
        if st == "paid" or paid:
            amount = int(paid[0].get("amount", inv.get("amount", 0)) if paid else inv.get("amount", 0))
            cur = (paid[0].get("currency") if paid else inv.get("currency")) or ""
            return {"status": "paid", "amount": amount, "currency": cur.upper(),
                    "provider_payment": paid[0].get("id", "") if paid else ""}
        if st in ("failed", "canceled", "cancelled", "expired", "voided"):
            return {"status": "failed", "reason": f"moyasar invoice {st}"}
        return {"status": "pending", "reason": f"moyasar invoice {st or 'unknown'}"}

    def verify_webhook(self, body: dict) -> bool | None:
        """True/False when the body carries Moyasar's secret_token; None when it carries none (callback hint)."""
        tok = body.get("secret_token")
        if tok is None:
            return None
        want = self.b.app.secret("moyasar_webhook_secret")
        return bool(want) and hmac.compare_digest(str(tok), want)


PROVIDERS = {"manual": ManualProvider, "moyasar": MoyasarProvider}


# ------------------------------------------------------------------------------------------- billing
class Billing:
    def __init__(self, app):
        self.app, self.db = app, app.store
        with self.db.lock:
            self.db.conn.executescript(SCHEMA)
            for pid, ar, en, price, limits, feats, active, sort in SEED_PLANS:
                self.db.x("INSERT OR IGNORE INTO plans(id, name_ar, name_en, price_halalas, interval, limits, features, "
                          "active, sort) VALUES(?,?,?,?,?,?,?,?,?)",
                          (pid, ar, en, price, "month", json.dumps(limits), json.dumps(feats), active, sort))

    # ---------------------------------------------------------------- plans
    @staticmethod
    def _plan_row(r: dict | None) -> dict | None:
        if not r:
            return None
        return {**r, "limits": json.loads(r["limits"] or "{}"), "features": json.loads(r["features"] or "{}"),
                "active": bool(r["active"]), "price_sar": sar(r["price_halalas"])}

    def plans(self, include_inactive: bool = False) -> list[dict]:
        rows = self.db.q("SELECT * FROM plans" + ("" if include_inactive else " WHERE active=1") + " ORDER BY sort, price_halalas")
        return [self._plan_row(r) for r in rows]

    def plan(self, pid: str) -> dict | None:
        return self._plan_row(self.db.one("SELECT * FROM plans WHERE id=?", (pid,)))

    def upsert_plan(self, pid: str, name_ar: str | None = None, name_en: str | None = None, price_halalas: int | None = None,
                    limits: dict | None = None, features: dict | None = None, active: bool | None = None,
                    sort: int | None = None, actor_id=None) -> dict:
        if not pid or not all(c.isalnum() or c in "-_" for c in pid):
            raise ApiError(400, "bad_plan", "معرّف الباقة غير صالح")
        cur = self.plan(pid)
        if pid == "free" and price_halalas not in (None, 0):
            raise ApiError(400, "bad_plan", "الباقة المجانية سعرها صفر")
        if price_halalas is not None and (int(price_halalas) < 0 or int(price_halalas) > 10_000_000):
            raise ApiError(400, "bad_price", "السعر غير صالح")
        if pid == "free" and active is False:
            raise ApiError(400, "bad_plan", "لا يمكن إيقاف الباقة المجانية")
        new = {"name_ar": name_ar if name_ar is not None else (cur or {}).get("name_ar", pid),
               "name_en": name_en if name_en is not None else (cur or {}).get("name_en", pid),
               "price_halalas": int(price_halalas) if price_halalas is not None else (cur or {}).get("price_halalas", 0),
               "limits": {**((cur or {}).get("limits") or {}), **(limits or {})},
               "features": {**((cur or {}).get("features") or {}), **(features or {})},
               "active": bool(active) if active is not None else (cur or {}).get("active", False),
               "sort": int(sort) if sort is not None else (cur or {}).get("sort", 9)}
        for k, v in new["limits"].items():
            if v is not None and (not isinstance(v, int) or isinstance(v, bool)):
                raise ApiError(400, "bad_limit", f"الحد {k} يجب أن يكون عدداً صحيحاً (أو -1 بلا حد)")
        self.db.x("INSERT INTO plans(id, name_ar, name_en, price_halalas, interval, limits, features, active, sort) "
                  "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name_ar=excluded.name_ar, "
                  "name_en=excluded.name_en, price_halalas=excluded.price_halalas, limits=excluded.limits, "
                  "features=excluded.features, active=excluded.active, sort=excluded.sort",
                  (pid, new["name_ar"], new["name_en"], new["price_halalas"], "month", json.dumps(new["limits"]),
                   json.dumps(new["features"]), int(new["active"]), new["sort"]))
        self.db.admin_log(actor_id, "plan_upsert", pid, new)
        return self.plan(pid)

    # ---------------------------------------------------------------- subscriptions
    def _user(self, uid: int) -> dict:
        u = self.db.one("SELECT id, email, name, locale FROM users WHERE id=?", (uid,))
        if not u:
            raise ApiError(404, "no_user", "المستخدم غير موجود")
        return u

    def subscription(self, uid: int) -> dict:
        """The effective subscription; expired paid periods are resolved here (scheduled change or downgrade)."""
        now = time.time()
        with self.db.lock:
            row = self.db.one("SELECT * FROM subscriptions WHERE user_id=?", (uid,))
            if row and row["plan_id"] != "free" and (row["period_end"] or 0) <= now:
                sched = self.db.one("SELECT * FROM billing_scheduled WHERE user_id=?", (uid,))
                if sched and not row["cancel_at_period_end"]:
                    start = row["period_end"] or now
                    self._set_sub(uid, sched["plan_id"], "active", start, start + PERIOD, 0, row["provider"], sched["payment_id"])
                    self.db.x("DELETE FROM billing_scheduled WHERE user_id=?", (uid,))
                    self.db.admin_log(None, "subscription_scheduled_start", uid, {"plan": sched["plan_id"]})
                    self._mail(uid, "subscription", {"event": "started", "plan": self.plan(sched["plan_id"])["name_ar"]})
                else:
                    old = row["plan_id"]
                    self._set_sub(uid, "free", "expired", now, None, 0, row["provider"], row["provider_ref"])
                    self.db.x("DELETE FROM billing_scheduled WHERE user_id=?", (uid,))
                    self.db.admin_log(None, "subscription_expired", uid, {"plan": old})
                    self._mail(uid, "expiry", {"event": "expired", "plan": (self.plan(old) or {}).get("name_ar", old)})
                row = self.db.one("SELECT * FROM subscriptions WHERE user_id=?", (uid,))
        if not row:
            row = {"user_id": uid, "plan_id": "free", "status": "active", "period_start": None, "period_end": None,
                   "cancel_at_period_end": 0, "provider": None, "provider_ref": None, "updated": None}
        sched = self.db.one("SELECT plan_id, starts_at FROM billing_scheduled WHERE user_id=?", (uid,))
        plan = self.plan(row["plan_id"]) or self.plan("free")
        return {**row, "cancel_at_period_end": bool(row["cancel_at_period_end"]), "plan": plan, "scheduled": sched,
                "days_left": max(0, int(((row["period_end"] or now) - now) // 86400)) if row["period_end"] else None}

    def _set_sub(self, uid, plan_id, status, start, end, cancel, provider, ref):
        self.db.x("INSERT INTO subscriptions(user_id, plan_id, status, period_start, period_end, cancel_at_period_end, "
                  "provider, provider_ref, updated) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
                  "plan_id=excluded.plan_id, status=excluded.status, period_start=excluded.period_start, "
                  "period_end=excluded.period_end, cancel_at_period_end=excluded.cancel_at_period_end, "
                  "provider=excluded.provider, provider_ref=excluded.provider_ref, updated=excluded.updated",
                  (uid, plan_id, status, start, end, int(bool(cancel)), provider, ref, time.time()))

    def cancel(self, uid: int) -> dict:
        sub = self.subscription(uid)
        if sub["plan_id"] == "free":
            raise ApiError(400, "no_subscription", "لا يوجد اشتراك مدفوع لإلغائه")
        self.db.x("UPDATE subscriptions SET cancel_at_period_end=1, updated=? WHERE user_id=?", (time.time(), uid))
        self.db.x("DELETE FROM billing_scheduled WHERE user_id=?", (uid,))
        self.db.admin_log(uid, "subscription_cancel", uid, {"plan": sub["plan_id"], "until": sub["period_end"]})
        self._mail(uid, "subscription", {"event": "canceled", "plan": sub["plan"]["name_ar"], "until": sub["period_end"]})
        return self.subscription(uid)

    def resume(self, uid: int) -> dict:
        sub = self.subscription(uid)
        if sub["plan_id"] == "free" or not sub["cancel_at_period_end"]:
            raise ApiError(400, "nothing_to_resume", "لا يوجد إلغاء مجدول")
        self.db.x("UPDATE subscriptions SET cancel_at_period_end=0, updated=? WHERE user_id=?", (time.time(), uid))
        self.db.admin_log(uid, "subscription_resume", uid, {"plan": sub["plan_id"]})
        return self.subscription(uid)

    # ---------------------------------------------------------------- usage & limits
    def limits(self, uid: int) -> dict:
        return dict(self.subscription(uid)["plan"]["limits"])

    def has_feature(self, uid: int, name: str):
        return self.subscription(uid)["plan"]["features"].get(name)

    def usage(self, uid: int) -> dict:
        day, month = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m")
        d = {r["kind"]: r["count"] for r in self.db.q("SELECT kind, count FROM usage WHERE user_id=? AND day=?", (uid, day))}
        m = {r["kind"]: r["c"] for r in self.db.q("SELECT kind, SUM(count) c FROM usage WHERE user_id=? AND day LIKE ? "
                                                    "GROUP BY kind", (uid, month + "-%"))}
        return {"day": day, "month": month, "today": d, "this_month": m}

    def check_and_count(self, uid: int, kind: str = "task", n: int = 1) -> dict:
        """Raise ApiError(402) if the plan limit would be exceeded, else record the usage (atomically)."""
        kd, km = _limit_keys(kind)
        with self.db.lock:
            lim = self.limits(uid)
            u = self.usage(uid)
            used_d, used_m = u["today"].get(kind, 0), u["this_month"].get(kind, 0)
            ld, lm = lim.get(kd), lim.get(km)
            if ld is not None and ld >= 0 and used_d + n > ld:
                raise ApiError(402, "limit", f"وصلت للحد اليومي لباقتك ({ld}). رقِّ باقتك أو انتظر للغد.")
            if lm is not None and lm >= 0 and used_m + n > lm:
                raise ApiError(402, "limit", f"وصلت للحد الشهري لباقتك ({lm}). رقِّ باقتك.")
            self.db.x("INSERT INTO usage(user_id, day, kind, count) VALUES(?,?,?,?) ON CONFLICT(user_id, day, kind) "
                      "DO UPDATE SET count=count+excluded.count", (uid, u["day"], kind, n))
        return {"kind": kind, "today": used_d + n, "this_month": used_m + n, "limit_day": ld, "limit_month": lm}

    def check_quota(self, uid: int, name: str, current: int):
        """For counted resources such as devices: raise ApiError(402) when `current` already reaches the limit."""
        lim = self.limits(uid).get(name)
        if lim is not None and lim >= 0 and current >= lim:
            raise ApiError(402, "limit", f"باقتك تسمح بـ {lim} فقط ({name}). رقِّ باقتك للمزيد.")

    # ---------------------------------------------------------------- payments
    def provider(self, name: str | None = None):
        name = name or self.app.config().get("payment_provider", "manual")
        if name not in PROVIDERS:
            raise ApiError(400, "provider", f"مزود دفع غير معروف: {name}")
        return PROVIDERS[name](self)

    def checkout(self, uid: int, plan_id: str) -> dict:
        user = self._user(uid)
        plan = self.plan(plan_id)
        if not plan or not plan["active"]:
            raise ApiError(400, "bad_plan", "الباقة غير متاحة")
        if plan["price_halalas"] <= 0:
            raise ApiError(400, "free_plan", "الباقة المجانية لا تحتاج دفعاً؛ ألغِ اشتراكك المدفوع للعودة إليها")
        prov = self.provider()
        recent = self.db.one("SELECT * FROM payments WHERE user_id=? AND plan_id=? AND status='pending' AND provider=? "
                             "AND created>? ORDER BY created DESC LIMIT 1", (uid, plan_id, prov.name, time.time() - 1800))
        if recent:                                    # idempotent: reuse the open checkout
            return self._checkout_view(recent, prov)
        pay = {"id": "pay_" + secrets.token_hex(8), "user_id": uid, "plan_id": plan_id,
               "amount_halalas": plan["price_halalas"], "currency": "SAR", "status": "pending", "provider": prov.name}
        self.db.x("INSERT INTO payments(id, user_id, plan_id, amount_halalas, currency, status, provider, created) "
                  "VALUES(?,?,?,?,?,?,?,?)", (pay["id"], uid, plan_id, pay["amount_halalas"], "SAR", "pending",
                                              prov.name, time.time()))
        try:
            res = prov.create(pay, user, plan)
        except ApiError as e:
            self.db.x("UPDATE payments SET status='failed', failure=? WHERE id=?", (str(e), pay["id"]))
            raise
        self.db.x("UPDATE payments SET provider_ref=?, checkout_url=? WHERE id=?",
                  (res.get("provider_ref"), res.get("checkout_url"), pay["id"]))
        self.db.admin_log(uid, "checkout", pay["id"], {"plan": plan_id, "provider": prov.name})
        out = {"payment_id": pay["id"], "status": "pending", "amount_sar": sar(pay["amount_halalas"]), "provider": prov.name}
        out.update({k: v for k, v in res.items() if k != "provider_ref"})
        return out

    def _checkout_view(self, pay: dict, prov) -> dict:
        out = {"payment_id": pay["id"], "status": pay["status"], "amount_sar": sar(pay["amount_halalas"]),
               "provider": pay["provider"], "reused": True}
        if pay.get("checkout_url"):
            out["checkout_url"] = pay["checkout_url"]
        elif prov.name == "manual":
            out.update(prov.create(pay, self._user(pay["user_id"]), self.plan(pay["plan_id"])))
        return out

    def payment(self, pid: str) -> dict | None:
        return self.db.one("SELECT * FROM payments WHERE id=?", (pid,))

    def payments(self, uid: int | None = None, status: str | None = None, limit: int = 100) -> list:
        sql, args = "SELECT * FROM payments WHERE 1=1", []
        if uid is not None:
            sql += " AND user_id=?"
            args.append(uid)
        if status:
            sql += " AND status=?"
            args.append(status)
        rows = self.db.q(sql + " ORDER BY created DESC LIMIT ?", (*args, int(limit)))
        for r in rows:
            r["amount_sar"] = sar(r["amount_halalas"])
            inv = self.db.one("SELECT no FROM invoices WHERE payment_id=?", (r["id"],))
            r["invoice_no"] = inv["no"] if inv else None
        return rows

    def sync_payment(self, pid: str) -> dict:
        """Ask the provider for the real status of a pending payment and apply it."""
        pay = self.payment(pid)
        if not pay:
            raise ApiError(404, "no_payment", "عملية الدفع غير موجودة")
        if pay["status"] != "pending":
            return {"payment_id": pid, "status": pay["status"]}
        st = self.provider(pay["provider"]).fetch(pay)
        if st["status"] == "paid":
            if int(st.get("amount", -1)) != int(pay["amount_halalas"]) or (st.get("currency") or "").upper() != "SAR":
                self.fail_payment(pid, f"amount/currency mismatch: {st.get('amount')} {st.get('currency')}")
                return {"payment_id": pid, "status": "failed", "reason": "amount_mismatch"}
            self._mark_paid(pid, st.get("provider_payment", ""))
        elif st["status"] == "failed":
            self.fail_payment(pid, st.get("reason", "failed"))
        return {"payment_id": pid, "status": self.payment(pid)["status"], "reason": st.get("reason", "")}

    def confirm_manual_payment(self, pid: str, actor_id=None, reference: str = "") -> dict:
        pay = self.payment(pid)
        if not pay:
            raise ApiError(404, "no_payment", "عملية الدفع غير موجودة")
        if pay["provider"] != "manual":
            raise ApiError(400, "not_manual", "هذه العملية تُؤكَّد عبر بوابة الدفع وليس يدوياً")
        if pay["status"] != "pending":
            raise ApiError(409, "not_pending", f"حالة العملية: {pay['status']}")
        self.db.admin_log(actor_id, "manual_payment_confirm", pid, {"reference": reference})
        return self._mark_paid(pid, reference or "manual")

    def fail_payment(self, pid: str, reason: str, actor_id=None) -> dict:
        with self.db.lock:
            pay = self.payment(pid)
            if not pay or pay["status"] != "pending":
                return {"payment_id": pid, "status": pay["status"] if pay else "unknown"}
            self.db.x("UPDATE payments SET status='failed', failure=? WHERE id=?", (reason[:300], pid))
        self.db.admin_log(actor_id, "payment_failed", pid, {"reason": reason})
        self._mail(pay["user_id"], "payment", {"event": "failed", "amount_sar": sar(pay["amount_halalas"]), "reason": reason})
        return {"payment_id": pid, "status": "failed"}

    def _mark_paid(self, pid: str, provider_payment: str) -> dict:
        now = time.time()
        with self.db.lock:                                  # exactly-once: pending -> paid
            cur = self.db.x("UPDATE payments SET status='paid', paid_at=?, provider_ref=COALESCE(provider_ref, ?) "
                            "WHERE id=? AND status='pending'", (now, provider_payment, pid))
            if cur.rowcount != 1:
                return {"payment_id": pid, "status": self.payment(pid)["status"], "duplicate": True}
            pay = self.payment(pid)
            self._apply(pay, now)
            inv = self._issue_invoice(pay)
        self._mail(pay["user_id"], "payment", {"event": "paid", "amount_sar": sar(pay["amount_halalas"]), "payment_id": pid})
        self._mail(pay["user_id"], "invoice", {"invoice_no": inv["no"], "amount_sar": sar(pay["amount_halalas"])})
        return {"payment_id": pid, "status": "paid", "invoice_no": inv["no"], "subscription": self.subscription(pay["user_id"])}

    def _apply(self, pay: dict, now: float):
        uid, plan = pay["user_id"], self.plan(pay["plan_id"])
        sub = self.db.one("SELECT * FROM subscriptions WHERE user_id=?", (uid,))
        cur = None
        if sub and sub["plan_id"] != "free" and (sub["period_end"] or 0) > now:
            cur = self.plan(sub["plan_id"])
        if cur is None:                                     # new subscription
            self._set_sub(uid, plan["id"], "active", now, now + PERIOD, 0, pay["provider"], pay["id"])
            event = "activated"
        elif cur["id"] == plan["id"]:                       # renewal: add a period after the current end
            self._set_sub(uid, plan["id"], "active", sub["period_start"], max(now, sub["period_end"]) + PERIOD, 0,
                          pay["provider"], pay["id"])
            event = "renewed"
        elif plan["price_halalas"] > cur["price_halalas"]:  # upgrade now; unused paid days become credit days
            remaining = max(0.0, sub["period_end"] - now)
            credit = remaining * cur["price_halalas"] / plan["price_halalas"]
            self._set_sub(uid, plan["id"], "active", now, now + PERIOD + credit, 0, pay["provider"], pay["id"])
            self.db.x("DELETE FROM billing_scheduled WHERE user_id=?", (uid,))
            event = "upgraded"
        else:                                               # downgrade: starts when the current period ends
            self.db.x("INSERT INTO billing_scheduled(user_id, plan_id, payment_id, starts_at) VALUES(?,?,?,?) "
                      "ON CONFLICT(user_id) DO UPDATE SET plan_id=excluded.plan_id, payment_id=excluded.payment_id, "
                      "starts_at=excluded.starts_at", (uid, plan["id"], pay["id"], sub["period_end"]))
            self.db.x("UPDATE subscriptions SET cancel_at_period_end=0 WHERE user_id=?", (uid,))
            event = "downgrade_scheduled"
        self.db.admin_log(uid, "subscription_" + event, uid, {"plan": plan["id"], "payment": pay["id"]})
        self._mail(uid, "subscription", {"event": event, "plan": plan["name_ar"]})

    # ---------------------------------------------------------------- invoices
    def _issue_invoice(self, pay: dict) -> dict:
        existing = self.db.one("SELECT * FROM invoices WHERE payment_id=?", (pay["id"],))
        if existing:
            return existing
        year = int(time.strftime("%Y"))
        seq = (self.db.one("SELECT MAX(seq) m FROM invoices WHERE year=?", (year,))["m"] or 0) + 1
        no = f"INV-{year}-{seq:06d}"
        cfg = self.app.config()
        rate = float(cfg.get("vat_rate", 0.15))
        subtotal = round(pay["amount_halalas"] / (1 + rate)) if rate else pay["amount_halalas"]
        vat = pay["amount_halalas"] - subtotal
        user, plan = self._user(pay["user_id"]), self.plan(pay["plan_id"])
        data = {"no": no, "issued_at": time.strftime("%Y-%m-%d %H:%M"), "currency": "SAR",
                "seller": {"name": cfg.get("company_name", "WONBA"), "vat_number": cfg.get("vat_number", ""),
                           "address": cfg.get("company_address", "")},
                "buyer": {"email": user["email"], "name": user["name"]},
                "item": {"plan_id": plan["id"], "name_ar": plan["name_ar"], "name_en": plan["name_en"], "period_days": 30},
                "amount_halalas": pay["amount_halalas"], "subtotal_halalas": subtotal, "vat_halalas": vat,
                "vat_rate": rate, "amount_sar": sar(pay["amount_halalas"]), "subtotal_sar": sar(subtotal),
                "vat_sar": sar(vat), "payment_id": pay["id"], "provider": pay["provider"], "prices_include_vat": True}
        self.db.x("INSERT INTO invoices(no, year, seq, payment_id, user_id, plan_id, amount_halalas, vat_halalas, issued, data) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?)", (no, year, seq, pay["id"], pay["user_id"], plan["id"],
                                                  pay["amount_halalas"], vat, time.time(), json.dumps(data, ensure_ascii=False)))
        self.db.x("UPDATE payments SET invoice_no=? WHERE id=?", (no, pay["id"]))
        return {"no": no, "data": data}

    def invoice(self, no: str, uid: int | None = None) -> dict:
        r = self.db.one("SELECT * FROM invoices WHERE no=?", (no,))
        if not r or (uid is not None and r["user_id"] != uid):
            raise ApiError(404, "no_invoice", "الفاتورة غير موجودة")
        return json.loads(r["data"])

    def invoices(self, uid: int) -> list:
        return [json.loads(r["data"]) for r in self.db.q("SELECT data FROM invoices WHERE user_id=? ORDER BY issued DESC", (uid,))]

    # ---------------------------------------------------------------- webhook / maintenance / stats
    def handle_moyasar_webhook(self, body: dict) -> dict:
        prov = MoyasarProvider(self)
        ok = prov.verify_webhook(body)
        if ok is False:
            self.db.admin_log(None, "webhook_rejected", "moyasar", {"type": body.get("type")})
            raise ApiError(401, "bad_webhook", "invalid webhook secret")
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        ref = data.get("invoice_id") or data.get("id")          # payment event -> invoice_id; invoice callback -> id
        meta = data.get("metadata") or {}
        pay = None
        if ref:
            pay = self.db.one("SELECT * FROM payments WHERE provider='moyasar' AND provider_ref=?", (str(ref),))
        if not pay and meta.get("payment_id"):
            pay = self.db.one("SELECT * FROM payments WHERE provider='moyasar' AND id=?", (str(meta["payment_id"]),))
        if not pay:
            return {"received": True, "matched": False}
        # never trust the body: confirm with Moyasar's API using our secret key
        res = self.sync_payment(pay["id"])
        return {"received": True, "matched": True, "status": res["status"]}

    def maintenance(self) -> dict:
        now, reminded, expired = time.time(), 0, 0
        for r in self.db.q("SELECT user_id, period_end, cancel_at_period_end FROM subscriptions WHERE plan_id != 'free'"):
            if (r["period_end"] or 0) <= now:
                self.subscription(r["user_id"])
                expired += 1
            elif r["period_end"] - now <= REMIND_BEFORE:
                cur = self.db.x("INSERT OR IGNORE INTO billing_notices(user_id, period_end, kind) VALUES(?,?,?)",
                                (r["user_id"], r["period_end"], "reminder"))
                if cur.rowcount:
                    reminded += 1
                    self._mail(r["user_id"], "expiry", {"event": "reminder", "period_end": r["period_end"],
                                                        "cancel_at_period_end": bool(r["cancel_at_period_end"])})
        return {"expired_processed": expired, "reminders_sent": reminded}

    def stats(self) -> dict:
        month = time.strftime("%Y-%m")
        start = time.mktime(time.strptime(month + "-01", "%Y-%m-%d"))
        rev = self.db.one("SELECT COALESCE(SUM(amount_halalas),0) s, COUNT(*) c FROM payments WHERE status='paid' AND paid_at>=?",
                          (start,))
        subs = self.db.q("SELECT plan_id, COUNT(*) c FROM subscriptions WHERE plan_id != 'free' AND period_end > ? "
                         "GROUP BY plan_id", (time.time(),))
        return {"month": month, "revenue_halalas": rev["s"], "revenue_sar": sar(rev["s"]), "paid_payments": rev["c"],
                "active_paid": {r["plan_id"]: r["c"] for r in subs},
                "pending_payments": self.db.one("SELECT COUNT(*) c FROM payments WHERE status='pending'")["c"],
                "canceling": self.db.one("SELECT COUNT(*) c FROM subscriptions WHERE cancel_at_period_end=1 AND period_end>?",
                                         (time.time(),))["c"]}

    def _mail(self, uid: int, template: str, ctx: dict):
        m = getattr(self.app, "mailer", None)
        if m is None:
            return
        try:
            u = self._user(uid)
            try:
                m.send_template(u["email"], template, {"name": u["name"], **ctx}, locale=u.get("locale") or "ar")
            except TypeError:
                m.send_template(u["email"], template, {"name": u["name"], **ctx})
        except Exception as e:  # noqa: BLE001 - a mail failure must never break billing
            self.db.admin_log(None, "billing_mail_error", template, {"error": str(e)})
