"""Accounts: scrypt password hashing, sessions, email verification, password reset, lockout, RBAC roles."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import time

ROLES = ("user", "admin", "owner")
EMAIL_RX = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
SESSION_DAYS = 30
MAX_FAILS_EMAIL, MAX_FAILS_IP, WINDOW = 5, 20, 15 * 60


class AuthError(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(msg)
        self.code = code


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    n, r, p = 2 ** 14, 8, 1
    dk = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=64)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        cand = hashlib.scrypt(pw.encode("utf-8"), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              dklen=len(base64.b64decode(dk)))
        return hmac.compare_digest(cand, base64.b64decode(dk))
    except Exception:
        return False


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def check_password_policy(pw: str):
    if len(pw or "") < 8 or not re.search(r"[A-Za-z؀-ۿ]", pw) or not re.search(r"\d", pw):
        raise AuthError("weak_password", "كلمة المرور يجب أن تكون 8 أحرف على الأقل وتحتوي حروفاً وأرقاماً")


class Auth:
    def __init__(self, store, mailer=None, base_url: str = ""):
        self.db, self.mailer, self.base_url = store, mailer, base_url.rstrip("/")

    # ---------------------------------------------------------------- accounts
    def register(self, email: str, password: str, name: str = "", locale: str = "ar") -> dict:
        email = (email or "").strip().lower()
        if not EMAIL_RX.match(email):
            raise AuthError("bad_email", "البريد الإلكتروني غير صحيح")
        check_password_policy(password)
        if self.db.one("SELECT id FROM users WHERE email=?", (email,)):
            raise AuthError("exists", "يوجد حساب بهذا البريد")
        cur = self.db.x("INSERT INTO users(email, name, pw_hash, created, locale) VALUES(?,?,?,?,?)",
                        (email, name.strip()[:80], hash_password(password), time.time(), locale))
        uid = cur.lastrowid
        token = self._issue(uid, "verify", 24 * 3600)
        self._mail(email, "verify", {"name": name, "link": f"{self.base_url}/verify?token={token}", "token": token})
        self._mail(email, "welcome", {"name": name})
        return {"id": uid, "email": email, "verify_token_sent": True}

    def ensure_owner(self, email: str, password: str) -> dict:
        """Create or promote the product owner (credentials come from env/setup, never from code)."""
        email = email.strip().lower()
        u = self.db.one("SELECT * FROM users WHERE email=?", (email,))
        if u:
            self.db.x("UPDATE users SET role='owner', email_verified=1, status='active' WHERE id=?", (u["id"],))
            if password:
                check_password_policy(password)
                self.db.x("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(password), u["id"]))
            uid = u["id"]
        else:
            check_password_policy(password)
            uid = self.db.x("INSERT INTO users(email, name, pw_hash, role, email_verified, created) VALUES(?,?,?,?,?,?)",
                            (email, "Owner", hash_password(password), "owner", 1, time.time())).lastrowid
        self.db.admin_log(uid, "owner_bootstrap", email)
        return {"id": uid, "email": email, "role": "owner"}

    def get_user(self, uid: int) -> dict | None:
        u = self.db.one("SELECT id, email, name, role, status, email_verified, created, last_login, locale FROM users "
                        "WHERE id=? AND status != 'deleted'", (uid,))
        return u

    def update_profile(self, uid: int, name: str | None = None, locale: str | None = None) -> dict:
        if name is not None:
            self.db.x("UPDATE users SET name=? WHERE id=?", (name.strip()[:80], uid))
        if locale in ("ar", "en"):
            self.db.x("UPDATE users SET locale=? WHERE id=?", (locale, uid))
        return self.get_user(uid)

    def change_password(self, uid: int, old: str, new: str, keep_session: str = ""):
        u = self.db.one("SELECT pw_hash, email FROM users WHERE id=?", (uid,))
        if not u or not verify_password(old, u["pw_hash"]):
            raise AuthError("bad_password", "كلمة المرور الحالية غير صحيحة")
        check_password_policy(new)
        self.db.x("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(new), uid))
        self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=? AND id != ?", (uid, _h(keep_session) if keep_session else ""))
        self._mail(u["email"], "security", {"event": "تم تغيير كلمة المرور"})

    def delete_account(self, uid: int, password: str):
        u = self.db.one("SELECT pw_hash, role FROM users WHERE id=?", (uid,))
        if not u or not verify_password(password, u["pw_hash"]):
            raise AuthError("bad_password", "كلمة المرور غير صحيحة")
        if u["role"] == "owner":
            raise AuthError("owner", "لا يمكن حذف حساب المالك")
        anon = f"deleted-{uid}-{secrets.token_hex(4)}@deleted.invalid"
        self.db.x("UPDATE users SET status='deleted', email=?, name='', pw_hash='' WHERE id=?", (anon, uid))
        self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=?", (uid,))
        self.db.x("UPDATE devices SET revoked=1 WHERE user_id=?", (uid,))

    # ---------------------------------------------------------------- login / sessions
    def _locked(self, email: str, ip: str) -> bool:
        since = time.time() - WINDOW
        fe = self.db.one("SELECT count(*) c FROM login_attempts WHERE email=? AND ok=0 AND ts>?", (email, since))["c"]
        fi = self.db.one("SELECT count(*) c FROM login_attempts WHERE ip=? AND ok=0 AND ts>?", (ip, since))["c"]
        return fe >= MAX_FAILS_EMAIL or fi >= MAX_FAILS_IP

    def login(self, email: str, password: str, ip: str = "", ua: str = "") -> dict:
        email = (email or "").strip().lower()
        if self._locked(email, ip):
            raise AuthError("locked", "محاولات كثيرة فاشلة؛ حاول بعد 15 دقيقة")
        u = self.db.one("SELECT * FROM users WHERE email=? AND status != 'deleted'", (email,))
        ok = bool(u) and verify_password(password, u["pw_hash"])
        self.db.x("INSERT INTO login_attempts(email, ip, ts, ok) VALUES(?,?,?,?)", (email, ip, time.time(), int(ok)))
        if not ok:
            raise AuthError("bad_credentials", "البريد أو كلمة المرور غير صحيحة")
        if u["status"] == "suspended":
            raise AuthError("suspended", "الحساب موقوف؛ تواصل مع الدعم")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        now = time.time()
        self.db.x("INSERT INTO sessions(id, user_id, created, expires, last_seen, ip, ua, csrf) VALUES(?,?,?,?,?,?,?,?)",
                  (_h(token), u["id"], now, now + SESSION_DAYS * 86400, now, ip, ua[:200], csrf))
        self.db.x("UPDATE users SET last_login=? WHERE id=?", (now, u["id"]))
        return {"token": token, "csrf": csrf, "user": self.get_user(u["id"])}

    def session(self, token: str) -> dict | None:
        if not token:
            return None
        s = self.db.one("SELECT * FROM sessions WHERE id=? AND revoked=0 AND expires>?", (_h(token), time.time()))
        if not s:
            return None
        u = self.get_user(s["user_id"])
        if not u or u["status"] != "active":
            return None
        self.db.x("UPDATE sessions SET last_seen=? WHERE id=?", (time.time(), s["id"]))
        return {"user": u, "csrf": s["csrf"], "sid": s["id"]}

    def logout(self, token: str):
        self.db.x("UPDATE sessions SET revoked=1 WHERE id=?", (_h(token),))

    def sessions(self, uid: int, current: str = "") -> list:
        rows = self.db.q("SELECT id, created, last_seen, ip, ua FROM sessions WHERE user_id=? AND revoked=0 AND expires>? "
                         "ORDER BY last_seen DESC", (uid, time.time()))
        for r in rows:
            r["current"] = r["id"] == _h(current)
            r["id"] = r["id"][:16]
        return rows

    def revoke_session(self, uid: int, sid_prefix: str) -> bool:
        cur = self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=? AND substr(id,1,16)=?", (uid, sid_prefix))
        return cur.rowcount > 0

    # ---------------------------------------------------------------- email tokens
    def _issue(self, uid: int, kind: str, ttl: int) -> str:
        token = secrets.token_urlsafe(32)
        self.db.x("INSERT INTO tokens(id, user_id, kind, created, expires) VALUES(?,?,?,?,?)",
                  (_h(token), uid, kind, time.time(), time.time() + ttl))
        return token

    def _consume(self, token: str, kind: str) -> int:
        t = self.db.one("SELECT * FROM tokens WHERE id=? AND kind=?", (_h(token or ""), kind))
        if not t or t["used"] or t["expires"] < time.time():
            raise AuthError("bad_token", "الرابط غير صالح أو منتهي")
        self.db.x("UPDATE tokens SET used=1 WHERE id=?", (t["id"],))
        return t["user_id"]

    def verify_email(self, token: str) -> dict:
        uid = self._consume(token, "verify")
        self.db.x("UPDATE users SET email_verified=1 WHERE id=?", (uid,))
        return self.get_user(uid)

    def resend_verification(self, uid: int):
        u = self.get_user(uid)
        if u and not u["email_verified"]:
            token = self._issue(uid, "verify", 24 * 3600)
            self._mail(u["email"], "verify", {"name": u["name"], "link": f"{self.base_url}/verify?token={token}", "token": token})

    def request_reset(self, email: str):
        u = self.db.one("SELECT id, email FROM users WHERE email=? AND status='active'", ((email or "").strip().lower(),))
        if u:                       # same response either way (no account enumeration)
            token = self._issue(u["id"], "reset", 3600)
            self._mail(u["email"], "reset", {"link": f"{self.base_url}/reset?token={token}", "token": token})

    def reset_password(self, token: str, new: str):
        check_password_policy(new)
        uid = self._consume(token, "reset")
        self.db.x("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(new), uid))
        self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=?", (uid,))
        u = self.get_user(uid)
        self._mail(u["email"], "security", {"event": "أُعيد تعيين كلمة المرور"})

    def _mail(self, to: str, template: str, ctx: dict):
        if self.mailer is not None:
            self.mailer.send_template(to, template, ctx)
