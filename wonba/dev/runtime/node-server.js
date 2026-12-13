#!/usr/bin/env node
/* Runs a full-stack app built by WONBA on any computer or server with Node.js 22.5 or newer:
   its pages, its API (server/api.js through the WONBA runtime) and its SQLite database (data/app.db).
     node server.js            (port 3000, or the PORT environment variable)
     node server.js 8080
   HOST=0.0.0.0 to accept other machines; WONBA_DATA=/path to keep the database elsewhere. */
"use strict";
const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

const ROOT = __dirname;
const PORT = Number(process.argv[2] || process.env.PORT || 3000);
const HOST = process.env.HOST || "127.0.0.1";
const DATA = process.env.WONBA_DATA || path.join(ROOT, "data");
const R = require(path.join(ROOT, "server", "wonba-runtime.js"));
const TYPES = { html: "text/html; charset=utf-8", css: "text/css; charset=utf-8", js: "text/javascript; charset=utf-8", json: "application/json; charset=utf-8",
  svg: "image/svg+xml", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp", ico: "image/x-icon",
  txt: "text/plain; charset=utf-8", woff2: "font/woff2", woff: "font/woff", ttf: "font/ttf", mp3: "audio/mpeg", mp4: "video/mp4", webmanifest: "application/manifest+json" };
const PRIVATE = /^(server|data|node_modules)(\/|$)|^(server\.js|package(-lock)?\.json|\.env.*)$/;

function openDb() {
  fs.mkdirSync(DATA, { recursive: true });
  const file = path.join(DATA, "app.db");
  let sqlite = null;
  try { sqlite = require("node:sqlite"); } catch (e) {
    if (!process.env.WONBA_SQLITE_FLAG && /ERR_UNKNOWN_BUILTIN_MODULE|node:sqlite/.test(String(e && (e.code || e.message)))) {
      // Node 22.5 to 22.12 has SQLite behind a flag: start again with it
      const child = spawn(process.execPath, ["--experimental-sqlite", ...process.argv.slice(1)], { stdio: "inherit", env: { ...process.env, WONBA_SQLITE_FLAG: "1" } });
      child.on("exit", (code) => process.exit(code === null ? 1 : code));
      return null;
    }
  }
  if (sqlite) {
    const d = new sqlite.DatabaseSync(file);
    d.exec("PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;");
    return R.syncDb((sql) => d.prepare(sql), (sql) => d.exec(sql));
  }
  try {
    const B = require("better-sqlite3");
    const d = new B(file);
    d.pragma("foreign_keys = ON");
    d.pragma("journal_mode = WAL");
    return R.syncDb((sql) => d.prepare(sql), (sql) => d.exec(sql));
  } catch (e) {
    console.error("This app needs Node.js 22.5 or newer (built-in SQLite), or run: npm install better-sqlite3");
    process.exit(1);
  }
}

function serverFiles() {
  const out = {};
  const dir = path.join(ROOT, "server");
  const walk = (d, rel) => {
    for (const name of fs.existsSync(d) ? fs.readdirSync(d) : []) {
      const full = path.join(d, name), r = rel ? `${rel}/${name}` : name;
      if (fs.statSync(full).isDirectory()) walk(full, r);
      else if (/\.(js|sql)$/.test(name)) out[`server/${r}`] = fs.readFileSync(full, "utf8");
    }
  };
  walk(dir, "");
  return out;
}

function sendFile(res, rel) {
  rel = rel.replace(/^\/+/, "") || "index.html";
  if (rel.endsWith("/")) rel += "index.html";
  const full = path.resolve(ROOT, rel);
  if (!full.startsWith(ROOT + path.sep) || PRIVATE.test(rel.replace(/\\/g, "/"))) return notFound(res);
  let target = full;
  if (!fs.existsSync(target) && !path.extname(target) && fs.existsSync(target + ".html")) target += ".html";
  if (!fs.existsSync(target) || fs.statSync(target).isDirectory()) return notFound(res);
  const ext = path.extname(target).slice(1).toLowerCase();
  res.writeHead(200, { "content-type": TYPES[ext] || "application/octet-stream", "x-content-type-options": "nosniff", "cache-control": "no-cache" });
  fs.createReadStream(target).pipe(res);
}
function notFound(res) {
  const page = path.join(ROOT, "404.html");
  res.writeHead(404, { "content-type": "text/html; charset=utf-8" });
  res.end(fs.existsSync(page) ? fs.readFileSync(page) : "<!doctype html><meta charset=utf-8><title>404</title><p>Not found</p>");
}

async function main() {
  const db = openDb();
  if (!db) return;
  const log = (e) => {
    if (e.kind === "request") console.log(`[api] ${e.method} ${e.path} ${e.status} ${e.ms}ms${e.error ? " - " + e.error.split("\n")[0] : ""}`), e.status >= 500 && console.error(e.error);
    else if (e.kind === "migrate") console.log(`[db] applied ${e.name}`);
    else if (e.kind === "start") console.log(`[api] routes: ${e.routes.join(", ")}`);
    else if (e.kind === "app") console.log(`[app] ${e.text}`);
  };
  const app = await R.createApp({ files: serverFiles(), db, log });
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, `http://${req.headers.host || "localhost"}`);
    if (url.pathname.startsWith("/api/") || url.pathname === "/api") {
      const chunks = [];
      let size = 0;
      req.on("data", (c) => { size += c.length; if (size > 1_000_000) { res.writeHead(413).end('{"error":"Request too large"}'); req.destroy(); } else chunks.push(c); });
      req.on("end", async () => {
        if (res.writableEnded) return;
        const out = await app.handle({ method: req.method, url: url.pathname + url.search, headers: req.headers, body: Buffer.concat(chunks).toString("utf8") });
        res.writeHead(out.status, out.headers);
        res.end(out.body);
      });
      return;
    }
    sendFile(res, decodeURIComponent(url.pathname));
  });
  server.listen(PORT, HOST, () => console.log(`WONBA app running at http://${HOST === "0.0.0.0" ? "127.0.0.1" : HOST}:${PORT}/`));
  const stop = () => server.close(() => process.exit(0));
  process.on("SIGINT", stop);
  process.on("SIGTERM", stop);
}
main().catch((e) => { console.error(e && e.stack ? e.stack : e); process.exit(1); });
