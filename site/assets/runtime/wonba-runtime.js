/* WONBA runtime: the server side of a full-stack app built by WONBA, the same code in three places: the studio's preview
   (a worker inside the sandboxed preview, SQLite compiled to WebAssembly), the user's computer and any Node server
   (node:sqlite). It gives the app's own routes (server/api.js) a router, request validation, JSON errors, accounts with
   PBKDF2 password hashes, session tokens, roles, migrations and a log of every request. No dependencies.

   The app's server/api.js:
     api({
       "GET /api/products": async ({ db, query }) => db.all("SELECT * FROM products WHERE stock > 0"),
       "POST /api/orders": { auth: true, handler: async ({ db, user, body, validate }) => { ... } },
       "DELETE /api/admin/products/:id": { role: "admin", handler: async ({ db, params }) => { ... } },
     });
   A handler gets { method, path, params, query, body, headers, user, db, validate, error, log } and returns any JSON
   value (or reply(status, body)). Built in: POST /api/auth/register, /api/auth/login, /api/auth/logout,
   GET /api/auth/me, GET /api/health. The first account is the admin. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.WonbaRuntime = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const enc = new TextEncoder();
  const SESSION_DAYS = 30;
  const ITER = 100000;

  class HttpError extends Error {
    constructor(status, message, details) { super(message); this.status = status; this.details = details; }
  }
  const error = (status, message, details) => new HttpError(status, message, details);
  const REPLY = Symbol("reply");
  const reply = (status, body, headers) => ({ [REPLY]: true, status, body, headers: headers || {} });

  /* ---------------- base64 and passwords ---------------- */
  const b64 = (bytes) => {
    let s = "";
    for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
    return btoa(s);
  };
  const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const random = (n) => { const a = new Uint8Array(n); crypto.getRandomValues(a); return a; };
  const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  async function pbkdf2(password, salt, iter) {
    // the studio's preview runs the server in a worker without crypto.subtle: the page around it hashes instead
    if (typeof globalThis.__wonbaPbkdf2 === "function") return new Uint8Array(await globalThis.__wonbaPbkdf2(password, salt, iter));
    const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
    return new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, key, 256));
  }
  async function hashPassword(password) {
    const salt = random(16);
    return `pbkdf2$${ITER}$${b64(salt)}$${b64(await pbkdf2(password, salt, ITER))}`;
  }
  async function checkPassword(password, stored) {
    const p = String(stored || "").split("$");
    if (p.length !== 4 || p[0] !== "pbkdf2") return false;
    const got = await pbkdf2(password, unb64(p[2]), Number(p[1]));
    const want = unb64(p[3]);
    if (got.length !== want.length) return false;
    let diff = 0;
    for (let i = 0; i < got.length; i++) diff |= got[i] ^ want[i];          // the same time whatever matches
    return diff === 0;
  }

  /* ---------------- validation: validate(body, { name: "string|required|max:80", price: "number|min:0" }) ---------------- */
  const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
  function validate(body, rules) {
    const src = body && typeof body === "object" ? body : {};
    const out = {}, bad = {};
    for (const [field, spec] of Object.entries(rules || {})) {
      const parts = String(spec).split("|").map((x) => x.trim()).filter(Boolean);
      const type = parts.find((p) => ["string", "number", "int", "boolean", "email", "array", "object", "date"].includes(p)) || "string";
      const opt = (name) => { const p = parts.find((x) => x.startsWith(name + ":")); return p ? p.slice(name.length + 1) : null; };
      let v = src[field];
      if (v === undefined || v === null || v === "") {
        if (parts.includes("required")) bad[field] = "required";
        else if (opt("default") !== null) out[field] = type === "number" || type === "int" ? Number(opt("default")) : opt("default");
        continue;
      }
      if (type === "number" || type === "int") {
        v = typeof v === "string" ? Number(v.trim()) : v;
        if (typeof v !== "number" || !Number.isFinite(v) || (type === "int" && !Number.isInteger(v))) { bad[field] = type === "int" ? "must be a whole number" : "must be a number"; continue; }
        if (opt("min") !== null && v < Number(opt("min"))) { bad[field] = `must be at least ${opt("min")}`; continue; }
        if (opt("max") !== null && v > Number(opt("max"))) { bad[field] = `must be at most ${opt("max")}`; continue; }
      } else if (type === "boolean") {
        if (typeof v === "string") v = v === "true" || v === "1" || v === "on";
        v = !!v;
      } else if (type === "array") {
        if (!Array.isArray(v)) { bad[field] = "must be a list"; continue; }
        if (opt("max") !== null && v.length > Number(opt("max"))) { bad[field] = `at most ${opt("max")} items`; continue; }
      } else if (type === "object") {
        if (typeof v !== "object" || Array.isArray(v)) { bad[field] = "must be an object"; continue; }
      } else {
        v = String(v).trim();
        if (type === "email" && !EMAIL.test(v)) { bad[field] = "must be a valid email"; continue; }
        if (type === "date" && Number.isNaN(Date.parse(v))) { bad[field] = "must be a date"; continue; }
        if (opt("min") !== null && v.length < Number(opt("min"))) { bad[field] = `at least ${opt("min")} characters`; continue; }
        if (opt("max") !== null && v.length > Number(opt("max"))) { bad[field] = `at most ${opt("max")} characters`; continue; }
        const inList = opt("in");
        if (inList !== null && !inList.split(",").includes(v)) { bad[field] = `must be one of ${inList}`; continue; }
      }
      out[field] = v;
    }
    if (Object.keys(bad).length) throw new HttpError(400, "Invalid input: " + Object.entries(bad).map(([k, m]) => `${k} ${m}`).join(", "), bad);
    return out;
  }

  /* ---------------- routes ---------------- */
  function compile(routes) {
    const out = [];
    for (const [key, val] of Object.entries(routes || {})) {
      const m = /^(GET|POST|PUT|PATCH|DELETE)\s+(\/\S*)$/i.exec(String(key).trim());
      if (!m) throw new Error(`Route "${key}": write it as "METHOD /path", for example "GET /api/products"`);
      const def = typeof val === "function" ? { handler: val } : val || {};
      if (typeof def.handler !== "function") throw new Error(`Route "${key}" has no handler function`);
      const names = [];
      const pattern = m[2].replace(/\/+$/, "") || "/";
      const rx = new RegExp("^" + pattern.split("/").map((seg) => {
        if (seg.startsWith(":")) { names.push(seg.slice(1)); return "([^/]+)"; }
        return seg.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      }).join("/") + "/?$");
      out.push({ method: m[1].toUpperCase(), path: pattern, rx, names, auth: !!(def.auth || def.role), role: def.role || "", handler: def.handler });
    }
    return out;
  }
  function loadApi(code) {
    let routes = null;
    const module = { exports: {} };
    const api = (r) => { routes = r; };
    // the app's server code, with api() and CommonJS both allowed; no imports. Inside a block, so code that defines its
    // own api (const api = (routes) => { module.exports = routes; }) runs too instead of failing to start
    new Function("api", "module", "exports", "require", "{\n" + String(code || "") + "\n}")(api, module, module.exports, () => { throw new Error("server/api.js cannot require modules: use the helpers it is given"); });
    return routes || (Object.keys(module.exports || {}).length ? module.exports : {});
  }

  /* ---------------- the database: schema, migrations, accounts ---------------- */
  const CORE_SQL = `
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'customer', created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL DEFAULT (datetime('now')), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS _migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')));`;

  async function migrate(db, files, log) {
    await db.exec(CORE_SQL);
    const done = new Set((await db.all("SELECT name FROM _migrations")).map((r) => r.name));
    const steps = [];
    if (files["server/schema.sql"]) steps.push(["schema", files["server/schema.sql"], true]);
    for (const p of Object.keys(files).filter((f) => /^server\/migrations\/[\w.-]+\.sql$/.test(f)).sort()) steps.push([p.replace(/^server\//, ""), files[p], false]);
    if (files["server/seed.sql"]) steps.push(["seed", files["server/seed.sql"], false]);
    for (const [name, sql, always] of steps) {
      if (!always && done.has(name)) continue;
      // the schema runs at every start: tables and indexes it creates are kept when they exist
      const text = always ? String(sql).replace(/\bCREATE\s+(TABLE|(?:UNIQUE\s+)?INDEX|VIEW|TRIGGER)\s+(?!IF\s+NOT\s+EXISTS)/gi, (m, what) => `CREATE ${what} IF NOT EXISTS `) : sql;
      try { await db.exec(text); } catch (e) { throw new Error(`${name === "schema" ? "server/schema.sql" : "server/" + name}: ${e.message}`); }
      if (!done.has(name)) await db.run("INSERT OR IGNORE INTO _migrations (name) VALUES (?)", [name]);
      log({ kind: "migrate", name });
    }
  }

  const publicUser = (u) => (u ? { id: u.id, email: u.email, name: u.name, role: u.role, created_at: u.created_at } : null);
  async function sessionUser(db, headers) {
    const auth = headers["authorization"] || headers["Authorization"] || "";
    const m = /^Bearer\s+([a-f0-9]{32,128})$/i.exec(auth);
    if (!m) return null;
    return (await db.get(`SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ? AND s.expires_at > datetime('now')`, [m[1]])) || null;
  }
  async function newSession(db, userId) {
    const token = hex(random(32));
    await db.run(`INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, datetime('now', '+${SESSION_DAYS} days'))`, [token, userId]);
    return token;
  }
  const AUTH_ROUTES = {
    "POST /api/auth/register": async ({ db, body }) => {
      const v = validate(body, { email: "email|required|max:200", password: "string|required|min:8|max:200", name: "string|max:120" });
      const email = v.email.toLowerCase();
      if (await db.get("SELECT id FROM users WHERE email = ?", [email])) throw error(409, "This email already has an account");
      const count = (await db.get("SELECT COUNT(*) AS n FROM users")).n;
      const r = await db.run("INSERT INTO users (email, name, password_hash, role) VALUES (?, ?, ?, ?)", [email, v.name || "", await hashPassword(v.password), count === 0 ? "admin" : "customer"]);
      const user = await db.get("SELECT * FROM users WHERE id = ?", [r.lastId]);
      return reply(201, { user: publicUser(user), token: await newSession(db, user.id) });
    },
    "POST /api/auth/login": async ({ db, body }) => {
      const v = validate(body, { email: "email|required", password: "string|required" });
      const user = await db.get("SELECT * FROM users WHERE email = ?", [v.email.toLowerCase()]);
      if (!user || !(await checkPassword(v.password, user.password_hash))) throw error(401, "Wrong email or password");
      return { user: publicUser(user), token: await newSession(db, user.id) };
    },
    "POST /api/auth/logout": async ({ db, headers }) => {
      const m = /^Bearer\s+([a-f0-9]+)$/i.exec(headers["authorization"] || "");
      if (m) await db.run("DELETE FROM sessions WHERE token = ?", [m[1]]);
      return { ok: true };
    },
    "GET /api/auth/me": { auth: true, handler: async ({ user }) => ({ user: publicUser(user) }) },
    "GET /api/health": async ({ db }) => { await db.get("SELECT 1 AS ok"); return { ok: true }; },
  };

  /* ---------------- the app ---------------- */
  async function createApp({ files, db, log }) {
    const say = typeof log === "function" ? log : () => {};
    await migrate(db, files || {}, say);
    const own = compile(loadApi((files || {})["server/api.js"] || ""));
    const routes = [...own, ...compile(AUTH_ROUTES).filter((b) => !own.some((r) => r.method === b.method && r.path === b.path))];
    say({ kind: "start", routes: routes.map((r) => `${r.method} ${r.path}${r.role ? ` (${r.role})` : r.auth ? " (signed in)" : ""}`) });
    let queue = Promise.resolve();                                    // one request at a time: SQLite is single-writer
    async function handle(req) {
      const t0 = Date.now();
      const method = String(req.method || "GET").toUpperCase();
      const url = new URL(req.url, "http://app.local");
      const headers = {};
      for (const [k, v] of Object.entries(req.headers || {})) headers[String(k).toLowerCase()] = String(v);
      let status = 500, body = null, extra = {}, err = "";
      try {
        const path = url.pathname.replace(/\/+$/, "") || "/";
        const candidates = routes.filter((r) => r.rx.test(path));
        if (!candidates.length) throw error(404, `No route for ${method} ${path}`);
        const route = candidates.find((r) => r.method === method);
        if (!route) throw error(405, `${method} is not allowed on ${path}`);
        const params = {};
        const mm = route.rx.exec(path);
        route.names.forEach((n, i) => { params[n] = decodeURIComponent(mm[i + 1]); });
        let data = req.body;
        if (typeof data === "string" && data.length) {
          if (/json/i.test(headers["content-type"] || "") || /^[[{]/.test(data.trim())) {
            try { data = JSON.parse(data); } catch { throw error(400, "The request body is not valid JSON"); }
          } else if (/x-www-form-urlencoded/i.test(headers["content-type"] || "")) data = Object.fromEntries(new URLSearchParams(data));
        }
        const user = await sessionUser(db, headers);
        if (route.auth && !user) throw error(401, "Sign in first");
        if (route.role && (!user || user.role !== route.role)) throw error(403, "Only " + route.role + " accounts can do this");
        const ctx = { method, path, params, query: Object.fromEntries(url.searchParams), body: data ?? {}, headers, user: user ? publicUser(user) : null,
          db, validate, error, reply, log: (...a) => say({ kind: "app", text: a.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).join(" ") }) };
        const out = await route.handler(ctx);
        if (out && out[REPLY]) { status = out.status; body = out.body; extra = out.headers; }
        else { status = out === undefined ? 204 : 200; body = out === undefined ? null : out; }
      } catch (e) {
        if (e instanceof HttpError) { status = e.status; body = { error: e.message, details: e.details }; err = e.message; }
        else { status = 500; body = { error: "Internal server error" }; err = (e && e.stack) || String(e); }
      }
      const ms = Date.now() - t0;
      say({ kind: "request", method, path: url.pathname + url.search, status, ms, error: status >= 500 ? err : status >= 400 ? err : "" });
      return { status, headers: { "content-type": "application/json; charset=utf-8", ...extra }, body: body === null ? "" : JSON.stringify(body) };
    }
    return {
      routes: routes.map((r) => ({ method: r.method, path: r.path, auth: r.auth, role: r.role })),
      handle: (req) => { const p = queue.then(() => handle(req)); queue = p.catch(() => {}); return p; },
    };
  }

  /* ---------------- databases: one interface over node:sqlite, better-sqlite3 and sql.js ---------------- */
  function syncDb(prepare, execAll) {               // node:sqlite and better-sqlite3 share a prepare() API
    const args = (p) => (Array.isArray(p) ? p : p === undefined ? [] : [p]);
    const db = {
      all: async (sql, p) => prepare(sql).all(...args(p)),
      get: async (sql, p) => prepare(sql).get(...args(p)) || null,
      run: async (sql, p) => { const r = prepare(sql).run(...args(p)); return { changes: Number(r.changes), lastId: Number(r.lastInsertRowid) }; },
      exec: async (sql) => { execAll(sql); },
      tx: async (fn) => { execAll("BEGIN"); try { const r = await fn(db); execAll("COMMIT"); return r; } catch (e) { execAll("ROLLBACK"); throw e; } },
    };
    return db;
  }
  function sqljsDb(SQL, bytes, onWrite) {
    const raw = bytes && bytes.length ? new SQL.Database(bytes) : new SQL.Database();
    raw.run("PRAGMA foreign_keys = ON");
    const rows = (sql, p) => {
      const st = raw.prepare(sql);
      try {
        st.bind(Array.isArray(p) ? p : p === undefined ? [] : [p]);
        const out = [];
        while (st.step()) out.push(st.getAsObject());
        return out;
      } finally { st.free(); }
    };
    let depth = 0;
    const db = {
      all: async (sql, p) => rows(sql, p),
      get: async (sql, p) => rows(sql, p)[0] || null,
      run: async (sql, p) => {
        raw.run(sql, Array.isArray(p) ? p : p === undefined ? [] : [p]);
        const changes = raw.getRowsModified();
        const lastId = rows("SELECT last_insert_rowid() AS id")[0].id;
        if (changes && !depth && onWrite) onWrite();
        return { changes, lastId };
      },
      exec: async (sql) => { raw.exec(sql); if (!depth && onWrite) onWrite(); },
      tx: async (fn) => {
        raw.run("BEGIN"); depth++;
        try { const r = await fn(db); depth--; raw.run("COMMIT"); if (onWrite) onWrite(); return r; }
        catch (e) { depth--; raw.run("ROLLBACK"); throw e; }
      },
      export: () => { const b = raw.export(); raw.run("PRAGMA foreign_keys = ON"); return b; },   // export reopens the database
      raw,
    };
    return db;
  }

  return { createApp, validate, error, reply, HttpError, hashPassword, checkPassword, syncDb, sqljsDb, compile, loadApi, migrate };
});
