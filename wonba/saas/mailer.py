"""Email for the SaaS: SMTP (settings from the owner's config + secret smtp_password), Arabic/English templates,
and an outbox row for every attempt. A message counts as sent only when the SMTP server accepted it."""
from __future__ import annotations

import html
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

EMAIL_RX = re.compile(r"^[^@\s<>\"',;]{1,64}@[^@\s<>\"',;]{1,190}\.[A-Za-z]{2,}$")
URL_RX = re.compile(r"(https?://[^\s<>\"']+)")
BRAND = "WONBA"

T = {
    "welcome": {
        "ar": ("مرحباً بك في WONBA",
               "أهلاً {name}،\n\nتم إنشاء حسابك في WONBA بنجاح. يمكنك الآن تسجيل الدخول وبدء استخدام وكيل الكمبيوتر.\n\nفريق WONBA"),
        "en": ("Welcome to WONBA",
               "Hi {name},\n\nYour WONBA account has been created. You can now sign in and start using your computer agent.\n\nThe WONBA team"),
    },
    "verify": {
        "ar": ("تأكيد بريدك الإلكتروني في WONBA",
               "أهلاً {name}،\n\nلتأكيد بريدك الإلكتروني افتح الرابط التالي (صالح لمدة 24 ساعة):\n{link}\n\nإذا لم تنشئ حساباً فتجاهل هذه الرسالة."),
        "en": ("Confirm your WONBA email",
               "Hi {name},\n\nTo confirm your email address open this link (valid for 24 hours):\n{link}\n\nIf you did not create an account, ignore this message."),
    },
    "reset": {
        "ar": ("استعادة كلمة المرور في WONBA",
               "طلبتَ استعادة كلمة المرور. افتح الرابط التالي لتعيين كلمة مرور جديدة (صالح لمدة ساعة):\n{link}\n\nإذا لم تطلب ذلك فتجاهل الرسالة؛ كلمة مرورك الحالية لم تتغير."),
        "en": ("Reset your WONBA password",
               "You asked to reset your password. Open this link to choose a new one (valid for 1 hour):\n{link}\n\nIf you did not ask for this, ignore this message; your password has not changed."),
    },
    "security": {
        "ar": ("تنبيه أمني من WONBA",
               "حدث أمني في حسابك: {event}\nالوقت: {time}\n\nإذا لم تكن أنت، غيّر كلمة المرور فوراً وتواصل معنا."),
        "en": ("WONBA security alert",
               "Security event on your account: {event}\nTime: {time}\n\nIf this was not you, change your password now and contact us."),
    },
    "subscription": {
        "ar": ("تحديث اشتراكك في WONBA",
               "باقتك: {plan}\nحالة الاشتراك: {status}\nتاريخ التجديد أو الانتهاء: {period_end}\n\nيمكنك إدارة اشتراكك من صفحة الاشتراك."),
        "en": ("Your WONBA subscription was updated",
               "Plan: {plan}\nStatus: {status}\nRenews or ends on: {period_end}\n\nYou can manage it from the subscription page."),
    },
    "payment": {
        "ar": ("إشعار دفع من WONBA",
               "المبلغ: {amount} ريال سعودي\nالباقة: {plan}\nحالة الدفع: {status}\nالمرجع: {reference}"),
        "en": ("WONBA payment notice",
               "Amount: {amount} SAR\nPlan: {plan}\nPayment status: {status}\nReference: {reference}"),
    },
    "invoice": {
        "ar": ("فاتورتك رقم {invoice_no} من WONBA",
               "رقم الفاتورة: {invoice_no}\nالتاريخ: {date}\nالباقة: {plan}\nالمبلغ: {amount} ريال سعودي\n\nشكراً لاشتراكك."),
        "en": ("Your WONBA invoice {invoice_no}",
               "Invoice: {invoice_no}\nDate: {date}\nPlan: {plan}\nAmount: {amount} SAR\n\nThank you for subscribing."),
    },
    "expiry": {
        "ar": ("اشتراكك في WONBA على وشك الانتهاء",
               "باقتك {plan} تنتهي في {period_end}. جدّد اشتراكك للاستمرار دون انقطاع."),
        "en": ("Your WONBA subscription is about to end",
               "Your {plan} plan ends on {period_end}. Renew to keep using WONBA without interruption."),
    },
}
TEMPLATES = tuple(T)


class _Safe(dict):
    def __missing__(self, key):
        return ""


def _fmt_date(v) -> str:
    if isinstance(v, (int, float)) and v > 10_000:
        return time.strftime("%Y-%m-%d", time.localtime(v))
    return "" if v is None else str(v)


class Mailer:
    def __init__(self, app):
        self.app = app
        self.store = app.store

    # ------------------------------------------------------------------ settings
    def settings(self) -> dict:
        cfg = self.app.config()
        sec = (cfg.get("smtp_security") or "starttls").lower()
        port = int(cfg.get("smtp_port") or {"ssl": 465, "starttls": 587}.get(sec, 25))
        return {"host": (cfg.get("smtp_host") or "").strip(), "port": port, "user": (cfg.get("smtp_user") or "").strip(),
                "from": (cfg.get("smtp_from") or cfg.get("smtp_user") or "").strip(), "security": sec,
                "timeout": float(cfg.get("smtp_timeout") or 20)}

    @property
    def configured(self) -> bool:
        s = self.settings()
        return bool(s["host"] and s["from"])

    # ------------------------------------------------------------------ rendering
    def render(self, template: str, ctx: dict | None = None, locale: str = "ar") -> tuple[str, str, str]:
        if template not in T:
            raise ValueError(f"unknown email template '{template}'")
        loc = locale if locale in ("ar", "en") else "ar"
        c = _Safe({k: ("" if v is None else v) for k, v in (ctx or {}).items()})
        c.setdefault("name", "")
        if not c.get("time"):
            c["time"] = time.strftime("%Y-%m-%d %H:%M")
        if not c.get("amount") and c.get("amount_halalas") not in (None, ""):
            c["amount"] = f"{int(c['amount_halalas']) / 100:.2f}"
        for k in ("period_end", "date"):
            c[k] = _fmt_date(c.get(k))
        subj_t, body_t = T[template][loc]
        subject, text = subj_t.format_map(c), body_t.format_map(c)
        return subject, text, self._html(subject, text, loc)

    @staticmethod
    def _html(subject: str, text: str, loc: str) -> str:
        rtl = loc == "ar"
        paras = []
        for block in text.split("\n\n"):
            lines = []
            for line in block.split("\n"):
                esc = html.escape(line)
                esc = URL_RX.sub(lambda m: f'<a href="{m.group(1)}" style="color:#60a5fa;word-break:break-all">{m.group(1)}</a>', esc)
                lines.append(esc)
            paras.append('<p style="margin:0 0 14px;line-height:1.7">' + "<br>".join(lines) + "</p>")
        foot = "رسالة آلية من WONBA؛ لا ترد عليها." if rtl else "Automated message from WONBA; please do not reply."
        return (f'<!DOCTYPE html><html lang="{loc}" dir="{"rtl" if rtl else "ltr"}"><meta charset="utf-8"><title>{html.escape(subject)}</title>'
                '<body style="margin:0;background:#0f0b1e;color:#ece9f7;font-family:Tahoma,Arial,sans-serif">'
                '<div style="max-width:560px;margin:0 auto;padding:24px">'
                '<div style="background:#1a1433;border-radius:14px;padding:24px;border-top:4px solid #5b21b6">'
                f'<div style="font-size:20px;font-weight:700;margin:0 0 16px;color:#fff">{BRAND}</div>'
                + "".join(paras) +
                f'</div><p style="font-size:12px;color:#9a93b8;margin:14px 4px">{foot}</p></div></body></html>')

    # ------------------------------------------------------------------ sending
    def _locale_for(self, to: str) -> str:
        try:
            r = self.store.one("SELECT locale FROM users WHERE email=?", (to,))
            return (r or {}).get("locale") or "ar"
        except Exception:
            return "ar"

    def send_template(self, to: str, template: str, ctx: dict | None = None, locale: str | None = None) -> dict:
        try:
            subject, text, body_html = self.render(template, ctx, locale or self._locale_for(to))
        except Exception as e:  # noqa: BLE001
            return self._record(to, f"[{template}]", template, "failed", f"render error: {e}")
        return self.send(to, subject, text, body_html, template=template)

    def send(self, to: str, subject: str, text: str, html_body: str | None = None, template: str = "custom") -> dict:
        to = (to or "").strip()
        if not EMAIL_RX.match(to) or any(ch in to + subject for ch in "\r\n"):
            return self._record(to[:200], subject[:200], template, "failed", "invalid recipient or header")
        s = self.settings()
        if not (s["host"] and s["from"]):
            return self._record(to, subject, template, "not_configured", "SMTP is not configured (owner settings)")
        msg = EmailMessage()
        name, addr = parseaddr(s["from"])
        msg["From"] = formataddr((name or BRAND, addr or s["from"]))
        msg["To"] = to
        msg["Subject"] = subject
        msg["Message-ID"] = make_msgid(domain=(addr or "wonba.local").split("@")[-1])
        msg.set_content(text)
        if html_body:
            msg.add_alternative(html_body, subtype="html")
        try:
            ctx = ssl.create_default_context()
            if s["security"] == "ssl":
                conn = smtplib.SMTP_SSL(s["host"], s["port"], timeout=s["timeout"], context=ctx)
            else:
                conn = smtplib.SMTP(s["host"], s["port"], timeout=s["timeout"])
                conn.ehlo()
                if s["security"] == "starttls":
                    conn.starttls(context=ctx)
                    conn.ehlo()
            try:
                if s["user"]:
                    conn.login(s["user"], self.app.secret("smtp_password"))
                refused = conn.send_message(msg)
            finally:
                try:
                    conn.quit()
                except Exception:
                    pass
            if refused:
                return self._record(to, subject, template, "failed", f"recipient refused: {refused}")
        except Exception as e:  # noqa: BLE001
            return self._record(to, subject, template, "failed", f"{type(e).__name__}: {e}"[:500])
        return self._record(to, subject, template, "sent", "")

    def _record(self, to: str, subject: str, template: str, status: str, error: str) -> dict:
        cur = self.store.x("INSERT INTO outbox(ts, to_addr, subject, template, status, error) VALUES(?,?,?,?,?,?)",
                           (time.time(), to, subject, template, status, error))
        return {"ok": status == "sent", "status": status, "error": error, "outbox_id": cur.lastrowid}
