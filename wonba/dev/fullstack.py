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


README = """# {name}

A full-stack app built with WONBA: pages, a server with its own API and accounts, and a SQLite database.

## Run it
1. Install Node.js 22.5 or newer (https://nodejs.org).
2. In this folder: `node server.js` (or `npm start`).
3. Open http://127.0.0.1:3000/

The first account you create is the admin. Data is kept in `data/app.db` (keep this file to keep the data).

## Settings
- `PORT=8080 node server.js` - another port
- `HOST=0.0.0.0 node server.js` - accept other machines on your network
- `WONBA_DATA=/var/lib/myapp node server.js` - keep the database elsewhere

## Deploy
Any host that runs Node.js 22.5+ and keeps files on disk (a VPS, Render, Railway, Fly.io with a volume):
upload this folder, run `node server.js`, set PORT if the host asks, and keep `data/` on persistent storage.

## Files
- `index.html`, `*.css`, `*.js` - the pages (they call the API through `/wonba-api.js`)
- `server/api.js` - the API routes
- `server/schema.sql`, `server/migrations/*.sql`, `server/seed.sql` - the database
- `server.js`, `server/wonba-runtime.js` - the WONBA runtime (router, validation, accounts, sessions, roles)
"""


def export_files(files: dict, name: str = "wonba-app") -> dict:
    """The app's own files plus everything needed to run it with `node server.js`."""
    out = dict(files)
    out.update(runtime_files())
    out.setdefault("package.json", package_json(name))
    out.setdefault("README.md", README.format(name=name))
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


def start(folder: str | Path, port: int | None = None, wait: float = 30) -> Running:
    exe = node_exe()
    if not exe:
        raise RuntimeError("Node.js 22.5 or newer is needed to run this app (https://nodejs.org)")
    port = port or free_port()
    proc = subprocess.Popen([exe, "server.js", str(port)], cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env={**os.environ, "NODE_NO_WARNINGS": "1"})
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
