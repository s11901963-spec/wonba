"""Full-stack apps built by WONBA: their frontend files, their server (server/api.js on the WONBA runtime) and their
SQLite database. This module turns such an app into a project that runs anywhere Node.js 22.5+ runs (`node server.js`),
starts it on a free port, waits until it really answers, and checks its API end to end (accounts, routes, errors).

The runtime files (wonba-runtime.js, node-server.js, wonba-api.js) are the same ones the studio's preview uses
(site/assets/runtime); a test keeps the two copies identical."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent / "runtime"
URL_LINE = re.compile(r"WONBA app running at (http://[\w.\[\]:]+:\d+/)")


def is_fullstack(files: dict) -> bool:
    return "server/api.js" in files


def runtime_files() -> dict:
    return {
        "server/wonba-runtime.js": (RUNTIME / "wonba-runtime.js").read_text(encoding="utf-8"),
        "server.js": (RUNTIME / "node-server.js").read_text(encoding="utf-8"),
        "wonba-api.js": (RUNTIME / "wonba-api.js").read_text(encoding="utf-8"),
    }


def package_json(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", (name or "wonba-app").lower()).strip("-") or "wonba-app"
    return json.dumps({"name": slug, "private": True, "version": "1.0.0", "description": "Built with WONBA",
                       "scripts": {"start": "node server.js", "dev": "node server.js"},
                       "engines": {"node": ">=22.5"}}, indent=2) + "\n"


def export_files(files: dict, name: str = "wonba-app") -> dict:
    """The app's own files plus everything needed to run it with `node server.js`."""
    out = dict(files)
    out.update(runtime_files())
    out.setdefault("package.json", package_json(name))
    out.setdefault("README.md", (RUNTIME / "README.md").read_text(encoding="utf-8").replace("{name}", name))
    out.setdefault(".gitignore", "data/\nnode_modules/\n")
    return out


def write_project(files: dict, folder: str | Path, name: str = "wonba-app") -> Path:
    root = Path(folder)
    for rel, content in export_files(files, name).items():
        target = (root / rel).resolve()
        if root.resolve() not in target.parents:
            raise ValueError(f"unsafe path: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def node_exe() -> str | None:
    exe = shutil.which("node")
    if not exe:
        return None
    try:
        v = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout.strip().lstrip("v")
        major, minor = (int(x) for x in v.split(".")[:2])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return exe if (major, minor) >= (22, 5) else None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Running:
    """A started app: its real address (read from the server's own output, then answered over HTTP) and its log."""

    def __init__(self, proc: subprocess.Popen, url: str, log: list):
        self.proc, self.url, self.log = proc, url, log

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        if self.alive:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def start(folder: str | Path, port: int | None = None, wait: float = 30, env: dict | None = None) -> Running:
    exe = node_exe()
    if not exe:
        raise RuntimeError("Node.js 22.5 or newer is needed to run this app (https://nodejs.org)")
    port = port or free_port()
    proc = subprocess.Popen([exe, "server.js", str(port)], cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env={**os.environ, "NODE_NO_WARNINGS": "1", **(env or {})})
    log: list[str] = []
    url: list[str] = []

    def read():
        for line in proc.stdout:
            log.append(line.rstrip("\n"))
            m = URL_LINE.search(line)
            if m and not url:
                url.append(m.group(1))
    threading.Thread(target=read, daemon=True).start()
    end = time.time() + wait
    while time.time() < end:
        if proc.poll() is not None:
            time.sleep(0.2)
            raise RuntimeError("the server stopped while starting:\n" + "\n".join(log[-30:]))
        if url:
            try:
                with urllib.request.urlopen(url[0] + "api/health", timeout=3) as r:
                    if r.status == 200:
                        return Running(proc, url[0], log)
            except (urllib.error.URLError, OSError):
                pass
        time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("the server did not answer within %ds:\n%s" % (wait, "\n".join(log[-30:])))


def call(base: str, method: str, path: str, body=None, token: str = "") -> tuple[int, object]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"content-type": "application/json"} if body is not None else {}
    if token:
        headers["authorization"] = "Bearer " + token
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, (json.loads(raw) if raw else None)
            except ValueError:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def api_check(base: str, files: dict) -> dict:
    """End to end over HTTP: health, a new account, signing in, who am I, and every GET route that needs no id,
    signed out and signed in. A 5xx anywhere is a problem; so is an account flow that does not work."""
    problems: list[str] = []
    passed: list[str] = []
    st, _ = call(base, "GET", "/api/health")
    (passed if st == 200 else problems).append(f"GET /api/health -> {st}")
    email = f"check-{secrets.token_hex(4)}@example.com"
    st, reg = call(base, "POST", "/api/auth/register", {"email": email, "password": "Check-pass-123", "name": "Check"})
    token = (reg or {}).get("token", "") if isinstance(reg, dict) else ""
    (passed if st == 201 and token else problems).append(f"register -> {st}")
    st, me = call(base, "GET", "/api/auth/me", token=token)
    (passed if st == 200 and isinstance(me, dict) and (me.get("user") or {}).get("email") == email else problems).append(f"me -> {st}")
    st, _ = call(base, "POST", "/api/auth/login", {"email": email, "password": "wrong-password"})
    (passed if st == 401 else problems).append(f"wrong password -> {st}")
    routes = re.findall(r"""["']GET\s+(/api/[^"'\s:]*)["']""", files.get("server/api.js", ""))
    for path in sorted(set(routes)):
        for who, tok in (("signed out", ""), ("signed in", token)):
            st, body = call(base, "GET", path, token=tok)
            line = f"GET {path} ({who}) -> {st}"
            (problems if st >= 500 or st == 0 else passed).append(line + (f": {body.get('error')}" if isinstance(body, dict) and st >= 500 else ""))
    return {"ok": not problems, "passed": passed, "problems": problems}


def starter_files(title: str, lang: str = "ar") -> dict:
    """A small real full-stack app to start from: accounts and each user's own notes, kept in SQLite."""
    ar = lang == "ar"
    t = (lambda a, e: a if ar else e)
    index = f"""<!doctype html>
<html lang="{'ar' if ar else 'en'}" dir="{'rtl' if ar else 'ltr'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<header><h1>{title}</h1><span id="who"></span><button id="out" hidden>{t("خروج", "Sign out")}</button></header>
<main>
  <form id="auth" class="card">
    <h2>{t("حسابك", "Your account")}</h2>
    <input id="email" type="email" required placeholder="{t("البريد الإلكتروني", "Email")}" autocomplete="email">
    <input id="pass" type="password" required minlength="8" placeholder="{t("كلمة المرور (8 أحرف أو أكثر)", "Password (8+ characters)")}">
    <div class="row"><button id="login" type="submit">{t("دخول", "Sign in")}</button><button id="register" type="button">{t("حساب جديد", "New account")}</button></div>
  </form>
  <section id="notes" class="card" hidden>
    <h2>{t("ملاحظاتي", "My notes")}</h2>
    <form id="add" class="row"><input id="text" required maxlength="500" placeholder="{t("اكتب ملاحظة", "Write a note")}"><button>{t("أضف", "Add")}</button></form>
    <ul id="list"></ul>
  </section>
  <p id="msg" role="status"></p>
</main>
<script src="/wonba-api.js"></script>
<script src="app.js"></script>
</body>
</html>
"""
    app = f"""const $ = (s) => document.querySelector(s);
const say = (t) => {{ $("#msg").textContent = t || ""; }};
async function show() {{
  const user = await auth.me();
  $("#auth").hidden = !!user; $("#notes").hidden = !user; $("#out").hidden = !user;
  $("#who").textContent = user ? user.email + (user.role === "admin" ? " ({t("مدير", "admin")})" : "") : "";
  if (!user) return;
  const notes = await api.get("/api/notes");
  $("#list").replaceChildren(...notes.map((n) => {{
    const li = document.createElement("li"), del = document.createElement("button");
    li.textContent = n.text; del.textContent = "✕"; del.title = "{t("حذف", "Delete")}";
    del.onclick = async () => {{ try {{ await api.del("/api/notes/" + n.id); show(); }} catch (e) {{ say(e.message); }} }};
    li.append(del); return li;
  }}));
}}
$("#auth").onsubmit = async (e) => {{ e.preventDefault(); try {{ await auth.login({{ email: $("#email").value, password: $("#pass").value }}); say(""); show(); }} catch (err) {{ say(err.message); }} }};
$("#register").onclick = async () => {{ try {{ await auth.register({{ email: $("#email").value, password: $("#pass").value }}); say(""); show(); }} catch (err) {{ say(err.message); }} }};
$("#out").onclick = async () => {{ await auth.logout(); show(); }};
$("#add").onsubmit = async (e) => {{ e.preventDefault(); try {{ await api.post("/api/notes", {{ text: $("#text").value }}); $("#text").value = ""; show(); }} catch (err) {{ say(err.message); }} }};
show().catch((e) => say(e.message));
"""
    css = """*{box-sizing:border-box}body{margin:0;font:16px/1.6 system-ui,sans-serif;background:#f6f5fb;color:#1d1b2c}
header{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:16px 5vw;background:#2b2257;color:#fff}header h1{margin:0;font-size:22px;flex:1}
main{max-width:640px;margin:24px auto;padding:0 16px}.card{background:#fff;border-radius:14px;padding:16px;box-shadow:0 4px 18px #0001;margin-bottom:16px}
input{width:100%;padding:10px;border:1px solid #d6d3e6;border-radius:10px;font:inherit;margin:6px 0}.row{display:flex;gap:8px;flex-wrap:wrap}.row input{flex:1;min-width:0}
button{padding:10px 14px;border:0;border-radius:10px;background:#5b3ee0;color:#fff;font:inherit;cursor:pointer}button[type=button]{background:#e9e5fb;color:#2b2257}
#list{list-style:none;padding:0}#list li{display:flex;justify-content:space-between;gap:8px;padding:8px 0;border-bottom:1px solid #eee}#list li button{background:#fde8e8;color:#b42318;padding:4px 10px}
#msg{color:#b42318;min-height:1.6em}
"""
    api = """api({
  "GET /api/notes": { auth: true, handler: async ({ db, user }) =>
    db.all("SELECT id, text, created_at FROM notes WHERE user_id = ? ORDER BY id DESC", [user.id]) },
  "POST /api/notes": { auth: true, handler: async ({ db, user, body, validate, reply }) => {
    const v = validate(body, { text: "string|required|max:500" });
    const r = await db.run("INSERT INTO notes (user_id, text) VALUES (?, ?)", [user.id, v.text]);
    return reply(201, await db.get("SELECT id, text, created_at FROM notes WHERE id = ?", [r.lastId]));
  } },
  "DELETE /api/notes/:id": { auth: true, handler: async ({ db, user, params, error }) => {
    const r = await db.run("DELETE FROM notes WHERE id = ? AND user_id = ?", [Number(params.id), user.id]);
    if (!r.changes) throw error(404, "Note not found");
    return { ok: true };
  } },
});
"""
    schema = """CREATE TABLE notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_notes_user ON notes(user_id);
"""
    return export_files({"index.html": index, "app.js": app, "style.css": css, "server/api.js": api, "server/schema.sql": schema}, title)
