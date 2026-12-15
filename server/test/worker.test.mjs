// The real server, run locally by wrangler (workerd) with its database, and asked like a browser would ask it.
// The model providers have no keys here, so a chat is answered by the stand-in for Workers AI (test/fake-ai-entry.ts).
// Run: npm test   (from server/)
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const OWNER = "test-owner-key-123456";
const PROXY = "test-proxy-key-0123456789";
const ORIGIN = "http://localhost:8788";
let base = "", child = null, dir = "";

const freePort = () => new Promise((ok, no) => {
  const s = createServer();
  s.once("error", no);
  s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); });
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

before(async () => {
  dir = mkdtempSync(join(tmpdir(), "wonba-server-test-"));
  const cfg = join(dir, "wrangler.toml");
  // the same server as wrangler.toml, without the Workers AI binding (it needs a Cloudflare account even locally)
  writeFileSync(cfg, [
    'name = "wonba-api-test"',
    `main = ${JSON.stringify(join(root, "test", "fake-ai-entry.ts"))}`,
    'compatibility_date = "2026-11-01"',
    "[vars]",
    `ALLOWED_ORIGINS = "${ORIGIN}"`,
    'SIGNUPS_PER_DAY = "3"',
    "[[durable_objects.bindings]]", 'name = "STORE"', 'class_name = "Store"',
    "[[migrations]]", 'tag = "v1"', 'new_sqlite_classes = ["Store"]',
    "[[rules]]", 'type = "Text"', 'globs = ["**/*.sql"]', "fallthrough = true", "",
  ].join("\n"));
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  child = spawn(join(root, "node_modules", ".bin", "wrangler"), ["dev", "-c", cfg, "--port", String(port), "--ip", "127.0.0.1",
    "--persist-to", join(dir, "state"), "--var", `OWNER_KEY:${OWNER}`, "--var", "KEY_SECRET:0123456789abcdef0123456789",
    "--var", `PROXY_KEY:${PROXY}`], { cwd: root, detached: true, stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, WRANGLER_SEND_METRICS: "false", NO_UPDATE_NOTIFIER: "1", CI: "1" } });
  let log = "";
  child.stdout.on("data", (d) => { log += d; });
  child.stderr.on("data", (d) => { log += d; });
  let up = false;
  for (let i = 0; i < 120 && !up; i += 1) {
    try { up = (await fetch(`${base}/health`)).ok; } catch { /* still starting */ }
    if (!up && child.exitCode !== null) break;
    if (!up) await sleep(500);
  }
  if (!up) throw new Error(`the server did not start:\n${log.slice(-3000)}`);
  // no test reaches a real model provider (some need no key and would answer from CI): every model is switched off,
  // so a chat is answered by the stand-in for Workers AI
  const owner = { "x-owner-key": OWNER, "content-type": "application/json" };
  const list = await (await fetch(`${base}/api/owner/models`, { headers: owner })).json();
  for (const m of list.models) {
    const r = await fetch(`${base}/api/owner/models`, { method: "POST", headers: owner, body: JSON.stringify({ action: "update", id: m.id, enabled: false }) });
    if (!r.ok) throw new Error(`could not switch off model ${m.id}: ${r.status}`);
  }
});

after(() => {
  if (child !== null && child.exitCode === null) { try { process.kill(-child.pid, "SIGTERM"); } catch { child.kill("SIGTERM"); } }
  if (dir !== "") rmSync(dir, { recursive: true, force: true });
});

// every request comes "from" its own address unless a test says otherwise, so the per-minute limits do not mix tests up
let n = 0;
const nextIp = () => { n += 1; return `198.51.100.${n}`; };
async function call(method, path, { body, ip = nextIp(), headers = {}, raw } = {}) {
  const res = await fetch(base + path, { method, headers: { "cf-connecting-ip": ip, ...(body !== undefined || raw !== undefined ? { "content-type": "application/json" } : {}), ...headers },
    body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) });
  const text = await res.text();
  let json = null;
  try { json = JSON.parse(text); } catch { /* a page, not JSON */ }
  return { status: res.status, json, text, headers: res.headers };
}
const chat = (opts = {}) => call("POST", "/api/chat", { body: { model: "wonba-fast", messages: [{ role: "user", content: "hi" }] }, ...opts });
// a signed-in account for chat tests: /api/chat now requires one (see docs/systems/require-signin-for-ai.md), so
// every chat test below needs its own account's Bearer token instead of answering anonymously
let chatAccountSeq = 0;
async function freshAuth() {
  chatAccountSeq += 1;
  const su = await call("POST", "/api/auth/signup", { body: { email: `chat-test-${String(chatAccountSeq)}@example.com`, password: "correct-horse-chat" } });
  assert.equal(su.status, 200, su.text);
  return { authorization: `Bearer ${su.json.token}` };
}

test("health, and the deep check that reads the database", async () => {
  const h = await call("GET", "/health");
  assert.equal(h.status, 200);
  assert.deepEqual(h.json, { ok: true, service: "wonba-api" });
  const d = await call("GET", "/health?deep=1");
  assert.equal(d.status, 200);
  assert.equal(d.json.db.ok, true);
  assert.ok(d.json.db.migrations >= 21, `migrations: ${d.json.db.migrations}`);
  assert.equal(d.json.via_proxy, false);
});

test("unknown addresses and wrong methods get a clear answer", async () => {
  const u = await call("GET", "/api/nothing-here");
  assert.equal(u.status, 404);
  assert.equal(typeof u.json.error.message, "string");
  const m = await call("GET", "/api/chat");
  assert.equal(m.status, 405);
  assert.match(m.json.error.message, /POST/u);
});

test("CORS: only the site's own origins", async () => {
  const ok = await fetch(`${base}/api/chat`, { method: "OPTIONS", headers: { origin: ORIGIN } });
  assert.equal(ok.headers.get("access-control-allow-origin"), ORIGIN);
  const other = await fetch(`${base}/api/chat`, { method: "OPTIONS", headers: { origin: "https://evil.example" } });
  assert.equal(other.headers.get("access-control-allow-origin"), null);
});

test("chat requires sign-in: an anonymous visitor is refused with a clear message, not a silent answer or a 500", async () => {
  const ip = nextIp();
  const r = await chat({ ip });
  assert.equal(r.status, 401, r.text);
  assert.match(r.json.error.message, /سجّل الدخول|حساب/u);
  // the daily-limit path (limit_anon) is no longer reachable through /api/chat for an anonymous visitor: confirm
  // nothing was ever charged against it
  assert.equal((await call("GET", "/api/usage", { ip })).json.used, 0);
});

test("chat: bad requests are refused, a good one is answered and counted (signed-in account)", async () => {
  const ip = nextIp();
  const auth = await freshAuth();
  assert.equal((await call("POST", "/api/chat", { raw: "{not json", ip, headers: auth })).status, 400);
  assert.equal((await call("POST", "/api/chat", { body: { model: "wonba-fast", messages: [] }, ip, headers: auth })).status, 400);
  const r = await chat({ ip, headers: auth });
  assert.equal(r.status, 200, r.text);
  assert.match(r.json.choices[0].message.content, /backup/u);
  assert.equal(r.json.model, "wonba-fast");
  const u = await call("GET", "/api/usage", { ip, headers: auth });
  assert.equal(u.json.kind, "user");
  assert.equal(u.json.used, 1);
});

test("a web search: broken tool arguments from the model are answered, not a server error, and each step is timed", async () => {
  const auth = await freshAuth();
  const r = await call("POST", "/api/chat", { headers: auth, body: { model: "wonba-medium", search: true,
    messages: [{ role: "user", content: "SEARCHTEST ابحث عن رقم هاتف" }] } });
  assert.equal(r.status, 200, r.text);
  assert.match(r.json.choices[0].message.content, /searched: the page was not an address/u);
  const steps = r.json.search_log.map((e) => e.step);
  assert.ok(steps.includes("model") && steps.includes("read"), JSON.stringify(r.json.search_log));
  for (const e of r.json.search_log) assert.equal(typeof e.ms, "number");
});

test("the second address: the visitor's own address counts, and only with the shared key", async () => {
  // this used to prove ipOf()/the proxy header through /api/chat's anonymous usage counter, but an anonymous
  // caller can no longer reach /api/chat at all (see the sign-in-required test above) — /api/pages is still
  // anonymous-reachable and still counts its daily limit by the very same caller.subject = "ip:" + ipOf(req, env),
  // so it proves exactly the same ipOf()/proxy-trust logic
  const worker = "2a06:98c0:3600::103";                     // what Cloudflare shows for everything that comes through a Worker
  const visitor = "203.0.113.200";
  const viaProxy = { "x-wonba-proxy": PROXY, "x-wonba-client-ip": visitor };
  assert.equal((await call("GET", "/health?deep=1", { ip: worker, headers: viaProxy })).json.via_proxy, true);
  const page = (ip, headers) => call("POST", "/api/pages", { body: { html: "<p>x</p>" }, ip, headers });
  for (let i = 0; i < 10; i += 1) assert.equal((await page(worker, viaProxy)).status, 200, `page ${String(i)} via proxy`);
  assert.equal((await page(worker, viaProxy)).status, 429, "11th for that visitor, through the proxy: refused");
  assert.equal((await page(visitor, {})).status, 429, "the same visitor address directly: shares the same, now-used-up count");
  assert.equal((await page(worker, {})).status, 200, "the shared worker address on its own: its own, still-unused count");
  // without the key (or with a wrong one) the header is not believed
  const forged = { "x-wonba-proxy": "wrong-key-wrong-key-wrong", "x-wonba-client-ip": "203.0.113.88" };
  assert.equal((await call("GET", "/health?deep=1", { ip: "192.0.2.10", headers: forged })).json.via_proxy, false);
  assert.equal((await page("192.0.2.10", forged)).status, 200, "forged header not believed: counted for 192.0.2.10 itself");
  assert.equal((await page("203.0.113.88", {})).status, 200, "the forged client-ip never actually got a count");
});

test("accounts: sign up, sign in, me, sign out", async () => {
  const ip = nextIp();
  const bad = await call("POST", "/api/auth/signup", { body: { email: "not-an-email", password: "12345678" }, ip });
  assert.equal(bad.status, 400);
  assert.equal((await call("POST", "/api/auth/signup", { body: { email: "a@example.com", password: "short" }, ip })).status, 400);
  const s = await call("POST", "/api/auth/signup", { body: { email: "A@Example.com ", password: "correct-horse" }, ip });
  assert.equal(s.status, 200, s.text);
  assert.equal(s.json.email, "a@example.com");
  assert.equal((await call("POST", "/api/auth/signup", { body: { email: "a@example.com", password: "another-one" } })).status, 409);
  assert.equal((await call("POST", "/api/auth/login", { body: { email: "a@example.com", password: "wrong-password" } })).status, 401);
  const l = await call("POST", "/api/auth/login", { body: { email: "a@example.com", password: "correct-horse" } });
  assert.equal(l.status, 200);
  const me = await call("GET", "/api/auth/me", { headers: { authorization: `Bearer ${l.json.token}` } });
  assert.equal(me.status, 200);
  assert.equal(me.json.email, "a@example.com");
  assert.equal(me.json.usage.limit, 600);
  assert.equal((await call("POST", "/api/auth/logout", { headers: { authorization: `Bearer ${l.json.token}` }, body: {} })).status, 200);
  assert.equal((await call("GET", "/api/auth/me", { headers: { authorization: `Bearer ${l.json.token}` } })).status, 401);
});

test("an account waits after many wrong passwords, from any address, even with the right one", async () => {
  const email = "locked@example.com";
  assert.equal((await call("POST", "/api/auth/signup", { body: { email, password: "the-right-one" } })).status, 200);
  for (let i = 0; i < 8; i += 1) {
    assert.equal((await call("POST", "/api/auth/login", { body: { email, password: `wrong-${i}-xxxx` } })).status, 401);
  }
  const r = await call("POST", "/api/auth/login", { body: { email, password: "the-right-one" } });
  assert.equal(r.status, 429);
  assert.match(r.json.error.message, /ربع ساعة/u);
  // another account is not affected
  assert.equal((await call("POST", "/api/auth/login", { body: { email: "a@example.com", password: "correct-horse" } })).status, 200);
});

test("a wrong current password counts too, and a right sign-in clears the count", async () => {
  const email = "change@example.com";
  const s = await call("POST", "/api/auth/signup", { body: { email, password: "first-password" } });
  const auth = { authorization: `Bearer ${s.json.token}` };
  const w = await call("POST", "/api/auth/password", { body: { current: "not-it-at-all", next: "second-password" }, headers: auth });
  assert.equal(w.status, 403);
  for (let i = 0; i < 3; i += 1) assert.equal((await call("POST", "/api/auth/login", { body: { email, password: `bad-${i}-xxxx` } })).status, 401);
  assert.equal((await call("POST", "/api/auth/login", { body: { email, password: "first-password" } })).status, 200);
  for (let i = 0; i < 7; i += 1) assert.equal((await call("POST", "/api/auth/login", { body: { email, password: `bad2-${i}-xxx` } })).status, 401);
  assert.equal((await call("POST", "/api/auth/login", { body: { email, password: "first-password" } })).status, 200, "7 after a good sign-in is under the limit");
  const ok = await call("POST", "/api/auth/password", { body: { current: "first-password", next: "second-password" }, headers: auth });
  assert.equal(ok.status, 200);
  assert.equal((await call("POST", "/api/auth/login", { body: { email, password: "second-password" } })).status, 200);
});

test("new accounts from one address are limited per day (SIGNUPS_PER_DAY = 3 here)", async () => {
  const ip = "198.18.0.9";
  for (let i = 0; i < 3; i += 1) {
    assert.equal((await call("POST", "/api/auth/signup", { body: { email: `many${i}@example.com`, password: "password-123" }, ip })).status, 200);
  }
  assert.equal((await call("POST", "/api/auth/signup", { body: { email: "taken@example.com", password: "password-123" }, ip: "198.18.0.10" })).status, 200);
  const dup = await call("POST", "/api/auth/signup", { body: { email: "many0@example.com", password: "password-123" }, ip });
  assert.equal(dup.status, 409, "a taken e-mail still says so");
  const r = await call("POST", "/api/auth/signup", { body: { email: "many3@example.com", password: "password-123" }, ip });
  assert.equal(r.status, 429);
  assert.match(r.json.error.message, /حسابات كثيرة/u);
  assert.equal((await call("POST", "/api/auth/signup", { body: { email: "elsewhere@example.com", password: "password-123" }, ip: "198.18.0.11" })).status, 200);
});

test("published pages: served with their own address, bad addresses are 404, unsafe file names refused", async () => {
  const p = await call("POST", "/api/pages", { body: { html: "<!doctype html><title>t</title><p>hello</p>", title: "t" } });
  assert.equal(p.status, 200, p.text);
  const id = p.json.id;
  const page = await call("GET", `/p/${id}`);
  assert.equal(page.status, 200);
  assert.match(page.text, /hello/u);
  assert.match(page.headers.get("content-security-policy") ?? "", /form-action 'none'/u);
  const site = await call("POST", "/api/pages", { body: { files: { "index.html": "<p>home</p>", "about.html": "<p>about us</p>", "css/s.css": "p{}" } } });
  assert.equal(site.status, 200, site.text);
  assert.match((await call("GET", `/p/${site.json.id}/about.html`)).text, /about us/u);
  assert.equal((await call("GET", `/p/${site.json.id}/css/s.css`)).headers.get("content-type"), "text/css; charset=utf-8");
  assert.equal((await call("GET", `/p/${site.json.id}/%E0%A4%A`)).status, 404, "a broken % escape is not a server error");
  assert.equal((await call("GET", `/p/${site.json.id}/missing.html`)).status, 404);
  assert.equal((await call("POST", "/api/pages", { body: { files: { "index.html": "x", "../up.html": "x" } } })).status, 400);
  assert.equal((await call("POST", "/api/pages", { body: { files: { "about.html": "no home page" } } })).status, 400);
});

test("new pages per day: 10 for a visitor without an account, updates still allowed", async () => {
  const ip = "198.18.1.1";
  let first = "";
  for (let i = 0; i < 10; i += 1) {
    const r = await call("POST", "/api/pages", { body: { html: `<p>${i}</p>` }, ip });
    assert.equal(r.status, 200, r.text);
    if (i === 0) first = r.json.id;
  }
  const over = await call("POST", "/api/pages", { body: { html: "<p>11</p>" }, ip });
  assert.equal(over.status, 429);
  const upd = await call("POST", "/api/pages", { body: { html: "<p>updated</p>", id: first }, ip });
  assert.equal(upd.status, 200);
  assert.equal(upd.json.id, first);
  assert.match((await call("GET", `/p/${first}`)).text, /updated/u);
});

test("owner routes: refused without the key, open with it, keys never returned", async () => {
  assert.equal((await call("GET", "/api/owner/models", { headers: { "x-owner-key": "wrong" } })).status, 403);
  const r = await call("GET", "/api/owner/models", { headers: { "x-owner-key": OWNER } });
  assert.equal(r.status, 200);
  assert.ok(Array.isArray(r.json.models) && r.json.models.length > 0);
  for (const m of r.json.models) assert.ok(!("api_key" in m) && !("key_enc" in m));
});

test("the daily limit for a signed-in account: refused with a clear message once used up (and nothing is charged for a refusal)", async () => {
  // an anonymous visitor can no longer reach /api/chat at all (see the sign-in-required test above), so the
  // visitor-facing daily cap this used to exercise is now limit_user, not limit_anon
  const set = await call("POST", "/api/owner/models", { headers: { "x-owner-key": OWNER }, body: { action: "limits", limit_anon: 40, limit_user: 2 } });
  assert.equal(set.status, 200, set.text);
  const ip = "198.18.2.2";
  const auth = await freshAuth();
  assert.equal((await chat({ ip, headers: auth })).status, 200);
  assert.equal((await chat({ ip, headers: auth })).status, 200);
  const r = await chat({ ip, headers: auth });
  assert.equal(r.status, 429);
  assert.match(r.json.error.message, /للحد اليومي/u);
  assert.equal((await call("GET", "/api/usage", { ip, headers: auth })).json.used, 2);
  await call("POST", "/api/owner/models", { headers: { "x-owner-key": OWNER }, body: { action: "limits", limit_anon: 40, limit_user: 600 } });
});

test("/api/usage for an anonymous caller still reports sanely (limit_anon is read, just no longer spendable through /api/chat)", async () => {
  const ip = nextIp();
  const u = await call("GET", "/api/usage", { ip });
  assert.equal(u.status, 200);
  assert.equal(u.json.kind, "anon");
  assert.equal(u.json.used, 0);
  assert.equal(typeof u.json.limit_anon, "number");
});

test("Bing's redirect links become the real addresses (read and shown as they are)", async (t) => {
  let bingTarget;
  try {
    ({ bingTarget } = await import("../src/search.ts"));
  } catch (e) {
    t.skip(`this Node cannot load TypeScript directly (${e.code ?? e.message})`);
    return;
  }
  const real = "https://ar.wikipedia.org/wiki/%D8%B1%D9%82%D9%85";
  const b64 = Buffer.from(real).toString("base64").replace(/\+/gu, "-").replace(/\//gu, "_").replace(/=+$/u, "");
  assert.equal(bingTarget(`https://www.bing.com/ck/a?!&&p=8530&ptn=3&ver=2&hsh=4&u=a1${b64}&ntb=1`), real);
  assert.equal(bingTarget(`https://www.bing.com/ck/a?!&amp;&amp;p=1&amp;u=a1${b64}&amp;ntb=1`), real);
  assert.equal(bingTarget("https://example.com/page"), "https://example.com/page");
  assert.equal(bingTarget("https://www.bing.com/ck/a?!&&p=1&u=a1bm90IGEgdXJs&ntb=1").startsWith("https://www.bing.com/"), true, "not an address inside: kept");
});


test("model development data (/api/models/lab): owner only, real level rows with their facts, no made-up records", async () => {
  assert.equal((await call("GET", "/api/models/lab")).status, 403, "a visitor is refused");
  assert.equal((await call("GET", "/api/models/lab", { headers: { "x-owner-key": "wrong" } })).status, 403, "a wrong owner key is refused");
  const r = await call("GET", "/api/models/lab", { headers: { "x-owner-key": OWNER } });
  assert.equal(r.status, 200);
  const levels = await call("GET", "/api/owner/models", { headers: { "x-owner-key": OWNER } });
  const models = (levels.json.models ?? []).map((m) => m.model).filter(Boolean);
  for (const m of models) assert.ok(r.json.inventory.some((x) => x.id === m), `level model ${m} is in the inventory`);
  const backup = r.json.inventory.filter((x) => x.level === "backup");
  assert.ok(backup.length >= 1, "the free backup models are listed");
  for (const x of r.json.inventory) {
    if (x.open_weight === false) assert.equal(x.trainable_here, false, `${x.id}: an API-only model is never trainable`);
  }
  for (const k of ["weight_training", "adapter_training", "memory_improvement", "skill_acquisition", "prompt_optimization"]) {
    assert.ok(Array.isArray(r.json.kinds[k]), `kind ${k} is listed separately`);
  }
  assert.equal(typeof r.json.registry_source.ok, "boolean");
  if (!r.json.registry_source.ok) assert.equal(r.json.registry, null, "an unreadable registry is reported, not filled in");
  assert.ok(Array.isArray(r.json.inference.today));
});

test("skill-acquisition bridge (/api/skills/request, /api/skills/status): real routes, honest about what is not configured", async () => {
  // the bridge to the real engine (GitHub Actions) is a GH_DISPATCH_TOKEN secret the project owner adds; this test
  // run has none, so a request must say so plainly rather than pretend to queue a run it cannot start
  const empty = await call("POST", "/api/skills/request", { body: { request: "" } });
  assert.equal(empty.status, 400);
  assert.match(empty.json.error.message, /وصف/u);
  const tooLong = await call("POST", "/api/skills/request", { body: { request: "x".repeat(2001) } });
  assert.equal(tooLong.status, 400);
  const noSecret = await call("POST", "/api/skills/request", { body: { request: "أحتاج مهارة لشيء ما" } });
  assert.equal(noSecret.status, 503, noSecret.text);
  assert.match(noSecret.json.error.message, /GH_DISPATCH_TOKEN/);
  // the status route reads the real "shots" branch of the real public repository on GitHub (raw.githubusercontent.com);
  // a request id nobody ever dispatched is genuinely not there yet, which is "pending", not an error
  const badId = await call("GET", "/api/skills/status?id=" + encodeURIComponent("not a valid id!"));
  assert.equal(badId.status, 400);
  const unknown = await call("GET", "/api/skills/status?id=this-id-was-never-dispatched-by-any-test");
  assert.equal(unknown.status, 200, unknown.text);
  assert.equal(unknown.json.status, "pending");
});

test("GPU training bridge (/api/models/gpu_train): owner only, validates input, honest about what is not configured", async () => {
  // never reachable without the owner (this real, paid, cloud-GPU action must never be anonymous or any signed-in user)
  const anon = await call("POST", "/api/models/gpu_train", { body: { model: "Qwen/Qwen2.5-7B-Instruct" } });
  assert.equal(anon.status, 403);
  const email = "gpu-owner@example.com";
  const su = await call("POST", "/api/auth/signup", { body: { email, password: "correct-horse-1" } });
  assert.equal(su.status, 200, su.text);
  const notOwner = await call("POST", "/api/models/gpu_train", { headers: { authorization: `Bearer ${su.json.token}` }, body: { model: "Qwen/Qwen2.5-7B-Instruct" } });
  assert.equal(notOwner.status, 403, "a signed-in account that is not the owner is refused, same as /api/models/lab");

  const owner = { "x-owner-key": OWNER };
  const noModel = await call("POST", "/api/models/gpu_train", { headers: owner, body: {} });
  assert.equal(noModel.status, 400);
  const badModel = await call("POST", "/api/models/gpu_train", { headers: owner, body: { model: "not a valid id!" } });
  assert.equal(badModel.status, 400);
  const badBudget = await call("POST", "/api/models/gpu_train", { headers: owner, body: { model: "Qwen/Qwen2.5-7B-Instruct", budget_minutes: 10000 } });
  assert.equal(badBudget.status, 400);
  // the bridge to the real engine (GitHub Actions + RunPod) needs a GH_DISPATCH_TOKEN secret this test run has none of;
  // it must say so plainly rather than pretend to queue a real, paid GPU run it cannot start
  const noSecret = await call("POST", "/api/models/gpu_train", { headers: owner, body: { model: "Qwen/Qwen2.5-7B-Instruct" } });
  assert.equal(noSecret.status, 503, noSecret.text);
  assert.match(noSecret.json.error.message, /GH_DISPATCH_TOKEN/);
  assert.match(noSecret.json.error.message, /RUNPOD_API_KEY/);
});

test("custom agents (website): signed-in only, CRUD scoped to one account, tool names are opaque labels not a server-checked catalogue", async () => {
  // not signed in: a clear refusal, never a silent empty list
  const anon = await call("GET", "/api/custom_agents");
  assert.equal(anon.status, 401);

  const email = "agents-owner@example.com";
  const su = await call("POST", "/api/auth/signup", { body: { email, password: "correct-horse-1" } });
  assert.equal(su.status, 200, su.text);
  const auth = { authorization: `Bearer ${su.json.token}` };

  const empty = await call("GET", "/api/custom_agents", { headers: auth });
  assert.equal(empty.status, 200);
  assert.deepEqual(empty.json.agents, []);

  // invalid: no instructions, or a tool name with an uppercase letter (not the lowercase shape the client ever sends)
  assert.equal((await call("POST", "/api/custom_agents", { body: { name: "a", instructions: "" }, headers: auth })).status, 400);
  assert.equal((await call("POST", "/api/custom_agents", { body: { name: "a", instructions: "x", tools: ["Read_File"] }, headers: auth })).status, 400);

  const created = await call("POST", "/api/custom_agents", {
    body: { name: "كاتب الملفات", instructions: "اكتب ملاحظات فقط، ولا تشغّل أي أمر.", tools: ["write_file", "list_files"] },
    headers: auth,
  });
  assert.equal(created.status, 200, created.text);
  const id = created.json.agent.id;
  assert.deepEqual(created.json.agent.tools, ["write_file", "list_files"]);

  const list = await call("GET", "/api/custom_agents", { headers: auth });
  assert.equal(list.json.agents.length, 1);
  assert.equal(list.json.agents[0].id, id);

  const got = await call("GET", `/api/custom_agents/${id}`, { headers: auth });
  assert.equal(got.status, 200);
  assert.equal(got.json.agent.name, "كاتب الملفات");

  const updated = await call("POST", `/api/custom_agents/${id}/update`, { body: { tools: ["write_file"] }, headers: auth });
  assert.equal(updated.status, 200);
  assert.deepEqual(updated.json.agent.tools, ["write_file"]);
  assert.equal(updated.json.agent.name, "كاتب الملفات", "a field left out of the update keeps its old value");

  // a second account never sees or can touch the first account's agent
  const su2 = await call("POST", "/api/auth/signup", { body: { email: "other-agents@example.com", password: "correct-horse-2" } });
  const auth2 = { authorization: `Bearer ${su2.json.token}` };
  assert.equal((await call("GET", "/api/custom_agents", { headers: auth2 })).json.agents.length, 0);
  assert.equal((await call("GET", `/api/custom_agents/${id}`, { headers: auth2 })).status, 404);
  assert.equal((await call("POST", `/api/custom_agents/${id}/delete`, { body: {}, headers: auth2 })).status, 404);

  assert.equal((await call("POST", `/api/custom_agents/${id}/delete`, { body: {}, headers: auth })).status, 200);
  assert.equal((await call("GET", `/api/custom_agents/${id}`, { headers: auth })).status, 404);
});

test("background Custom Agent runs: eligibility is enforced, GH_DISPATCH_TOKEN is not configured here so a run is created but marked dispatch_failed (never a silent fake 'queued'), and a tool outside the allow-list is refused even through this path", async () => {
  const email = "bg-agents-owner@example.com";
  const su = await call("POST", "/api/auth/signup", { body: { email, password: "correct-horse-3" } });
  assert.equal(su.status, 200, su.text);
  const auth = { authorization: `Bearer ${su.json.token}` };

  // an agent with a machine-only tool (run_command) is never eligible for background mode
  const localAgent = await call("POST", "/api/custom_agents", {
    body: { name: "محلي", instructions: "x", tools: ["run_command", "write_file"] }, headers: auth,
  });
  assert.equal(localAgent.status, 200, localAgent.text);
  const notEligible = await call("POST", "/api/custom_agents/runs", {
    body: { agent_id: localAgent.json.agent.id, task: "جرّب شيئاً" }, headers: auth,
  });
  assert.equal(notEligible.status, 400);
  assert.match(notEligible.json.error.message, /run_command/);

  // an agent whose whole allow-list is background-eligible: the run is created for real
  const cloudAgent = await call("POST", "/api/custom_agents", {
    body: { name: "كاتب سحابي", instructions: "اكتب ملاحظة في ملف.", tools: ["write_file", "read_file", "list_files"] },
    headers: auth,
  });
  assert.equal(cloudAgent.status, 200, cloudAgent.text);
  const started = await call("POST", "/api/custom_agents/runs", {
    body: { agent_id: cloudAgent.json.agent.id, task: "اكتب ملاحظة" }, headers: auth,
  });
  assert.equal(started.status, 200, started.text);
  const runId = started.json.run_id;
  assert.ok(runId);
  // this test server has no GH_DISPATCH_TOKEN configured (same as the skills-bridge test above): the row is still
  // created (inspectable), but honestly marked dispatch_failed, never a fake "queued"
  assert.equal(started.json.status, "dispatch_failed");
  assert.match(started.json.note, /GH_DISPATCH_TOKEN/);

  const got = await call("GET", `/api/custom_agents/runs/${runId}`, { headers: auth });
  assert.equal(got.status, 200);
  assert.equal(got.json.run.status, "dispatch_failed");
  assert.deepEqual(got.json.run.tools, ["write_file", "read_file", "list_files"]);

  // a second account never sees this run
  const su2 = await call("POST", "/api/auth/signup", { body: { email: "other-bg-agents@example.com", password: "correct-horse-4" } });
  const auth2 = { authorization: `Bearer ${su2.json.token}` };
  assert.equal((await call("GET", `/api/custom_agents/runs/${runId}`, { headers: auth2 })).status, 404);

  // the real enforcement point for this whole path: a run-scoped token is needed, and even with a *valid* token,
  // a tool outside this run's own allow-list snapshot (run_command was never in it) is refused, never executed —
  // this is the server-side re-implementation of the exact check runProvider() does client-side for a live tab.
  const noToken = await call("POST", `/api/custom_agents/runs/${runId}/tool`, { body: { token: "wrong", name: "write_file", args: {} } });
  assert.equal(noToken.status, 403);

  // the real token is never returned to the signed-in user's own browser by design (see
  // docs/systems/web-persistent-agent-runs.md) — only the project owner can see it, the one diagnostic exception,
  // which is also the only way this test can reach the /tool route the way the real Actions runner would.
  const owner = { "x-owner-key": OWNER };
  const diag = await call("GET", `/api/custom_agents/runs/${runId}`, { headers: owner });
  assert.equal(diag.status, 200);
  const token = diag.json.run.token;
  assert.ok(token);

  // with the real token: a tool outside this run's own allow-list snapshot (run_command was never offered to this
  // agent) is refused and never executed — this is the real, server-side re-implementation of the exact check
  // runProvider() already does client-side for a live tab, now proven for the background path too.
  const refused = await call("POST", `/api/custom_agents/runs/${runId}/tool`, { body: { token, name: "run_command", args: { command: "ls" } } });
  assert.equal(refused.status, 200);
  assert.equal(refused.json.ok, false);
  assert.match(refused.json.error, /not allowed/);

  // a tool that IS in this run's allow-list is actually executed, for real, against this run's own cloud workspace
  const wrote = await call("POST", `/api/custom_agents/runs/${runId}/tool`, { body: { token, name: "write_file", args: { path: "note.txt", content: "hi" } } });
  assert.equal(wrote.status, 200);
  assert.equal(wrote.json.ok, true);
  const read = await call("POST", `/api/custom_agents/runs/${runId}/tool`, { body: { token, name: "read_file", args: { path: "note.txt" } } });
  assert.equal(read.status, 200);
  assert.equal(read.json.result, "hi");

  // the real per-step checklist UI (docs/systems/web-agent-step-checklist.md) reads exactly this persisted `log`
  // array, incrementally, while a run is in flight — so it must already hold one entry per real tool call, in the
  // order they actually happened, each with the real tool name and real ok/error, BEFORE the run ever finishes.
  const midRun = await call("GET", `/api/custom_agents/runs/${runId}`, { headers: auth });
  assert.equal(midRun.status, 200);
  const midLog = midRun.json.run.log;
  assert.equal(midLog.length, 3, JSON.stringify(midLog));
  assert.deepEqual(midLog.map((e) => [e.kind, e.name, e.ok]), [
    ["tool", "run_command", false],
    ["tool", "write_file", true],
    ["tool", "read_file", true],
  ]);
  assert.equal(midRun.json.run.status, "running");

  // finishing the run: status transitions for real, and a second /finish on an already-finished run is refused
  const finished = await call("POST", `/api/custom_agents/runs/${runId}/finish`, { body: { token, status: "done", result: "تمت الملاحظة" } });
  assert.equal(finished.status, 200);
  const afterFinish = await call("GET", `/api/custom_agents/runs/${runId}`, { headers: auth });
  assert.equal(afterFinish.json.run.status, "done");
  assert.equal(afterFinish.json.run.result, "تمت الملاحظة");
  // the checklist's last real step: a "finish" entry appended after the three tool-call entries, never replacing them
  assert.equal(afterFinish.json.run.log.length, 4);
  assert.deepEqual(afterFinish.json.run.log[3], { t: afterFinish.json.run.log[3].t, kind: "finish", status: "done" });
  assert.equal((await call("POST", `/api/custom_agents/runs/${runId}/finish`, { body: { token, status: "done", result: "x" } })).status, 409);
  assert.equal((await call("POST", `/api/custom_agents/runs/${runId}/tool`, { body: { token, name: "write_file", args: { path: "a", content: "b" } } })).status, 409);
});

test("real skill list (/api/skills/list): the actual wonba/skills/builtin folders on GitHub, not a simulated list", async () => {
  // this route makes a real, live call to api.github.com (no secret needed, unlike skill-acquisition): it is skipped
  // here, not faked, when that is not reachable from this test run (e.g. this sandbox's outbound network rules, or a
  // transient GitHub rate limit) rather than asserting a false pass or a false failure either way
  const r = await call("GET", "/api/skills/list");
  if (r.status !== 200) {
    assert.ok(r.json?.error?.message, "an unreachable GitHub is reported plainly, not silently empty");
    console.log(`  (skipped: GitHub was not reachable from this test run: ${r.status})`);
    return;
  }
  assert.ok(Array.isArray(r.json.skills), "skills is a real array");
  assert.ok(r.json.skills.length > 5, "the repository really has more than a handful of builtin skills");
  assert.ok(r.json.skills.includes("frontend-design"), "a skill folder known to exist is in the list");
  // a second call within the cache window answers from the cache (no new GitHub request), still the same data
  const again = await call("GET", "/api/skills/list");
  assert.deepEqual(again.json.skills, r.json.skills);
});

test("notifications: a real row is created when a background Custom Agent run really finishes, scoped per-account, mark-as-read works, and no RESEND_API_KEY is configured here so emailed stays false (never a false 'sent')", async () => {
  // not signed in: a clear refusal, never a silent empty list
  assert.equal((await call("GET", "/api/notifications")).status, 401);

  const email = "notif-owner@example.com";
  const su = await call("POST", "/api/auth/signup", { body: { email, password: "correct-horse-5" } });
  assert.equal(su.status, 200, su.text);
  const auth = { authorization: `Bearer ${su.json.token}` };

  // starts empty
  const empty = await call("GET", "/api/notifications", { headers: auth });
  assert.equal(empty.status, 200);
  assert.deepEqual(empty.json.notifications, []);
  assert.equal(empty.json.unread, 0);

  // drive one real background Custom Agent run through to a real 'done' finish (same path proven in the background
  // Custom Agent runs test above), using the owner diagnostic to reach the Actions-runner-only /finish route
  const agent = await call("POST", "/api/custom_agents", {
    body: { name: "مراقب الإشعارات", instructions: "اكتب ملاحظة.", tools: ["write_file"] }, headers: auth,
  });
  assert.equal(agent.status, 200, agent.text);
  const started = await call("POST", "/api/custom_agents/runs", { body: { agent_id: agent.json.agent.id, task: "مهمة تجريبية" }, headers: auth });
  assert.equal(started.status, 200, started.text);
  const runId = started.json.run_id;
  const diag = await call("GET", `/api/custom_agents/runs/${runId}`, { headers: { "x-owner-key": OWNER } });
  const token = diag.json.run.token;
  assert.ok(token);
  const finished = await call("POST", `/api/custom_agents/runs/${runId}/finish`, { body: { token, status: "done", result: "تم" } });
  assert.equal(finished.status, 200, finished.text);

  const after = await call("GET", "/api/notifications", { headers: auth });
  assert.equal(after.status, 200);
  assert.equal(after.json.notifications.length, 1);
  assert.equal(after.json.unread, 1);
  const n = after.json.notifications[0];
  assert.equal(n.kind, "agent_run");
  assert.equal(n.ref_id, runId);
  assert.equal(n.read, false);
  // no RESEND_API_KEY is set on this test server (same standing state every other secret-gated route here is
  // tested with): the row still exists for real, and emailed honestly stays false, never a fake "sent" claim
  assert.equal(n.emailed, false);

  // a second account never sees the first account's notifications
  const su2 = await call("POST", "/api/auth/signup", { body: { email: "other-notif@example.com", password: "correct-horse-6" } });
  const auth2 = { authorization: `Bearer ${su2.json.token}` };
  const other = await call("GET", "/api/notifications", { headers: auth2 });
  assert.deepEqual(other.json.notifications, []);
  // and cannot mark the first account's notification read
  assert.equal((await call("POST", `/api/notifications/${n.id}/read`, { body: {}, headers: auth2 })).status, 404);

  // marking it read really flips read_at, for real, and only for its own owner
  const marked = await call("POST", `/api/notifications/${n.id}/read`, { body: {}, headers: auth });
  assert.equal(marked.status, 200);
  const afterRead = await call("GET", "/api/notifications", { headers: auth });
  assert.equal(afterRead.json.unread, 0);
  assert.equal(afterRead.json.notifications[0].read, true);
});

test("notifications: once RESEND_API_KEY is configured, a real email send is attempted with the right shape (bearer key, to, subject) — proven directly against server/src/notifications.ts, with a fake fetchImpl standing in for api.resend.com (the same dependency-injection shape gpu_train_ci.py's post() and this server's own fetchImpl parameter already use elsewhere), no real Resend account or network needed", async () => {
  // this one file is transpiled (esbuild, already a wrangler dependency — no new tooling added) straight to ESM so
  // it can be exercised directly, in-process, instead of standing up a whole second wrangler dev server just to
  // prove one outbound call's shape
  const esbuild = await import("esbuild");
  const outfile = join(dir, "notifications.mjs");
  esbuild.buildSync({ entryPoints: [join(root, "src", "notifications.ts")], bundle: false, format: "esm", outfile, platform: "neutral", target: "es2022" });
  const { notifyUser } = await import(`file://${outfile}`);

  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, auth: init.headers.Authorization, body: JSON.parse(init.body) });
    return new Response(JSON.stringify({ id: "stub-email-id" }), { status: 200 });
  };
  const statements = [];
  const fakeDb = {
    prepare: (text) => ({
      bind: (...params) => ({
        run: async () => { statements.push({ text, params }); },
        first: async () => {
          if (text.includes("FROM users")) return { email: "notif-unit@example.com" };
          return null;
        },
      }),
    }),
  };
  const env = { RESEND_API_KEY: "fake-resend-key-for-tests" };

  await notifyUser(fakeDb, env, fakeFetch, 42, "agent_run", "run-abc", "انتهى تشغيل وكيل مخصص", "تفاصيل التشغيل");

  assert.equal(calls.length, 1, "the real email call was really attempted");
  assert.equal(calls[0].url, "https://api.resend.com/emails", "the real Resend endpoint, unless RESEND_API_URL overrides it");
  assert.equal(calls[0].auth, "Bearer fake-resend-key-for-tests");
  assert.deepEqual(calls[0].body.to, ["notif-unit@example.com"]);
  assert.equal(calls[0].body.subject, "انتهى تشغيل وكيل مخصص");
  const insert = statements.find((s) => s.text.includes("INSERT INTO notifications"));
  assert.ok(insert, "the in-app row is inserted regardless of the email outcome");
  const update = statements.find((s) => s.text.includes("UPDATE notifications SET emailed_at"));
  assert.ok(update, "emailed_at is really set once the provider call succeeds");

  // with no RESEND_API_KEY at all (today's real default), the same function still inserts the row and never
  // attempts a network call — no fake "sent", and no crash just because the secret is missing
  const calls2 = [];
  const statements2 = [];
  const fakeDb2 = {
    prepare: (text) => ({
      bind: (...params) => ({
        run: async () => { statements2.push({ text, params }); },
        first: async () => (text.includes("FROM users") ? { email: "x@example.com" } : null),
      }),
    }),
  };
  await notifyUser(fakeDb2, {}, async (...a) => { calls2.push(a); return new Response("{}"); }, 7, "skill_request", "req-1", "t", "m");
  assert.equal(calls2.length, 0, "no RESEND_API_KEY: no network call is attempted at all");
  assert.ok(statements2.some((s) => s.text.includes("INSERT INTO notifications")), "the row is still created for real");
  assert.ok(!statements2.some((s) => s.text.includes("UPDATE notifications SET emailed_at")), "emailed_at is never touched when nothing was sent");
});
