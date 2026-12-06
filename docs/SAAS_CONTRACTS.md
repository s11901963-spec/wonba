# WONBA SaaS contracts (for the 5 parallel builders)

Shared, written by the coordinator — do NOT edit: `wonba/saas/server.py`, `wonba/saas/store.py` (schema), and the
existing engine (`wonba/*` outside `wonba/saas`, except where your section says so). Need a change? Work around it and
report it. Extra tables: create them in your own module with `CREATE TABLE IF NOT EXISTS`.

## Server core (`wonba/saas/server.py`)
- `SaasApp(data_dir, base_url)` -> `.store` (Store: `x`, `q`, `one`, `admin_log`), `.auth` (Auth), `.mailer`
  (Mailer or None), `.billing` (Billing or None), `.devices` (DeviceHub or None), `.config()/.set_config(patch)`
  (non-secret JSON), `.secret(name)/.set_secret(name, value)` (env `WONBA_<NAME>` or owner-only secrets file).
- Optional modules are constructed as `Cls(app)`: `wonba.saas.mailer.Mailer`, `wonba.saas.billing.Billing`,
  `wonba.saas.devices.DeviceHub`. Route modules imported at start: `routes_auth`, `routes_billing`, `routes_admin`,
  `routes_devices` — each defines handlers with `from .server import route, ApiError`.
- `@route(method, regex, auth=None|"user"|"admin"|"owner"|"device")`; handler `fn(ctx, *groups) -> dict | (status, dict)`.
  `ctx`: app, user (dict: id, email, name, role, status, email_verified, locale), session (csrf), device, body, query,
  ip, ua, headers, cookies, `set_cookie(name, value, max_age, http_only)`, `require(role)`.
- Writes from browser sessions need header `X-CSRF` equal to cookie `wonba_csrf` (JS-readable). Login sets
  `wonba_sid` (HttpOnly) and `wonba_csrf`.
- `serve(data_dir, host, port, base_url) -> (app, httpserver)`; static pages from `wonba/saas/static/` ("/" ->
  index.html, "/login" -> login.html ...).
- Owner: env `WONBA_OWNER_EMAIL` + `WONBA_OWNER_PASSWORD` (never in code).

## Auth (`wonba/saas/auth.py`, done) — `Auth(store, mailer, base_url)`
register, ensure_owner, get_user, update_profile, change_password, delete_account, login(email, pw, ip, ua) ->
{token, csrf, user}, session(token), logout, sessions(uid, current), revoke_session, verify_email(token),
resend_verification, request_reset(email), reset_password(token, new). Mail via `mailer.send_template(to, template, ctx)`
with templates: welcome, verify, reset, security (+ billing ones below).

## Billing interface (builder 3) — `Billing(app)`
plans() / plan(id) / upsert_plan(...); subscription(uid); usage(uid); `check_and_count(uid, kind="task")` raises
`ApiError(402, "limit", ...)` when the plan limit is reached; checkout(uid, plan_id) -> {payment_id, checkout_url|instructions};
webhook handling; cancel; payments/invoices. Prices in halalas (SAR x 100). Never store card data.

## Mailer interface (builder 4) — `Mailer(app)`
`send_template(to, template, ctx, locale="ar") -> dict` (SMTP from config + secret `smtp_password`; every send recorded
in `outbox`; if SMTP not configured: recorded as `not_configured`, never pretend it was sent). `send(to, subject, text, html)`.
Templates (ar/en): welcome, verify, reset, security, subscription, payment, invoice, expiry.

## Devices interface (builder 5) — `DeviceHub(app)`
`authenticate(token) -> device dict | None`; pairing codes; task queue per device (`check_and_count` before enqueue);
long-poll fetch for the desktop agent; events/results upload; revoke.

## Frontend (`wonba/saas/static/`)
Builder 2 owns `style.css` (purple #5b21b6 / electric blue #2563eb, dark-first, light mode, RTL/LTR, responsive) and
`api.js` (fetch wrapper adding X-CSRF from cookie, i18n ar/en toggle, theme toggle, nav). Pages: builder 2 index (landing),
signup, login, forgot, reset, verify, account; builder 3 billing.html (+pricing section data from /api/billing/plans);
builder 4 admin.html; builder 5 devices.html and workspace.html (chat/tasks to a paired device).
No fake data, no buttons without a real endpoint.

## Tests
`tests/test_saas_<area>.py`, real HTTP via `serve(tmpdir, port=0)` (read port from `srv.server_address`), real DB.
Run `python3 -m pytest tests/test_saas_<area>.py -q`. Never fake a pass; skip only what truly cannot run here.
