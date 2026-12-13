/* WONBA Studio: the server of a full-stack app, running inside the studio while it is being built.
   The app's own server code (server/api.js on the WONBA runtime, SQLite compiled to WebAssembly) runs in a worker inside
   a sandboxed hidden frame: it cannot read the studio's storage or the user's other projects, and a handler that never
   ends is stopped after 20 seconds without freezing the studio. The preview page asks for /api/... through the studio;
   the database comes back to the studio after every change and is kept with the project. */
window.WonbaServer = (() => {
  "use strict";
  let assetsP = null, CODE = "", WASM = null, NODE = "", README = "";
  const text = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u + " " + r.status); return r.text(); });
  /* the heavy parts load once, the first time a full-stack app runs */
  function assets() {
    if (!assetsP) {
      assetsP = Promise.all([text("assets/vendor/sqljs/sql-wasm.js"), text("assets/runtime/wonba-runtime.js"),
        fetch("assets/vendor/sqljs/sql-wasm.wasm").then((r) => { if (!r.ok) throw new Error("sql-wasm.wasm " + r.status); return r.arrayBuffer(); })])
        .then(([sql, rt, wasm]) => { CODE = sql + "\n;\n" + rt + "\n;\n(" + WORKER.toString() + ")();"; WASM = wasm; RUNTIME_TEXT = rt; return true; })
        .catch((e) => { assetsP = null; throw e; });
    }
    return assetsP;
  }
  let RUNTIME_TEXT = "";
  /* what an exported app needs to run with `node server.js` */
  async function exportFiles(files, name) {
    await assets();
    if (!NODE) [NODE, README] = await Promise.all([text("assets/runtime/node-server.js"), text("assets/runtime/README.md")]);
    const slug = String(name || "wonba-app").toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "") || "wonba-app";
    const out = { ...files, "server.js": NODE, "server/wonba-runtime.js": RUNTIME_TEXT, "wonba-api.js": CLIENT };
    if (out["package.json"] == null) out["package.json"] = JSON.stringify({ name: slug, private: true, version: "1.0.0", description: "Built with WONBA",
      scripts: { start: "node server.js", dev: "node server.js" }, engines: { node: ">=22.5" } }, null, 2) + "\n";
    if (out["README.md"] == null) out["README.md"] = README.split("{name}").join(name || "wonba-app");
    if (out[".gitignore"] == null) out[".gitignore"] = "data/\nnode_modules/\n";
    return out;
  }
  /* the frontend helper (/wonba-api.js) is small and needed for every preview of a full-stack page */
  let CLIENT = "";
  const clientReady = text("assets/runtime/wonba-api.js").then((t) => { CLIENT = t; }).catch(() => {});

  /* ---------------- inside the worker (the app's server) ---------------- */
  function WORKER() {
    var asks = {}, seq = 0;
    function ask(name, args) {
      return new Promise(function (ok, no) {
        var id = ++seq;
        asks[id] = [ok, no];
        postMessage({ t: "ask", id: id, name: name, args: args });
        setTimeout(function () { if (asks[id]) { delete asks[id]; no(new Error("crypto." + name + " did not answer")); } }, 8000);
      });
    }
    /* a worker made by a sandboxed page has no crypto.subtle: the frame around it hashes passwords and digests */
    self.__wonbaPbkdf2 = function (password, salt, iter) { return ask("pbkdf2", [password, salt, iter]); };
    if (!self.crypto.subtle) {
      var subtle = { digest: function (alg, data) { return ask("digest", [alg, data]); } };
      ["importKey", "exportKey", "deriveBits", "deriveKey", "sign", "verify", "encrypt", "decrypt", "generateKey"].forEach(function (k) {
        subtle[k] = function () { return Promise.reject(new Error("crypto.subtle." + k + " is not available in the studio preview (it works on the real Node server)")); };
      });
      try { Object.defineProperty(self.crypto, "subtle", { value: subtle, configurable: true }); } catch (e) { /* left as it is */ }
    }
    if (!self.crypto.randomUUID) {
      try {
        Object.defineProperty(self.crypto, "randomUUID", { configurable: true, value: function () {
          var b = crypto.getRandomValues(new Uint8Array(16)); b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
          var h = Array.prototype.map.call(b, function (x) { return (x + 256).toString(16).slice(1); }).join("");
          return h.slice(0, 8) + "-" + h.slice(8, 12) + "-" + h.slice(12, 16) + "-" + h.slice(16, 20) + "-" + h.slice(20);
        } });
      } catch (e) { /* left as it is */ }
    }
    var app = null, db = null, dirty = false, busy = 0, early = [];
    function flush() {
      if (!dirty || busy || !db) return;
      dirty = false;
      var bytes = db.export();
      postMessage({ t: "db", bytes: bytes }, [bytes.buffer]);
    }
    self.onmessage = function (e) {
      var m = e.data || {};
      if (m.t === "answer") { var a = asks[m.id]; if (a) { delete asks[m.id]; if (m.error) a[1](new Error(m.error)); else a[0](m.value); } return; }
      if (m.t === "boot") {
        initSqlJs({ wasmBinary: m.wasm }).then(function (SQL) {
          db = WonbaRuntime.sqljsDb(SQL, m.db ? new Uint8Array(m.db) : null, function () { dirty = true; });
          return WonbaRuntime.createApp({ files: m.files, db: db, log: function (ev) { postMessage({ t: "log", ev: ev }); } });
        }).then(function (a) { app = a; flush(); postMessage({ t: "ready", routes: a.routes }); early.splice(0).forEach(function (q) { self.onmessage({ data: q }); }); },
          function (err) { postMessage({ t: "fail", msg: String((err && err.message) || err) }); });
        return;
      }
      if (!app) { early.push(m); return; }          // asked while starting again: answered once it is up
      if (m.t === "req") {
        busy++;
        app.handle(m.req).then(function (res) { busy--; postMessage({ t: "res", id: m.id, res: res }); flush(); });
        return;
      }
      if (m.t === "sql") {
        var sql = String(m.sql || "").trim();
        if (!/^(select|pragma|explain|with)\b/i.test(sql) || /;\s*\S/.test(sql.replace(/;\s*$/, ""))) { postMessage({ t: "sql-res", id: m.id, error: "Only one SELECT, WITH, PRAGMA or EXPLAIN statement" }); return; }
        db.all(sql).then(function (rows) { postMessage({ t: "sql-res", id: m.id, rows: rows.slice(0, 200), more: rows.length > 200 }); },
          function (err) { postMessage({ t: "sql-res", id: m.id, error: String(err.message || err) }); });
      }
    };
  }

  /* ---------------- the sandboxed frame around the worker ---------------- */
  function HOST() {
    var worker = null, boot = null, inflight = {};
    var enc = new TextEncoder();
    var CRYPTO = {
      pbkdf2: function (password, salt, iter) {
        return crypto.subtle.importKey("raw", enc.encode(String(password)), "PBKDF2", false, ["deriveBits"]).then(function (key) {
          return crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: salt, iterations: Math.min(Number(iter) || 100000, 1000000) }, key, 256);
        });
      },
      digest: function (alg, data) { return crypto.subtle.digest(alg, data); },
    };
    var up = function (m) { m.__wonbaSrv = 1; parent.postMessage(m, "*"); };
    function start() {
      worker = new Worker(URL.createObjectURL(new Blob([boot.code], { type: "text/javascript" })));
      worker.onmessage = function (e) {
        var m = e.data || {};
        if (m.t === "ask") {
          var w = worker, reply = function (o) { o.t = "answer"; o.id = m.id; try { w.postMessage(o); } catch (err) { w.postMessage({ t: "answer", id: m.id, error: String(err.message || err) }); } };
          if (!Object.prototype.hasOwnProperty.call(CRYPTO, m.name)) { reply({ error: "not allowed" }); return; }
          Promise.resolve().then(function () { return CRYPTO[m.name].apply(null, m.args || []); })
            .then(function (v) { reply({ value: v }); }, function (err) { reply({ error: String((err && err.message) || err) }); });
          return;
        }
        if (m.t === "res") { var w = inflight[m.id]; if (w) { clearTimeout(w.timer); delete inflight[m.id]; } }
        if (m.t === "db") boot.db = m.bytes;
        up(m);
      };
      worker.onerror = function (e) { if (e.preventDefault) e.preventDefault(); up({ t: "fail", msg: e.message || "the server stopped" }); };
      worker.postMessage({ t: "boot", wasm: boot.wasm, files: boot.files, db: boot.db });
    }
    /* a request that never ends: the server is stopped and started again from its last saved data */
    function stuck(id) {
      var w = inflight[id]; if (!w) return;
      worker.terminate();
      Object.keys(inflight).forEach(function (k) {
        clearTimeout(inflight[k].timer);
        up({ t: "res", id: Number(k), res: { status: 504, headers: { "content-type": "application/json; charset=utf-8" }, body: JSON.stringify({ error: "The server took too long to answer" }) } });
      });
      up({ t: "log", ev: { kind: "request", method: w.req.method, path: w.req.url, status: 504, ms: boot.timeout || 20000, error: "The handler did not finish within " + Math.round((boot.timeout || 20000) / 1000) + " seconds (an endless loop, or a promise that never settles). The server was restarted." } });
      inflight = {};
      start();
    }
    addEventListener("message", function (e) {
      if (e.source !== parent) return;
      var m = e.data || {};
      if (m.__wonbaSrv !== 1) return;
      if (m.t === "boot") { boot = m; start(); }
      else if (m.t === "req") { inflight[m.id] = { req: m.req, timer: setTimeout(function () { stuck(m.id); }, boot.timeout || 20000) }; worker.postMessage(m); }
      else if (m.t === "sql") worker.postMessage(m);
    });
    up({ t: "hello" });
  }

  /* ---------------- a server, seen from the studio ---------------- */
  const serverFiles = (files) => Object.fromEntries(Object.entries(files || {}).filter(([p]) => p.startsWith("server/")));
  const isFullStack = (files) => !!files && files["server/api.js"] != null;
  const json = (status, obj) => ({ status, headers: { "content-type": "application/json; charset=utf-8" }, body: JSON.stringify(obj) });

  function create(opt) {
    let files = serverFiles(opt.files), db = opt.db ? new Uint8Array(opt.db) : null;
    let frame = null, state = "stopped", error = "", routes = [], seq = 0, bootTimer = 0, startedAt = 0;
    const waiting = new Map(), queue = [], logs = [];
    const set = (s, err) => { state = s; error = err || ""; if (opt.onState) opt.onState(s, error); };
    function settleQueue() {
      while (queue.length) { const q = queue.shift(); if (state === "running") send(q.req, q.ok); else q.ok(json(503, { error: "The app's server is not running" + (error ? ": " + error : "") })); }
    }
    function send(req, ok) {
      if (!frame) { ok(json(503, { error: "The app's server was stopped" })); return; }
      const id = ++seq;
      waiting.set(id, ok);
      frame.contentWindow.postMessage({ __wonbaSrv: 1, t: "req", id, req }, "*");
    }
    function on(e) {
      if (!frame || e.source !== frame.contentWindow) return;
      const m = e.data || {};
      if (m.__wonbaSrv !== 1) return;
      if (m.t === "hello") frame.contentWindow.postMessage({ __wonbaSrv: 1, t: "boot", code: CODE, wasm: WASM, files, db, timeout: opt.timeout || 20000 }, "*");
      else if (m.t === "ready") { clearTimeout(bootTimer); routes = m.routes || []; set("running"); settleQueue(); }
      else if (m.t === "fail") { clearTimeout(bootTimer); set("failed", m.msg); settleQueue(); for (const [, ok] of waiting) ok(json(503, { error: "The app's server stopped: " + m.msg })); waiting.clear(); }
      else if (m.t === "log") { logs.push({ at: Date.now(), ...m.ev }); if (logs.length > 400) logs.splice(0, logs.length - 400); if (opt.onLog) opt.onLog(m.ev); }
      else if (m.t === "res") { const ok = waiting.get(m.id); if (ok) { waiting.delete(m.id); ok(m.res); } }
      else if (m.t === "db") { db = m.bytes; if (opt.onDb) opt.onDb(db); }
      else if (m.t === "sql-res") { const ok = waiting.get("q" + m.id); if (ok) { waiting.delete("q" + m.id); ok(m); } }
    }
    async function start() {
      stop(true);
      set("starting");
      startedAt = Date.now();
      try { await assets(); } catch (e) { set("failed", "the studio could not load the server runtime (" + e.message + ")"); settleQueue(); return; }
      addEventListener("message", on);
      frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "allow-scripts");
      frame.setAttribute("aria-hidden", "true"); frame.tabIndex = -1; frame.title = "server";
      frame.style.cssText = "position:fixed;left:-9999px;top:0;width:1px;height:1px;border:0;visibility:hidden";
      frame.srcdoc = "<!doctype html><meta charset=utf-8><script>(" + HOST.toString() + ")();<\/script>";
      document.body.append(frame);
      bootTimer = setTimeout(() => { if (state === "starting") { set("failed", "the server did not start within 20 seconds"); settleQueue(); } }, 20000);
    }
    function stop(quiet) {
      clearTimeout(bootTimer);
      removeEventListener("message", on);
      if (frame) { frame.remove(); frame = null; }
      for (const [, ok] of waiting) ok(json(503, { error: "The app's server was stopped" }));
      waiting.clear();
      if (!quiet) { set("stopped"); settleQueue(); }
    }
    return {
      start, stop,
      restart: (next) => { if (next && next.files) files = serverFiles(next.files); if (next && "db" in next) db = next.db ? new Uint8Array(next.db) : null; return start(); },
      request: (req) => new Promise((ok) => {
        if (state === "running") send(req, ok);
        else if (state === "starting") queue.push({ req, ok });
        else ok(json(503, { error: "The app's server is not running" + (error ? ": " + error : "") }));
      }),
      query: (sql) => new Promise((ok) => {
        if (state !== "running") { ok({ error: "The server is not running" }); return; }
        const id = ++seq; waiting.set("q" + id, ok);
        frame.contentWindow.postMessage({ __wonbaSrv: 1, t: "sql", id, sql }, "*");
      }),
      ready: () => new Promise((ok) => { if (state !== "starting") ok(state); else { const iv = setInterval(() => { if (state !== "starting") { clearInterval(iv); ok(state); } }, 50); } }),
      get state() { return state; }, get error() { return error; }, get routes() { return routes; }, get logs() { return logs; },
      get db() { return db; }, get files() { return files; }, get startedAt() { return startedAt; },
    };
  }

  return { create, isFullStack, serverFiles, exportFiles, assets, clientReady, get client() { return CLIENT; } };
})();
