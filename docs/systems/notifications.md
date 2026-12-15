# A real notification channel: in-app + email

Written before the code, as this project's own rule requires. Scope: close the gap repeatedly flagged in this
project's history — a real communication/notification channel, listed as "ناقصة ⚠️ / missing" in a progress report
to the owner — for the three background/long-running things the website already has: skill-acquisition requests
(`server/src/skills.ts`), background Custom Agent runs (`server/src/agent_runs.ts`), and GPU model-training runs
(`server/src/gpu-train.ts`). Today the only way to learn one of these finished is to keep polling a status endpoint
or keep the "الطلبات الجارية" panel open. This plan adds a real, persisted, per-account notification record for
each of the three, plus a best-effort email when the owner configures an email provider.

## 1. What already exists, and the one real completion point of each background thing

- **Custom Agent runs** (`server/src/agent_runs.ts`): real per-user state in D1/DO (`custom_agent_runs`, keyed by
  `user_id`), and a real server-side completion point already exists — the GitHub Actions runner calls
  `POST /api/custom_agents/runs/:id/finish` on the Worker itself when the run reaches `done` or `failed`. This is
  the cleanest case: the Worker learns about completion *the instant it happens*, with the real `user_id` already
  on hand. The notification fires directly inside that route.
- **Skill-acquisition requests** (`server/src/skills.ts`): `POST /api/skills/request` only fires a
  `repository_dispatch` and returns a request id; it takes **no session today** (anyone, signed in or not, can ask),
  and `GET /api/skills/status` only reads one JSON file the GitHub Actions run writes to the `shots` git branch —
  there is no callback from GitHub back into the Worker at all. So there is no instant "it just finished" moment the
  Worker can see for free. This plan adds the minimum needed to still make this real: `POST /api/skills/request` now
  also calls `identify()` the same way every other route does, and — only when the caller is signed in — remembers,
  in a new small table, which account asked for which request id. The *status file itself only exists once the run
  is truly finished* (`scripts/skill_acquire_ci.py` writes it exactly once, at the very end: `acquired`, `failed`,
  `no_candidate`, `no_installable_candidate`, `no_known_capability` or `already_covered` — never a "running" file in
  between), so the **first time `GET /api/skills/status` successfully reads that file** is itself a true completion
  signal, not a guess. That GET is also exactly what the "الطلبات الجارية"-style client polling already does, so no
  new polling behaviour is invented — the notification is written, once, from inside the handler that already runs
  on every poll.
- **GPU model-training runs** (`server/src/gpu-train.ts`): owner-only (gated on `ownerAccount()`/`OWNER_KEY` in
  `index.ts` before `requestGpuTraining` is even called), and has the same shape as skills: a dispatch-and-forget
  call, no callback into the Worker. Its real terminal artifact is the registry record the `register` job pushes to
  `models/runs/gpu-<run_id>.json` on the `shots` branch — written **only on a real, verified success** (sha256-
  checked adapter, `decide()` must have run). A real failure or a cost-estimate-only `dry_run` never writes that
  file, so, honestly, this bridge can only ever detect *successful* completion this way (never "it failed", since no
  single file is reliably written on every failure path) — the plan note and the route's own response text say this
  plainly rather than inventing a second status channel to cover every failure mode. This plan adds a new
  `GET /api/models/gpu_train/status?id=` (owner-only, same gate as the request route) that reads that one file, the
  same `raw.githubusercontent.com` pattern `skillStatus` already uses, and notifies the requesting account's own
  `user_id` (only recorded when the request came from a signed-in owner account, never from the bare `OWNER_KEY`
  header, which has no account to notify).

## 2. Schema (migration `0025_notifications.sql`)

```sql
CREATE TABLE notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  kind TEXT NOT NULL,       -- 'skill_request' | 'agent_run' | 'gpu_train'
  ref_id TEXT NOT NULL,     -- the run/request id this notification is about
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  read_at INTEGER,
  emailed_at INTEGER
);
CREATE INDEX notifications_by_user ON notifications (user_id, created_at);

-- maps a skill-acquisition or GPU-training request id (no user_id of its own) back to the account that asked for
-- it, only when that account was signed in at request time; agent_runs needs none of this (its own table already
-- has user_id).
CREATE TABLE request_owners (
  kind TEXT NOT NULL,
  request_id TEXT NOT NULL,
  user_id INTEGER NOT NULL,
  notified INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (kind, request_id)
);
```

## 3. Server

`server/src/notifications.ts` is the one place that writes a notification and (best-effort) sends the e-mail:

- `recordRequestOwner(db, kind, requestId, userId)` — called from `requestSkill`/`requestGpuTraining` only when the
  caller is signed in.
- `notifyOwner(db, env, fetchImpl, kind, requestId, title, message)` — looks up `request_owners`, and if found and
  not yet `notified`, inserts the `notifications` row, marks it `notified = 1`, and attempts the e-mail.
- `notifyUser(db, env, fetchImpl, userId, kind, refId, title, message)` — the direct path `agent_runs.ts` uses (it
  already has the real `user_id`, no lookup needed).
- `sendEmail(env, fetchImpl, to, subject, text)` — returns `true`/`false`; **never throws**, and never blocks the
  caller: if `env.RESEND_API_KEY` is not set, it returns `false` immediately without any network call, and the
  notification row still gets created with `emailed_at` staying `NULL` — exactly the "no fake success" rule.

New routes (same auth pattern as every other per-user route — a signed-in session via `identify()`, exactly like
`handleConversations`/`handleAgentRuns`):

- `GET /api/notifications` — the caller's own rows, newest first, plus an unread count.
- `POST /api/notifications/:id/read` — marks one of the caller's own rows read; 404 on another account's id, same
  cross-account isolation every other owner-scoped route already enforces.

## 4. Email provider: Resend, and the one owner setup step

**Resend** (`https://api.resend.com/emails`) is the pick: a single REST endpoint, a JSON body, a bearer API key — no
SDK needed from a Workers runtime (unlike some providers that need a Node client) — and a generous free tier (100
emails/day, 3,000/month at the time of writing) that comfortably covers a small project's three notification kinds.
It needs **one real thing from the project owner that this plan cannot do by itself**: verifying a sending
domain (or using Resend's own shared test domain while traffic is small) in the Resend dashboard, because, like
every transactional-email provider, it refuses to send "from" a domain nobody has proven to own. That is a plain
dashboard step on resend.com, not something any server code here can skip around.

The secret name the owner must add **as a Cloudflare Worker secret** (never its value, here or anywhere else):

```
RESEND_API_KEY
```

Why the Worker directly, and not a GitHub-Actions bridge (unlike the skills/agent-run/gpu-train secrets, which all
need `GH_DISPATCH_TOKEN` because the Worker itself cannot run a git checkout or a GPU job): Cloudflare Workers can
make an outbound HTTPS `fetch()` call directly, and sending one JSON POST to `api.resend.com` needs nothing a
Worker cannot already do — no bridge required. The send call sits directly inside the three completion points
listed in section 1, in `server/src/notifications.ts`.

## 5. What works today vs. what the owner must still do

- **In-app notifications (the bell, the unread count, the list) work immediately on deploy, with zero owner
  setup** — they only touch this Worker's own D1/DO, same as every other feature here.
- **E-mail notifications are the one piece gated on the owner's own action**: adding `RESEND_API_KEY` as a
  Cloudflare Worker secret, after verifying a sending domain (or using Resend's shared test domain) in the Resend
  dashboard. Until that secret exists, `sendEmail` returns `false` immediately, every notification row is still
  created for real, and `emailed_at` honestly stays `NULL` — never a false "sent" claim.

## 6. Client (`site/wonba-app.js` + `site/app.html`)

A bell button in the shared header (next to the existing chips, before `#stop`), with an unread-count badge, same
visual language as the header's existing `.chip` elements and the amber `--accent` already in `assets/tokens.css`
(no new colour invented). It polls `GET /api/notifications` every 15s while signed in (slower than the 4s
"الطلبات الجارية" in-flight poll, since this is not time-critical the way a running step checklist is — a
background notification waiting an extra few seconds is not a regression) and opens a small dropdown listing real
notifications; opening the dropdown marks every currently-unread one read (`POST /api/notifications/:id/read`),
mirroring the simplicity of the existing panel. A notification for an `agent_run` switches to the "الوكلاء
المخصصة" tab and opens that run's own entry in "الطلبات الجارية" (`caBgOpen`-style lookup by id), the same place the
owner already watches a run's real steps.

## 7. Tests

Extended in `server/test/worker.test.mjs` (the real wrangler-dev + D1/DO harness, no mocks of the server itself):

- finishing a real background Custom Agent run creates a real notification row for that account, and for no other.
- `GET /api/notifications` only ever returns the calling account's own rows.
- `POST /api/notifications/:id/read` really sets `read_at`, and refuses another account's id.
- with no `RESEND_API_KEY` configured (true of this test server, same as every other secret-gated route already
  tested here), the notification row is still created — never a 500 just because the e-mail could not be sent.
- a fake HTTP responder (the same dependency-injection shape `gpu_train_ci.py`'s `post()` and this server's own
  `fetchImpl` parameter already use elsewhere) proves `sendEmail` is attempted with the right shape (`Authorization:
  Bearer <key>`, the right `to`/`subject`) once `RESEND_API_KEY` *is* set in that one test, without needing a real
  Resend account.
