# Requiring sign-in before any AI usage

Owner's own words (translated): "Imagine you have 100 units of AI credit, and someone logs in [or just visits] and
uses all the credit — the whole platform stops. The user should be required to sign in before using the app."

## 0. What was true before this change (confirmed by reading the code, not assumed)

`server/src/index.ts` has three caller kinds (`type Kind = "owner" | "user" | "anon"`). `identify()` resolves a
caller from, in order: the owner key header, a valid Bearer session token, or — failing both — `{ kind: "anon",
subject: "ip:" + ipOf(req, env) }`. An anonymous visitor is identified **only by IP address**, with no account at
all.

`POST /api/chat` (`handleChat()`) called `identify()` and then, for any kind, spent from a daily balance
(`spend()`/`usage()`/`limits()`) before calling the model: `const limit = caller.kind === "user" ? all.limit_user :
all.limit_anon;` — an anonymous visitor had their own allowance, `limit_anon` (default 40, a count of
weight-adjusted messages per day, shared across **everyone visiting from the same IP**, not per visitor). Once that
request passed the count check, `routeChat()`/`searchChat()` called `callModel()` in `server/src/models.ts`, which
makes a real HTTP call to whichever provider is configured for that tier, using **the owner's own paid provider API
key** (Worker secrets, or a key the owner added from the site, decrypted in `sealKey`/`openKey`). So yes: a
completely anonymous visitor, with no account and identified only by IP, could already spend the owner's own
real-money API budget, up to 40 weighted calls a day per IP (and a "max" tier call costs 4x that weight, so as few
as 10 "max" calls could exhaust it) — confirming exactly the hole the owner described.

Everything else that can cost real model-provider money was checked too:
- `POST /api/models/gpu_train` (`gpu-train.ts`) and everything under `/api/custom_agents*` (`custom_agents.ts`,
  `agent_runs.ts`) already require `caller.kind !== "anon"` (checked directly in `index.ts`/`custom_agents.ts`) —
  confirmed still true, unchanged by this work.
- `POST /api/skills/request` (`skills.ts`) is anonymous-reachable by design ("signed in or not, same as before") and
  was checked for a cost path: it only calls the GitHub REST API (`repository_dispatch`) with `GH_DISPATCH_TOKEN`,
  and the workflow it fires (`.github/workflows/skill-acquire.yml`) uses only `secrets.GITHUB_TOKEN` for a higher
  API rate limit — **no model-provider key, no `callModel`, nothing from `models.ts` is reachable from that path.**
  It costs GitHub Actions minutes (free for a public repo) and GitHub API quota, not the owner's AI provider budget,
  so it is left as it was: this change is only about AI model-calling routes.
- `POST /api/pages` (publishing a generated page/site) stores already-generated HTML; it does not call a model
  itself, so it is unaffected.

**Conclusion: `/api/chat` was the only AI-cost-incurring route reachable by a fully anonymous visitor.** It is the
one gated by this change.

## 1. The fix

`handleChat()` now rejects any caller whose `kind` is `"anon"` with `401` before any model is ever called,
reusing the identical `identify()` call already there — model-calling code is simply never reached for an
anonymous caller:

```ts
const caller = await identify(req, env);
if (caller.kind === "anon") return fail(req, env, 401, SIGNIN_REQUIRED_MSG);
```

`SIGNIN_REQUIRED_MSG` (Arabic): "لازم تسجّل الدخول أو تنشئ حساباً مجانياً أولاً قبل استخدام الذكاء الاصطناعي. سجّل
الدخول أو أنشئ حساباً من نفس الصفحة." ("You need to sign in or create a free account first before using the AI.
Sign in or create an account from this same page.")

`limit_anon` (the setting/column and the owner's "اعدادات الحدود" limits form) is **kept, not removed**: it is read
by `/api/usage` for an anonymous caller's reported `limit` (now purely informational, since that caller can no
longer spend it on `/api/chat`), and removing it would touch the owner settings UI and the `limits` action schema
for a column that costs nothing to leave in place. It is honestly dead for its original purpose after this change;
if the owner later wants it gone entirely, that is a small separate cleanup, not bundled into this safety fix.

### Client UX for a blocked anonymous visitor (`site/wonba-app.js`)

The site already had a "داخل الحد اليومي" (daily-limit) card (`signupCard()`) shown when an anonymous chat request
came back `429` with the daily-limit message — it already links to the site's own `signup.html`/`login.html`
(`?next=app.html`), matching the chat's message-bubble visual style (`el("div", "m ap")`, `addMsg(...)`). This
change reuses that exact same card/visual pattern for the new `401` gate, only with a heading that matches the new
reason ("sign-in required" rather than "daily limit reached"), so an anonymous visitor who tries to chat sees a
friendly, on-brand Arabic prompt to sign up or log in — never a raw server error. A signed-in caller never sends a
request without its session token, so `serverJSON()`'s `tok` is always truthy for them and this new branch never
fires for them: their flow is byte-for-byte unchanged.

## 2. The honest limitation (read before telling anyone this "solves" the cost problem)

This closes the **anonymous**-abuse hole specifically: nobody can spend the owner's model-provider budget without
first creating a WONBA account (email + password, rate-limited signup already in place via `SIGNUPS_PER_DAY`/
`tooFast`). It does **not**, by itself, cap the total real-dollar cost a single signed-in account can run up.
`limit_user` (default 600/day) is a **count** of weight-adjusted calls, not a **dollar** budget: nothing in
`server/src/models.ts` or anywhere else in this codebase tracks or sums a real per-call cost estimate (checked:
`models.ts` has no price/cost/USD field on any tier or provider row — only the `weights` used for the count limit).
A single signed-in account could call the most expensive ("max") tier repeatedly, up to its daily count limit, and
that would cost real money proportional to whatever that provider actually charges per call — a count cap does not
know or bound that in currency terms.

Building real per-call dollar-cost tracking is **not a trivial addition** given what exists today: it would need a
real $-per-request (or $-per-token) figure for every provider/tier/model combination the owner has configured
(many, with very different pricing, some free-tier), summed per account per period, with its own settings UI and
its own limit — a materially bigger change than this gate. It is left as an explicit, separate follow-up item, not
silently skipped: **"add a real per-account $-cost cap, not just a call-count cap."** This file states that
plainly so the owner is not given false comfort that today's fix is a full cost cap — it is specifically and only
the anonymous-visitor gate the owner asked for.

## 3. Tests

`server/test/worker.test.mjs` (`npm test`, a real `wrangler dev` with a real D1-backed Durable Object, no real
provider keys — every chat is answered by the Workers-AI stand-in) now covers:
- an anonymous `POST /api/chat` is refused `401` with the sign-in message, not silently processed and not a `500`;
- a signed-in user's chat still works exactly as before (signup → Bearer token → chat → 200, counted against
  `limit_user` as before);
- the owner's `x-owner-key` chat path is unaffected;
- `/api/usage` for an anonymous caller still reports sanely (`limit_anon` still read, `used` still tracked, even
  though it can no longer be spent through `/api/chat`);
- the existing daily-limit test was moved to a signed-in account (an anonymous caller can no longer reach `/api/chat`
  at all, so the old "visitor hits the daily cap" scenario no longer applies to an anonymous caller and was
  rewritten against `limit_user` instead).
