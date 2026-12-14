// Conversations kept on the account (server/src/conversations.ts), on the real server run locally by wrangler with its
// database: saving and reading back, per-user isolation (two accounts, even with the same conversation id), stale
// copies, edits that remove messages, deletion that really deletes and is remembered for the other devices, limits,
// export, delete-all, the working-context profile, and everything still there after the server restarts.
// Run: node --test test/conversations.test.mjs   (from server/)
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
const ORIGIN = "http://localhost:8788";
let base = "", child = null, dir = "", cfg = "", port = 0;

const freePort = () => new Promise((ok, no) => {
  const s = createServer();
  s.once("error", no);
  s.listen(0, "127.0.0.1", () => { const { port: p } = s.address(); s.close(() => ok(p)); });
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function start() {
  child = spawn(join(root, "node_modules", ".bin", "wrangler"), ["dev", "-c", cfg, "--port", String(port), "--ip", "127.0.0.1",
    "--persist-to", join(dir, "state"), "--var", "OWNER_KEY:test-owner-key-conversations", "--var", "KEY_SECRET:0123456789abcdef0123456789"],
  { cwd: root, detached: true, stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, WRANGLER_SEND_METRICS: "false", NO_UPDATE_NOTIFIER: "1", CI: "1" } });
  let log = "";
  child.stdout.on("data", (d) => { log += d; });
  child.stderr.on("data", (d) => { log += d; });
  for (let i = 0; i < 120; i += 1) {
    try { if ((await fetch(`${base}/health`)).ok) return; } catch { /* still starting */ }
    if (child.exitCode !== null) break;
    await sleep(500);
  }
  throw new Error(`the server did not start:\n${log.slice(-3000)}`);
}
async function stop() {
  if (child === null || child.exitCode !== null) return;
  const done = new Promise((r) => child.once("exit", r));
  try { process.kill(-child.pid, "SIGTERM"); } catch { child.kill("SIGTERM"); }
  await Promise.race([done, sleep(10_000)]);
}

before(async () => {
  dir = mkdtempSync(join(tmpdir(), "wonba-conv-test-"));
  cfg = join(dir, "wrangler.toml");
  writeFileSync(cfg, [
    'name = "wonba-api-conv-test"',
    `main = ${JSON.stringify(join(root, "test", "fake-ai-entry.ts"))}`,
    'compatibility_date = "2026-11-01"',
    "[vars]", `ALLOWED_ORIGINS = "${ORIGIN}"`, 'SIGNUPS_PER_DAY = "50"',
    "[[durable_objects.bindings]]", 'name = "STORE"', 'class_name = "Store"',
    "[[migrations]]", 'tag = "v1"', 'new_sqlite_classes = ["Store"]',
    "[[rules]]", 'type = "Text"', 'globs = ["**/*.sql"]', "fallthrough = true", "",
  ].join("\n"));
  port = await freePort();
  base = `http://127.0.0.1:${port}`;
  await start();
});
after(async () => {
  await stop();
  if (dir !== "") rmSync(dir, { recursive: true, force: true });
});

let n = 0;
async function call(method, path, { body, token, ip } = {}) {
  n += 1;
  const res = await fetch(base + path, { method, headers: { "cf-connecting-ip": ip ?? `198.51.100.${n % 250}`, origin: ORIGIN,
    ...(body !== undefined ? { "content-type": "application/json" } : {}), ...(token ? { authorization: `Bearer ${token}` } : {}) },
  body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await res.text();
  let json = null;
  try { json = JSON.parse(text); } catch { /* not JSON */ }
  return { status: res.status, json, text, headers: res.headers };
}
async function account(email) {
  const r = await call("POST", "/api/auth/signup", { body: { email, password: "conversation-pass" }, ip: `203.0.113.${(n % 200) + 1}` });
  assert.equal(r.status, 200, r.text);
  return r.json.token;
}
const conv = (id, texts, updated, extra = {}) => ({
  id, title: (texts[0] ?? "").slice(0, 100), project: "", created: 1_700_000_000_000, updated,
  summary: "", summary_kind: "", meta: { decisions: [], tasks: { active: null, pending: [] }, files: [] },
  messages: texts.map((t, i) => ({ role: i % 2 === 0 ? "user" : "assistant", content: t, at: 1_700_000_000_000 + i })), ...extra,
});
let alice = "", bob = "";

test("signed out: refused, nothing is kept for an address", async () => {
  assert.equal((await call("GET", "/api/conversations")).status, 401);
  assert.equal((await call("POST", "/api/conversations/sync", { body: { items: [conv("c-anon", ["x"], 1)] } })).status, 401);
  assert.equal((await call("GET", "/api/profile")).status, 401);
  const bad = await call("GET", "/api/conversations", { token: "not-a-real-session-token" });
  assert.equal(bad.status, 401);
  assert.match(bad.json.error.message, /سجّل الدخول/u);
  assert.equal(bad.headers.get("access-control-allow-origin"), ORIGIN);
});

test("save, list, read back (all three ways)", async () => {
  alice = await account("alice-conv@example.com");
  bob = await account("bob-conv@example.com");
  const s = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0001", ["اسمي سالم", "أهلاً سالم", "ما اسمي؟"], 1000, { project: "متجر القهوة", summary: "ملخص", summary_kind: "extract" })] } });
  assert.equal(s.status, 200, s.text);
  assert.deepEqual(s.json.saved, [{ id: "chat-0001", updated: 1000 }]);
  const list = await call("GET", "/api/conversations", { token: alice });
  assert.equal(list.status, 200);
  assert.equal(list.json.items.length, 1);
  assert.equal(list.json.items[0].count, 3);
  assert.equal(list.json.items[0].project, "متجر القهوة");
  const one = await call("GET", "/api/conversations/chat-0001", { token: alice });
  assert.equal(one.status, 200);
  assert.deepEqual(one.json.messages.map((m) => m.content), ["اسمي سالم", "أهلاً سالم", "ما اسمي؟"]);
  assert.deepEqual(one.json.messages.map((m) => m.role), ["user", "assistant", "user"]);
  assert.equal(one.json.summary_kind, "extract");
  const got = await call("POST", "/api/conversations/get", { token: alice, body: { ids: ["chat-0001", "missing-0001"] } });
  assert.equal(got.json.items.length, 1);
  assert.deepEqual(got.json.more, []);
});

test("isolation: another account sees nothing, and the same id is a different conversation", async () => {
  assert.equal((await call("GET", "/api/conversations", { token: bob })).json.items.length, 0);
  assert.equal((await call("GET", "/api/conversations/chat-0001", { token: bob })).status, 404);
  assert.deepEqual((await call("POST", "/api/conversations/get", { token: bob, body: { ids: ["chat-0001"] } })).json.items, []);
  assert.deepEqual((await call("GET", "/api/conversations/export", { token: bob })).json.items, []);
  const s = await call("POST", "/api/conversations/sync", { token: bob, body: { items: [conv("chat-0001", ["رسالة بوب"], 5000)] } });
  assert.deepEqual(s.json.saved, [{ id: "chat-0001", updated: 5000 }]);
  assert.deepEqual((await call("GET", "/api/conversations/chat-0001", { token: bob })).json.messages.map((m) => m.content), ["رسالة بوب"]);
  const a = await call("GET", "/api/conversations/chat-0001", { token: alice });
  assert.deepEqual(a.json.messages.map((m) => m.content), ["اسمي سالم", "أهلاً سالم", "ما اسمي؟"], "alice's conversation is untouched");
  assert.equal((await call("POST", "/api/conversations/delete", { token: bob, body: { ids: ["chat-0001"] } })).json.deleted, 1);
  assert.equal((await call("GET", "/api/conversations/chat-0001", { token: alice })).status, 200, "bob's delete does not reach alice");
  await call("POST", "/api/profile", { token: alice, body: { profile: { v: 1, enabled: true, manual: "designer", evidence: [], updated: 42 } } });
  assert.equal((await call("GET", "/api/profile", { token: bob })).json.profile, null);
});

test("an older copy is refused as stale; edits that remove messages really remove them", async () => {
  const old = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0001", ["قديم"], 999)] } });
  assert.deepEqual(old.json.stale, ["chat-0001"]);
  assert.equal((await call("GET", "/api/conversations/chat-0001", { token: alice })).json.messages.length, 3);
  const more = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0001", ["اسمي سالم", "أهلاً سالم", "ما اسمي؟", "اسمك سالم"], 2000)] } });
  assert.deepEqual(more.json.saved, [{ id: "chat-0001", updated: 2000 }]);
  const edited = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0001", ["اسمي سالم وأنا مصمم", "أهلاً"], 3000)] } });
  assert.deepEqual(edited.json.saved, [{ id: "chat-0001", updated: 3000 }]);
  const back = await call("GET", "/api/conversations/chat-0001", { token: alice });
  assert.deepEqual(back.json.messages.map((m) => m.content), ["اسمي سالم وأنا مصمم", "أهلاً"]);
  assert.equal((await call("GET", "/api/conversations", { token: alice })).json.items[0].count, 2);
});

test("limits: message size, conversation size, items per request, bad ids", async () => {
  const big = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-big1", ["x".repeat(30_001)], 10)] } });
  assert.equal(big.status, 200);
  assert.equal(big.json.refused[0].id, "chat-big1");
  const huge = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-big2", Array.from({ length: 40 }, () => "y".repeat(26_000)), 10)] } });
  assert.match(huge.json.refused[0].reason, /أكبر من حد/u);
  const many = await call("POST", "/api/conversations/sync", { token: alice, body: { items: Array.from({ length: 11 }, (_, i) => conv(`chat-many${i}`, ["a"], 10)) } });
  assert.equal(many.status, 400);
  assert.equal((await call("GET", "/api/conversations/..%2Fx", { token: alice })).status, 400);
  const bad = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [{ id: "bad id with spaces", messages: [] }] } });
  assert.equal(bad.json.refused.length, 1);
  assert.equal((await call("GET", "/api/conversations", { token: alice })).json.items.length, 1, "nothing refused was kept");
});

test("delete really deletes, and the other devices are told", async () => {
  await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0002", ["محادثة ثانية"], 4000)] } });
  const d = await call("POST", "/api/conversations/delete", { token: alice, body: { ids: ["chat-0002"] } });
  assert.equal(d.json.deleted, 1);
  assert.equal((await call("GET", "/api/conversations/chat-0002", { token: alice })).status, 404);
  const list = await call("GET", "/api/conversations", { token: alice });
  assert.ok(list.json.deleted.some((x) => x.id === "chat-0002"));
  const export1 = await call("GET", "/api/conversations/export", { token: alice });
  assert.ok(!JSON.stringify(export1.json).includes("محادثة ثانية"), "no message of a deleted conversation is left");
  const again = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0002", ["محادثة ثانية"], 4000)] } });
  assert.deepEqual(again.json.gone, ["chat-0002"], "an old copy from another device does not bring it back");
  const newer = await call("POST", "/api/conversations/sync", { token: alice, body: { items: [conv("chat-0002", ["كُتبت بعد الحذف"], Date.now() + 60_000)] } });
  assert.equal(newer.json.saved.length, 1, "a newer conversation with that id is saved");
});

test("the profile is kept per account", async () => {
  const g = await call("GET", "/api/profile", { token: alice });
  assert.equal(g.json.profile.manual, "designer");
  assert.equal((await call("POST", "/api/profile", { token: alice, body: { profile: { blob: "z".repeat(70_000) } } })).status, 413);
  assert.equal((await call("POST", "/api/profile", { token: alice, body: { nothing: 1 } })).status, 400);
});

test("everything is still there after the server restarts", async () => {
  await stop();
  await start();
  const list = await call("GET", "/api/conversations", { token: alice });
  assert.equal(list.status, 200, list.text);
  assert.deepEqual(list.json.items.map((x) => x.id).sort(), ["chat-0001", "chat-0002"]);
  assert.deepEqual((await call("GET", "/api/conversations/chat-0001", { token: alice })).json.messages.map((m) => m.content), ["اسمي سالم وأنا مصمم", "أهلاً"]);
  assert.equal((await call("GET", "/api/profile", { token: alice })).json.profile.manual, "designer");
});

test("delete all needs the confirmation word, then removes every conversation of that account only", async () => {
  await call("POST", "/api/conversations/sync", { token: bob, body: { items: [conv("chat-bob1", ["بوب"], 10)] } });
  assert.equal((await call("POST", "/api/conversations/delete", { token: alice, body: { all: true } })).status, 400);
  const all = await call("POST", "/api/conversations/delete", { token: alice, body: { all: true, confirm: "delete-all" } });
  assert.equal(all.json.deleted, 2);
  assert.equal((await call("GET", "/api/conversations", { token: alice })).json.items.length, 0);
  assert.equal((await call("GET", "/api/conversations", { token: bob })).json.items.length, 1, "bob keeps his");
});
