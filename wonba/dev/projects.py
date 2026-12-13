"""Projects: real templates, dependency install, dev servers, HTTP + real-browser tests, fix loop, website pipeline.

Every step runs real commands in the live terminal; every reported result comes from an actual check.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse

from ..agent.tools import Tool
from ..core.risk import Assessment, analyze_command
from .toolchain import is_loopback, open_url

ARABIC = re.compile(r"[؀-ۿ]")
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)")
URL_RX = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):\d+[^\s\"'<>]*")
SKIP = {"node_modules", ".git", "dist", "build", ".venv", "venv", "__pycache__", ".next"}
TEXT = {
    "en": dict(features="Features", counter="Counter", contact="Contact", add="Add one", email="Email",
               send="Send", ok="Thanks! Your email looks valid.", bad="Please enter a valid email address.",
               f=[("Fast", "Runs locally with a real dev server."), ("Tested", "Checked by WONBA in a real browser."),
                  ("Yours", "All files are on your computer.")]),
    "ar": dict(features="المزايا", counter="العدّاد", contact="تواصل معنا", add="أضف واحداً", email="البريد الإلكتروني",
               send="إرسال", ok="شكراً! البريد الإلكتروني صحيح.", bad="الرجاء إدخال بريد إلكتروني صحيح.",
               f=[("سريع", "يعمل محلياً على خادم تطوير حقيقي."), ("مُختبر", "يفحصه WONBA في متصفح حقيقي."),
                  ("ملكك", "كل الملفات على جهازك.")]),
}
KINDS = {
    "vite-site": {"needs": ["node", "npm"], "install": "npm install --no-audit --no-fund",
                  "start": "node node_modules/vite/bin/vite.js --host 127.0.0.1 --port {port} --strictPort",
                  "test": "npm test", "build": "npm run build", "src": "src"},
    "node-web": {"needs": ["node"], "install": None, "start": "node server.js {port}", "test": "npm test", "src": "public/src"},
    "static-site": {"needs": [], "install": None, "start": "{python} -m http.server {port} --bind 127.0.0.1",
                    "test": None, "src": "src"},
    "python-cli": {"needs": ["python"], "install": None, "start": None,
                   "test": "{python} -m unittest discover -s tests -v", "src": ""},
    "python-api": {"needs": ["python"], "install": None, "start": "{python} app.py {port}",
                   "test": "{python} -m unittest discover -s tests -v", "src": ""},
    "desktop-app": {"needs": ["python"], "install": None, "start": None,
                    "test": "{python} -m unittest discover -s tests -v", "src": ""},
    # pages + server/api.js on the WONBA runtime + SQLite (node:sqlite, Node.js 22.5+); the same app runs in the studio
    "wonba-fullstack": {"needs": ["node"], "install": None, "start": "node server.js {port}", "test": None, "src": ""},
}


def strip_ansi(s: str) -> str:
    return ANSI.sub("", s or "").replace("\r", "")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", name.strip()).strip("-").lower()
    return s[:60] or f"project-{int(time.time())}"


# ---------------------------------------------------------------------- templates
def _site(title: str, description: str, lang: str, src: str, root_prefix: str = "") -> dict:
    t = TEXT[lang]
    e = html.escape
    cards = "\n".join(f'    <article class="card"><h2>{e(a)}</h2><p>{e(b)}</p></article>' for a, b in t["f"])
    index = f"""<!doctype html>
<html lang="{lang}" dir="{'rtl' if lang == 'ar' else 'ltr'}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{e(title)}</title>
  <link rel="icon" href="data:,">
  <link rel="stylesheet" href="./src/style.css">
</head>
<body>
  <header class="top">
    <strong data-test="brand">{e(title)}</strong>
    <nav><a href="#features" data-test="nav-features">{t['features']}</a>
      <a href="#counter" data-test="nav-counter">{t['counter']}</a>
      <a href="#contact" data-test="nav-contact">{t['contact']}</a></nav>
  </header>
  <main>
    <section class="hero"><h1 data-test="title">{e(title)}</h1><p data-test="description">{e(description)}</p></section>
    <section id="features" class="grid">
{cards}
    </section>
    <section id="counter" class="card">
      <h2>{t['counter']}</h2>
      <button type="button" data-test="counter-btn">{t['add']}</button>
      <output data-test="counter-value">0</output>
    </section>
    <section id="contact" class="card">
      <h2>{t['contact']}</h2>
      <form data-test="contact-form" novalidate>
        <label>{t['email']} <input name="email" type="email" data-test="email-input" autocomplete="email"></label>
        <button type="submit" data-test="submit-btn">{t['send']}</button>
        <p data-test="form-status" role="status"></p>
      </form>
    </section>
  </main>
  <footer>&copy; <span data-test="year"></span> {e(title)}</footer>
  <script type="module" src="./src/main.js"></script>
</body>
</html>
"""
    logic = f"""export const MESSAGES = {{ ok: {json.dumps(t['ok'], ensure_ascii=False)}, bad: {json.dumps(t['bad'], ensure_ascii=False)} }};

export function increment(n) {{
  return Number(n) + 1;
}}

export function validateEmail(value) {{
  return /^[^\\s@]+@[^\\s@]+\\.[^\\s@]{{2,}}$/.test(String(value).trim());
}}

export function formStatus(value) {{
  return validateEmail(value) ? MESSAGES.ok : MESSAGES.bad;
}}
"""
    main = """import { increment, formStatus } from './logic.js';

const $ = (sel) => document.querySelector(sel);
let count = 0;

$('[data-test=counter-btn]').addEventListener('click', () => {
  count = increment(count);
  $('[data-test=counter-value]').textContent = String(count);
});

$('[data-test=contact-form]').addEventListener('submit', (event) => {
  event.preventDefault();
  $('[data-test=form-status]').textContent = formStatus($('[data-test=email-input]').value);
});

$('[data-test=year]').textContent = String(new Date().getFullYear());
"""
    css = """:root { --bg: #f7f7fb; --fg: #1d1d2b; --accent: #1f6feb; --card: #ffffff; }
* { box-sizing: border-box; }
body { margin: 0; font-family: system-ui, "Segoe UI", Tahoma, sans-serif; background: var(--bg); color: var(--fg); }
.top { display: flex; justify-content: space-between; align-items: center; padding: 1rem 2rem; background: var(--card); }
.top nav a { margin-inline-start: 1rem; color: var(--accent); text-decoration: none; }
main { max-width: 960px; margin: 0 auto; padding: 2rem; display: grid; gap: 1.5rem; }
.hero h1 { font-size: 2.2rem; margin: 0 0 .5rem; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem; }
.card { background: var(--card); border-radius: 12px; padding: 1.25rem; box-shadow: 0 1px 4px rgb(0 0 0 / 8%); }
button { background: var(--accent); color: #fff; border: 0; border-radius: 8px; padding: .6rem 1.1rem; cursor: pointer; }
output { margin-inline-start: 1rem; font-size: 1.4rem; font-weight: 700; }
input { padding: .5rem; border: 1px solid #ccd; border-radius: 6px; margin: 0 .5rem; }
footer { text-align: center; padding: 2rem; color: #667; }
"""
    rel_logic = "../" + (f"{src}/logic.js" if src else "logic.js")
    unit = f"""import test from 'node:test';
import assert from 'node:assert/strict';
import {{ increment, validateEmail, formStatus, MESSAGES }} from '{rel_logic}';

test('increment adds one', () => {{
  assert.equal(increment(0), 1);
  assert.equal(increment(41), 42);
}});

test('validateEmail accepts and rejects', () => {{
  assert.ok(validateEmail('user@example.com'));
  assert.ok(!validateEmail('not-an-email'));
  assert.ok(!validateEmail('a@b'));
}});

test('formStatus messages', () => {{
  assert.equal(formStatus('user@example.com'), MESSAGES.ok);
  assert.equal(formStatus('bad'), MESSAGES.bad);
}});
"""
    checks = [
        {"name": "counter increments", "click": "[data-test=counter-btn]", "times": 2,
         "expect_text": {"[data-test=counter-value]": "2"}},
        {"name": "invalid email is rejected", "fill": {"[data-test=email-input]": "not-an-email"},
         "click": "[data-test=submit-btn]", "expect_text": {"[data-test=form-status]": t["bad"]}},
        {"name": "valid email is accepted", "fill": {"[data-test=email-input]": "user@example.com"},
         "click": "[data-test=submit-btn]", "expect_text": {"[data-test=form-status]": t["ok"]}},
    ]
    p = root_prefix
    return {f"{p}index.html": index, f"{p}src/logic.js": logic, f"{p}src/main.js": main, f"{p}src/style.css": css,
            "tests/logic.test.js": unit}, checks


def _api_files(title: str, description: str) -> dict:
    return {
        "app.py": f'"""{description or title} - REST API with a SQLite database (Python standard library only)."""\n' + """import json
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DB = Path(__file__).with_name("data.db")


def connect(path=DB):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)")
    return con


class Handler(BaseHTTPRequestHandler):
    db_path = DB

    def log_message(self, *a):
        pass

    def _json(self, code, obj=None):
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"status": "ok"})
        if self.path == "/":
            return self._json(200, {"name": __doc__.split(" - ")[0], "endpoints": ["GET /api/items", "POST /api/items", "DELETE /api/items/<id>", "GET /health"]})
        if self.path == "/api/items":
            with connect(self.db_path) as con:
                return self._json(200, [dict(r) for r in con.execute("SELECT * FROM items ORDER BY id")])
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/items":
            return self._json(404, {"error": "not found"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            name = str(data["name"]).strip()
            assert name
        except Exception:
            return self._json(400, {"error": "name is required"})
        with connect(self.db_path) as con:
            cur = con.execute("INSERT INTO items(name) VALUES(?)", (name,))
            return self._json(201, {"id": cur.lastrowid, "name": name, "done": 0})

    def do_DELETE(self):
        if not self.path.startswith("/api/items/"):
            return self._json(404, {"error": "not found"})
        with connect(self.db_path) as con:
            n = con.execute("DELETE FROM items WHERE id=?", (self.path.rsplit("/", 1)[-1],)).rowcount
        self._json(204 if n else 404, None if n else {"error": "not found"})


def serve(port=8000, db_path=DB):
    Handler.db_path = db_path
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"API running on http://127.0.0.1:{port}  (GET/POST /api/items, DELETE /api/items/<id>)", flush=True)
    serve(port).serve_forever()
""",
        "tests/__init__.py": "",
        "tests/test_api.py": """import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import app

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "t.db"
        self.srv = app.serve(0, self.db)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
        try:
            r = OPENER.open(req, timeout=10)
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_crud_and_persistence(self):
        self.assertEqual(self.call("GET", "/health"), (200, {"status": "ok"}))
        code, item = self.call("POST", "/api/items", {"name": "first"})
        self.assertEqual((code, item["name"]), (201, "first"))
        self.assertEqual(self.call("POST", "/api/items", {"name": ""})[0], 400)
        self.assertEqual([i["name"] for i in self.call("GET", "/api/items")[1]], ["first"])
        with app.connect(self.db) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
        self.assertEqual(self.call("DELETE", f"/api/items/{item['id']}")[0], 204)
        self.assertEqual(self.call("DELETE", f"/api/items/{item['id']}")[0], 404)


if __name__ == "__main__":
    unittest.main()
""",
    }


def _desktop_files(title: str, description: str) -> dict:
    return {
        "logic.py": """import json
from pathlib import Path


class TaskList:
    def __init__(self, path):
        self.path = Path(path)
        self.items = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def add(self, text):
        text = str(text).strip()
        if not text:
            raise ValueError("empty task")
        self.items.append(text)
        self.save()

    def remove(self, index):
        self.items.pop(int(index))
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")
""",
        "app.py": f'"""{description or title} - desktop app (Tkinter, runs on Windows, macOS and Linux)."""\n' + f"""import tkinter as tk
from pathlib import Path

from logic import TaskList

TITLE = {json.dumps(title)}


class App(tk.Tk):
    def __init__(self, data_file=Path.home() / ".{{}}-tasks.json".format(TITLE.lower().replace(" ", "-"))):
        super().__init__()
        self.title(TITLE)
        self.geometry("420x480")
        self.tasks = TaskList(data_file)
        self.entry = tk.Entry(self, font=("Segoe UI", 12))
        self.entry.pack(fill="x", padx=12, pady=(12, 6))
        self.entry.bind("<Return>", lambda e: self.add())
        row = tk.Frame(self)
        row.pack(fill="x", padx=12)
        tk.Button(row, text="Add / إضافة", command=self.add).pack(side="left")
        tk.Button(row, text="Delete / حذف", command=self.delete).pack(side="left", padx=6)
        self.listbox = tk.Listbox(self, font=("Segoe UI", 12))
        self.listbox.pack(fill="both", expand=True, padx=12, pady=12)
        self.refresh()

    def refresh(self):
        self.listbox.delete(0, "end")
        for t in self.tasks.items:
            self.listbox.insert("end", t)

    def add(self):
        try:
            self.tasks.add(self.entry.get())
        except ValueError:
            return
        self.entry.delete(0, "end")
        self.refresh()

    def delete(self):
        sel = self.listbox.curselection()
        if sel:
            self.tasks.remove(sel[0])
            self.refresh()


if __name__ == "__main__":
    App().mainloop()
""",
        "build_windows.bat": "@echo off\r\npython -m pip install pyinstaller\r\npyinstaller --onefile --windowed --name app app.py\r\necho Built dist\\app.exe\r\n",
        "tests/__init__.py": "",
        "tests/test_app.py": """import os
import sys
import tempfile
import unittest
from pathlib import Path

from logic import TaskList


class LogicTests(unittest.TestCase):
    def test_add_remove_persist(self):
        f = Path(tempfile.mkdtemp()) / "t.json"
        t = TaskList(f)
        t.add("مهمة أولى")
        t.add("second")
        t.remove(1)
        self.assertEqual(TaskList(f).items, ["مهمة أولى"])
        with self.assertRaises(ValueError):
            t.add("  ")


@unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a desktop session")
class GuiTests(unittest.TestCase):
    def test_window_adds_task(self):
        import app
        w = app.App(Path(tempfile.mkdtemp()) / "g.json")
        try:
            w.entry.insert(0, "from GUI")
            w.add()
            self.assertEqual(w.listbox.get(0, "end"), ("from GUI",))
        finally:
            w.destroy()


if __name__ == "__main__":
    unittest.main()
""",
    }


def template_files(template: str, slug: str, title: str, description: str, lang: str) -> tuple[dict, list]:
    if template == "wonba-fullstack":
        from . import fullstack
        return fullstack.starter_files(title, lang), []
    if template == "python-api":
        return _api_files(title, description), []
    if template == "desktop-app":
        return _desktop_files(title, description), []
    if template == "python-cli":
        files = {
            "main.py": f'"""{description or title}"""\nimport argparse\n\n\ndef greet(name: str) -> str:\n'
                       f'    return f"Hello, {{name}}!"\n\n\ndef main(argv=None) -> int:\n'
                       f'    parser = argparse.ArgumentParser(description={json.dumps(title)})\n'
                       f'    parser.add_argument("--name", default="World")\n    args = parser.parse_args(argv)\n'
                       f'    print(greet(args.name))\n    return 0\n\n\nif __name__ == "__main__":\n    raise SystemExit(main())\n',
            "tests/__init__.py": "",
            "tests/test_main.py": "import io\nimport unittest\nfrom contextlib import redirect_stdout\n\nimport main\n\n\n"
                                  "class MainTests(unittest.TestCase):\n    def test_greet(self):\n"
                                  "        self.assertEqual(main.greet('WONBA'), 'Hello, WONBA!')\n\n"
                                  "    def test_cli(self):\n        buf = io.StringIO()\n        with redirect_stdout(buf):\n"
                                  "            self.assertEqual(main.main(['--name', 'Ali']), 0)\n"
                                  "        self.assertIn('Hello, Ali!', buf.getvalue())\n\n\nif __name__ == '__main__':\n"
                                  "    unittest.main()\n",
        }
        checks = []
    elif template == "node-web":
        files, checks = _site(title, description, lang, "public/src", root_prefix="public/")
        files["server.js"] = """import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const port = Number(process.argv[2] || process.env.PORT || 3000);
const root = join(fileURLToPath(new URL('.', import.meta.url)), 'public');
const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png' };

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname === '/api/health') {
    res.writeHead(200, { 'content-type': 'application/json' });
    return res.end(JSON.stringify({ ok: true }));
  }
  let rel = normalize(decodeURIComponent(url.pathname)).replace(/^([/\\\\]*\\.\\.)+/, '');
  if (rel.endsWith('/') || rel.endsWith('\\\\')) rel += 'index.html';
  const file = join(root, rel);
  if (!file.startsWith(root)) { res.writeHead(403); return res.end(); }
  try {
    const data = await readFile(file);
    res.writeHead(200, { 'content-type': types[extname(file)] || 'application/octet-stream' });
    res.end(data);
  } catch {
    res.writeHead(404, { 'content-type': 'text/plain' });
    res.end('not found');
  }
}).listen(port, '127.0.0.1', () => console.log(`Server running at http://127.0.0.1:${port}/`));
"""
        files["package.json"] = json.dumps({"name": slug, "version": "0.1.0", "private": True, "type": "module",
                                            "scripts": {"start": "node server.js", "test": "node --test"}}, indent=2) + "\n"
    else:
        files, checks = _site(title, description, lang, "src")
        if template == "vite-site":
            files["package.json"] = json.dumps({
                "name": slug, "version": "0.1.0", "private": True, "type": "module",
                "scripts": {"dev": "vite", "build": "vite build", "preview": "vite preview", "test": "node --test"},
                "devDependencies": {"vite": "^6.3.5"}}, indent=2) + "\n"
        else:
            files.pop("tests/logic.test.js")
    files[".gitignore"] = "node_modules/\ndist/\n.venv/\n__pycache__/\n"
    files["README.md"] = f"# {title}\n\n{description}\n\nCreated by WONBA (template: {template}).\n"
    return files, checks


class _HTMLRefs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self._in_title, self.refs = "", False, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "script" and a.get("src"):
            self.refs.append(a["src"])
        elif tag == "link" and a.get("href") and any(r in (a.get("rel") or "") for r in ("stylesheet", "icon", "modulepreload")):
            self.refs.append(a["href"])
        elif tag in ("img", "source") and a.get("src"):
            self.refs.append(a["src"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


class ProjectManager:
    def __init__(self, app):
        self.app = app
        self.root = Path(app.workspace) / "projects"
        self._servers: dict[str, dict] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ registry
    def _save(self, name: str, **f):
        now = time.time()
        row = self.app.db.one("SELECT * FROM projects WHERE name=?", (name,))
        if row is None:
            self.app.db.execute("INSERT INTO projects(name,path,kind,description,commands,status,created,updated,last_result)"
                                " VALUES(?,?,?,?,?,?,?,?,?)",
                                (name, f.get("path", ""), f.get("kind", ""), f.get("description", ""),
                                 json.dumps(f.get("commands", {}), ensure_ascii=False), f.get("status", "created"),
                                 now, now, json.dumps(f.get("last_result")) if f.get("last_result") else None))
            return
        for k, v in f.items():
            if k in ("commands", "last_result"):
                v = json.dumps(v, ensure_ascii=False, default=str)
            self.app.db.execute(f"UPDATE projects SET {k}=?, updated=? WHERE name=?", (v, now, name))

    def get(self, name: str) -> dict | None:
        r = self.app.db.one("SELECT * FROM projects WHERE name=?", (name,)) or \
            self.app.db.one("SELECT * FROM projects WHERE name=?", (slugify(name),))
        if not r:
            return None
        r["commands"] = json.loads(r["commands"] or "{}")
        r["last_result"] = json.loads(r["last_result"]) if r.get("last_result") else None
        man = Path(r["path"]) / "wonba.json"
        if man.is_file():
            try:
                m = json.loads(man.read_text(encoding="utf-8"))
                r["commands"].update({k: v for k, v in m.get("commands", {}).items()})
                r["commands"]["pages"] = m.get("pages", r["commands"].get("pages", ["/"]))
                r["commands"]["checks"] = m.get("checks", r["commands"].get("checks", []))
            except ValueError:
                pass
        srv = self._servers.get(r["name"])
        r["server"] = srv if srv and self._alive(srv) else None
        return r

    def list(self) -> list:
        rows = self.app.db.query("SELECT name,path,kind,description,status,updated FROM projects ORDER BY updated DESC")
        for r in rows:
            srv = self._servers.get(r["name"])
            r["url"] = srv["url"] if srv and self._alive(srv) else None
        return rows

    # ------------------------------------------------------------------ helpers
    def _py_cmd(self) -> str:
        exe = sys.executable
        if getattr(sys, "frozen", False) or not exe:
            exe = shutil.which("python") or shutil.which("python3") or shutil.which("py") or "python"
        return f'& "{exe}"' if self.app.platform == "windows" else f'"{exe}"'

    def _cmd(self, template: str | None, **kw) -> str | None:
        return template.format(python=self._py_cmd(), **kw) if template else None

    def _run(self, cmd: str, cwd, task_id: str, title: str, approved=(), background=False, timeout=None) -> dict:
        term = getattr(self.app, "terminal", None)
        if term is None:
            return {"ok": False, "error": "live terminal engine unavailable", "exit_code": None}
        a = analyze_command(cmd, str(cwd), str(self.app.workspace), str(self.app.data_dir))
        pre = a.categories <= (set(approved) | {"read", "write"})
        try:
            return term.run(cmd, cwd=str(cwd), task_id=task_id, title=title, background=background,
                            timeout=timeout, preapproved=pre)
        except PermissionError as e:
            return {"ok": False, "error": str(e), "denied": True, "exit_code": None}

    def _write(self, path: Path, content: str, task_id: str, undo: bool = True) -> str:
        pre = self.app.undo.before_write(str(path)) if undo else None
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        uid = self.app.undo.after_write(str(path), pre, task_id) if undo else ""
        self.app.events.emit("file_changed", path=str(path), task_id=task_id, undo_id=uid, bytes=len(content.encode()),
                             action="modified" if pre and pre.get("existed") else "created")
        return uid

    def _step(self, task_id, key, title, status, detail="", steps=None, **extra):
        self.app.events.emit("task_step", task_id=task_id, step=key, title=title, status=status, detail=str(detail)[:600])
        if steps is not None:
            for s in steps:
                if s["step"] == key:
                    s.update(status=status, detail=str(detail)[:600], **extra)
                    break
            else:
                steps.append({"step": key, "title": title, "status": status, "detail": str(detail)[:600], **extra})

    def _alive(self, srv: dict) -> bool:
        term = getattr(self.app, "terminal", None)
        if term is None:
            return False
        try:
            return term.read(srv["session_id"], 10 ** 12).get("status") in ("running", "starting")
        except Exception:
            return False

    def _project_or_error(self, name):
        p = self.get(name)
        return (p, None) if p else (None, {"ok": False, "error": f"unknown project '{name}'"})

    # ------------------------------------------------------------------ create / import
    def create(self, name: str, template: str = "vite-site", description: str = "", files: dict | None = None,
               task_id: str = "", lang: str | None = None) -> dict:
        if template not in KINDS:
            return {"ok": False, "error": f"unknown template '{template}'", "templates": sorted(KINDS)}
        slug = slugify(name)
        path = self.root / slug
        if path.exists() and any(path.iterdir()):
            return {"ok": False, "error": f"project folder already exists: {path}"}
        lang = lang or ("ar" if ARABIC.search(f"{name} {description}") else "en")
        title = (description.strip().splitlines() or [name])[0][:80] if description else name
        fmap, checks = template_files(template, slug, title, description, lang)
        for rel, content in (files or {}).items():
            relp = Path(str(rel).replace("\\", "/"))
            if relp.is_absolute() or ".." in relp.parts:
                return {"ok": False, "error": f"unsafe file path: {rel}"}
            fmap[relp.as_posix()] = content
        k = KINDS[template]
        commands = {"install": k["install"], "start": k["start"], "test": k["test"], "build": k.get("build")}
        manifest = {"name": slug, "template": template, "description": description, "lang": lang,
                    "commands": commands, "pages": ["/"] if k["start"] else [], "checks": checks}
        fmap.setdefault("wonba.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        path.mkdir(parents=True, exist_ok=True)
        for rel, content in fmap.items():
            self._write(path / rel, content, task_id, undo=False)
        uid = self.app.undo.record("dir_create", f"created project {slug} ({len(fmap)} files)", {"path": str(path)}, task_id)
        self._save(slug, path=str(path), kind=template, description=description,
                   commands={**commands, "pages": manifest["pages"], "checks": checks}, status="created")
        self.app.audit.record("project_created", name=slug, path=str(path), template=template, files=len(fmap))
        return {"ok": True, "name": slug, "path": str(path), "template": template, "files": sorted(fmap), "undo_id": uid}

    def import_project(self, path: str, name: str | None = None) -> dict:
        gh = getattr(self.app, "github", None)
        if gh is None:
            return {"ok": False, "error": "github/analyzer module unavailable"}
        an = gh.analyze(path)
        if not an.get("ok"):
            return an
        c = an.get("commands", {})
        start = c.get("run")
        if "static-site" in an["types"]:
            start = KINDS["static-site"]["start"]
        slug = slugify(name or Path(an["path"]).name)
        commands = {"install": c.get("install"), "start": start, "test": c.get("test"), "build": c.get("build"),
                    "pages": ["/"] if start else [], "checks": []}
        self._save(slug, path=an["path"], kind="external:" + ",".join(an["types"]), description=an.get("readme", "")[:300],
                   commands=commands, status="imported")
        return {"ok": True, "name": slug, "path": an["path"], "commands": commands, "analysis": an}

    # ------------------------------------------------------------------ lifecycle
    def install(self, name: str, task_id: str = "", approved=()) -> dict:
        p, err = self._project_or_error(name)
        if err:
            return err
        cmd = self._cmd(p["commands"].get("install"))
        if not cmd:
            return {"ok": True, "skipped": True, "reason": "no dependencies to install"}
        r = self._run(cmd, p["path"], task_id, f"install deps: {p['name']}", approved, timeout=1800)
        ok = r.get("exit_code") == 0
        self._save(p["name"], status="installed" if ok else "install_failed")
        return {"ok": ok, "command": cmd, "exit_code": r.get("exit_code"), "command_id": r.get("command_id"),
                "output_tail": strip_ansi(r.get("output", ""))[-2000:], "error": r.get("error", "" if ok else "install failed")}

    def start(self, name: str, task_id: str = "", port: int | None = None, approved=(), wait: float = 90) -> dict:
        p, err = self._project_or_error(name)
        if err:
            return err
        tpl = p["commands"].get("start")
        if not tpl:
            return {"ok": False, "error": "this project has no server to start"}
        with self._lock:
            cur = self._servers.get(p["name"])
            if cur and self._alive(cur):
                return {"ok": True, "already_running": True, **cur}
        port = port or free_port()
        cmd = self._cmd(tpl, port=port)
        r = self._run(cmd, p["path"], task_id, f"dev server: {p['name']}", approved, background=True)
        sid = r.get("session_id")
        if not sid or r.get("denied"):
            return {"ok": False, "error": r.get("error", "server did not start"), "command": cmd}
        url = f"http://127.0.0.1:{port}/" if "{port}" in tpl else None
        buf, off, deadline = "", 0, time.time() + wait
        term = self.app.terminal
        while time.time() < deadline:
            self.app.stop.check()
            st = term.read(sid, off)
            buf += st.get("data", "") or ""
            off = st.get("offset", off)
            if st.get("status") not in (None, "running", "starting"):
                return {"ok": False, "error": f"server exited early ({st.get('status')}, exit code {st.get('exit_code')})",
                        "command": cmd, "output_tail": strip_ansi(buf)[-2000:]}
            if not url:
                m = URL_RX.search(strip_ansi(buf))
                if m:
                    url = m.group(0).replace("0.0.0.0", "127.0.0.1").rstrip("/") + "/"
            if url and self.http_check(url, expect_status=None).get("status"):
                srv = {"session_id": sid, "url": url, "port": port, "command": cmd, "started": time.time(),
                       "command_id": r.get("command_id")}
                self._servers[p["name"]] = srv
                self._save(p["name"], status="running")
                self.app.events.emit("server_started", project=p["name"], url=url, session_id=sid, task_id=task_id)
                return {"ok": True, **srv}
            time.sleep(0.4)
        term.kill(sid, "server start timeout")
        return {"ok": False, "error": f"server not reachable within {wait}s", "command": cmd,
                "output_tail": strip_ansi(buf)[-2000:]}

    def stop(self, name: str) -> dict:
        p = self.get(name)
        key = p["name"] if p else name
        srv = self._servers.pop(key, None)
        if not srv:
            return {"ok": True, "was_running": False}
        res = self.app.terminal.kill(srv["session_id"], "project stop") if getattr(self.app, "terminal", None) else {}
        self._save(key, status="stopped")
        self.app.events.emit("server_stopped", project=key, url=srv["url"])
        return {"ok": True, "was_running": True, "url": srv["url"], "kill": res}

    def on_stop(self, reason):
        self._servers.clear()

    # ------------------------------------------------------------------ checks
    def http_check(self, url: str, expect_status: int | None = 200, contains: str | None = None) -> dict:
        if self.app.offline and not is_loopback(url):
            return {"ok": False, "url": url, "error": "offline mode"}
        try:
            with open_url(url, timeout=15) as r:
                status, body, ctype = r.status, r.read(2_000_000), r.headers.get("Content-Type", "")
        except HTTPError as e:
            status, body, ctype = e.code, e.read(200_000) if hasattr(e, "read") else b"", e.headers.get("Content-Type", "") if e.headers else ""
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "url": url, "status": None, "error": f"{type(e).__name__}: {e}"}
        text = body.decode("utf-8", "replace")
        m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        ok = (expect_status is None or status == expect_status) and (contains is None or contains in text)
        return {"ok": ok, "url": url, "status": status, "content_type": ctype, "bytes": len(body),
                "title": html.unescape(m.group(1).strip()) if m else None, "_body": text if "html" in ctype else ""}

    def _http_checks(self, base: str, pages: list) -> list:
        ev, seen = [], set()
        origin = urlparse(base).netloc
        for page in pages or ["/"]:
            url = urljoin(base, page)
            r = self.http_check(url)
            body = r.pop("_body", "")
            ev.append({"check": f"http {page}", "ok": bool(r["ok"] and (r.get("title") or "html" not in r.get("content_type", ""))),
                       **{k: r.get(k) for k in ("url", "status", "title", "content_type", "error")}})
            if not body:
                continue
            parser = _HTMLRefs()
            parser.feed(body)
            for ref in parser.refs[:40]:
                if ref.startswith(("data:", "#", "mailto:")):
                    continue
                aurl = urljoin(url, ref)
                if urlparse(aurl).netloc != origin or aurl in seen:
                    continue
                seen.add(aurl)
                a = self.http_check(aurl)
                a.pop("_body", None)
                ev.append({"check": f"asset {urlparse(aurl).path}", "ok": a["ok"], "url": aurl, "status": a.get("status"),
                           "error": a.get("error")})
        return ev

    def _browser_candidates(self) -> list:
        exe = self.app.settings.get("browser.executable")
        cands = [{"executable_path": exe}] if exe else []
        if self.app.platform == "windows":
            cands += [{"channel": "msedge"}, {"channel": "chrome"}]
        else:
            for b in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"):
                w = shutil.which(b)
                if w:
                    cands.append({"executable_path": w})
            if self.app.platform == "macos":
                cands += [{"channel": "chrome"}, {"channel": "msedge"}]
        cands.append({})
        args = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
        return [dict(c, headless=True, args=args) for c in cands]

    def _browser_check(self, url: str, checks: list, name: str) -> dict:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return self._dumpdom_check(url, checks)
        shots = Path(self.app.data_dir) / "screenshots"
        shots.mkdir(parents=True, exist_ok=True)
        res = {"check": "browser", "ok": False, "url": url, "interactions": [], "console_errors": [], "page_errors": []}
        try:
            with sync_playwright() as pw:
                browser, used, errs = None, None, []
                for opts in self._browser_candidates():
                    try:
                        browser = pw.chromium.launch(**opts)
                        used = opts.get("channel") or opts.get("executable_path") or "playwright-chromium"
                        break
                    except Exception as e:  # noqa: BLE001
                        errs.append(f"{opts.get('channel') or opts.get('executable_path') or 'bundled'}: {str(e)[:120]}")
                if browser is None:
                    return {**self._dumpdom_check(url, checks), "launch_errors": errs}
                res["browser"] = used
                page = browser.new_page()
                page.on("console", lambda m: res["console_errors"].append(m.text)
                        if m.type == "error" and "favicon" not in m.text else None)
                page.on("pageerror", lambda e: res["page_errors"].append(str(e)))
                resp = page.goto(url, wait_until="load", timeout=30000)
                res["status"] = resp.status if resp else None
                res["title"] = page.title()
                covered = set()
                for chk in checks or []:
                    item = {"name": chk.get("name", "check"), "ok": True}
                    try:
                        page.goto(url, wait_until="load", timeout=30000)
                        for sel, val in (chk.get("fill") or {}).items():
                            page.fill(sel, val, timeout=5000)
                        if chk.get("click"):
                            covered.add(chk["click"])
                            for _ in range(int(chk.get("times", 1))):
                                page.click(chk["click"], timeout=5000)
                        for sel, exp in (chk.get("expect_text") or {}).items():
                            actual, t_end = "", time.time() + 3
                            while time.time() < t_end:
                                actual = (page.text_content(sel, timeout=5000) or "").strip()
                                if exp in actual:
                                    break
                                time.sleep(0.1)
                            item.setdefault("expect", {})[sel] = {"expected": exp, "actual": actual}
                            item["ok"] = item["ok"] and exp in actual
                    except Exception as e:  # noqa: BLE001
                        item.update(ok=False, error=f"{type(e).__name__}: {str(e)[:200]}")
                    res["interactions"].append(item)
                page.goto(url, wait_until="load", timeout=30000)
                for el in page.query_selector_all("button[data-test], [role=button][data-test]")[:20]:
                    sel = f"[data-test={el.get_attribute('data-test')}]"
                    if sel in covered or (el.get_attribute("type") or "") == "submit":
                        continue
                    before = len(res["console_errors"]) + len(res["page_errors"])
                    try:
                        el.click(timeout=3000)
                        page.wait_for_timeout(150)
                        ok = len(res["console_errors"]) + len(res["page_errors"]) == before
                        res["interactions"].append({"name": f"click {sel}", "ok": ok})
                    except Exception as e:  # noqa: BLE001
                        res["interactions"].append({"name": f"click {sel}", "ok": False, "error": str(e)[:160]})
                shot = shots / f"{slugify(name)}-{int(time.time())}.png"
                page.screenshot(path=str(shot), full_page=True)
                res["screenshot"] = str(shot)
                browser.close()
        except Exception as e:  # noqa: BLE001
            res["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            return res
        res["ok"] = (res.get("status") == 200 and bool(res.get("title")) and not res["console_errors"]
                     and not res["page_errors"] and all(i["ok"] for i in res["interactions"]))
        return res

    def _dumpdom_check(self, url: str, checks: list) -> dict:
        exe = next((shutil.which(b) for b in ("google-chrome", "chromium", "chromium-browser", "msedge", "chrome")
                    if shutil.which(b)), None)
        if not exe:
            return {"check": "browser", "ok": True, "skipped": True, "reason": "no browser engine available"}
        args = [exe, "--headless=new", "--disable-gpu", "--dump-dom", url]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.insert(1, "--no-sandbox")
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=60).stdout
        except Exception as e:  # noqa: BLE001
            return {"check": "browser", "ok": False, "method": "dump-dom", "error": str(e)}
        sels = {re.sub(r"\[data-test=([\w-]+)\]", r"\1", s) for c in checks for s in
                list((c.get("expect_text") or {}).keys()) + [c.get("click", "")] if s}
        missing = [s for s in sels if f'data-test="{s}"' not in out]
        return {"check": "browser", "method": "dump-dom", "ok": bool(re.search(r"<title>.+</title>", out)) and not missing,
                "missing_elements": missing, "note": "rendered DOM only; interactions need playwright"}

    def test(self, name: str, task_id: str = "", approved=(), browser: bool = True, steps: list | None = None) -> dict:
        p, err = self._project_or_error(name)
        if err:
            return err
        c, ev, url = p["commands"], [], None
        self._step(task_id, "test", f"Test {p['name']}", "running", steps=steps)
        if c.get("test"):
            cmd = self._cmd(c["test"])
            r = self._run(cmd, p["path"], task_id, f"tests: {p['name']}", approved, timeout=900)
            ev.append({"check": "unit_tests", "ok": r.get("exit_code") == 0, "command": cmd, "exit_code": r.get("exit_code"),
                       "command_id": r.get("command_id"), "error": r.get("error"),
                       "output_tail": strip_ansi(r.get("output", ""))[-1500:]})
        if c.get("start"):
            s = self.start(p["name"], task_id, approved=approved)
            if not s.get("ok"):
                ev.append({"check": "server_start", "ok": False, "error": s.get("error"), "output_tail": s.get("output_tail")})
            else:
                url = s["url"]
                ev += self._http_checks(url, c.get("pages") or ["/"])
                if (Path(p["path"]) / "server" / "api.js").is_file() and (Path(p["path"]) / "server" / "wonba-runtime.js").is_file():
                    ev.append(self._api_check(p))
                if browser:
                    ev.append(self._browser_check(url, c.get("checks") or [], p["name"]))
        counted = [e for e in ev if not e.get("skipped")]
        ok = bool(counted) and all(e["ok"] for e in counted)
        result = {"ok": ok, "project": p["name"], "url": url, "evidence": ev,
                  "failed": [e["check"] for e in counted if not e["ok"]]}
        self._save(p["name"], status="verified" if ok else "tests_failed", last_result=result)
        self.app.audit.record("project_test", project=p["name"], ok=ok, checks=len(ev), failed=result["failed"])
        self._step(task_id, "test", f"Test {p['name']}", "done" if ok else "failed",
                   f"{len(counted) - len(result['failed'])}/{len(counted)} checks passed", steps=steps)
        return result

    def _api_check(self, p: dict) -> dict:
        """A full-stack app's API end to end (health, a new account, signing in, every GET route), on a second server that
        uses a copy of the app's data: checking never adds accounts to the user's own database (the first is the admin)."""
        import tempfile
        from . import fullstack
        folder = Path(p["path"])
        tmp = Path(tempfile.mkdtemp(prefix="wonba-apicheck-"))
        try:
            db = folder / "data" / "app.db"
            if db.is_file():
                shutil.copy2(db, tmp / "app.db")
            files = {"server/api.js": (folder / "server" / "api.js").read_text(encoding="utf-8", errors="replace")}
            app = fullstack.start(folder, env={"WONBA_DATA": str(tmp)})
            try:
                rep = fullstack.api_check(app.url, files)
            finally:
                app.stop()
            self.app.audit.record("project_api_check", project=p["name"], ok=rep["ok"], problems=len(rep["problems"]))
            return {"check": "api_end_to_end", "ok": rep["ok"], "passed": rep["passed"][:30], "problems": rep["problems"][:30],
                    "server_log_tail": [x for x in app.log if not x.startswith("[api] GET /api/health")][-25:]}
        except Exception as e:  # noqa: BLE001 - reported as a failed check with its reason
            return {"check": "api_end_to_end", "ok": False, "error": str(e)[:2000]}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def open_browser(self, name_or_url: str, task_id: str = "") -> dict:
        url = name_or_url
        if not re.match(r"https?://", name_or_url):
            p = self.get(name_or_url)
            if not p or not p.get("server"):
                return {"ok": False, "error": "project is not running; start it first"}
            url = p["server"]["url"]
        headless = os.environ.get("WONBA_HEADLESS") == "1" or (
            self.app.platform == "linux" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")))
        if headless:
            self.app.events.emit("browser_open_skipped", url=url, task_id=task_id, reason="headless")
            return {"ok": True, "opened": False, "skipped": True, "url": url, "reason": "no display (headless environment)"}
        opened = bool(webbrowser.open(url, new=2))
        self.app.audit.record("browser_opened", url=url, opened=opened)
        self.app.events.emit("browser_opened", url=url, task_id=task_id, opened=opened)
        return {"ok": opened, "opened": opened, "url": url}

    # ------------------------------------------------------------------ fix loop
    def _fix_context(self, p: dict, result: dict) -> dict:
        root, files, budget = Path(p["path"]), {}, 40_000
        for f in sorted(root.rglob("*")):
            if any(part in SKIP for part in f.relative_to(root).parts) or not f.is_file():
                continue
            if f.name.endswith(("lock.json", ".lock", ".png", ".jpg", ".ico", ".gif", ".woff", ".woff2")) or f.stat().st_size > 60_000:
                continue
            try:
                txt = f.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if len(txt) > budget:
                break
            files[f.relative_to(root).as_posix()] = txt
            budget -= len(txt)
        failing = [e for e in result.get("evidence", []) if not e.get("ok") and not e.get("skipped")]
        return {"project": p["name"], "path": str(root), "kind": p["kind"], "failing": failing, "files": files}

    def _llm_fixer(self, ctx: dict) -> list:
        llm = getattr(self.app, "llm", None)
        if llm is None:
            return []
        schema = {"type": "object", "required": ["edits"], "properties": {"edits": {"type": "array", "items": {
            "type": "object", "required": ["path", "search", "replace"],
            "properties": {"path": {"type": "string"}, "search": {"type": "string"}, "replace": {"type": "string"}}}}}}
        files = "\n\n".join(f"=== {k} ===\n{v}" for k, v in ctx["files"].items())
        msgs = [{"role": "system", "content": "You fix bugs in a project so its failing checks pass. Reply ONLY with JSON "
                                              '{"edits":[{"path":..., "search":..., "replace":...}]}. "search" must be an exact '
                                              "snippet that appears once in that file. Make the smallest correct change."},
                {"role": "user", "content": f"Project type: {ctx['kind']}\nFailing checks:\n"
                                            f"{json.dumps(ctx['failing'], ensure_ascii=False, default=str)[:6000]}\n\nFiles:\n{files}"}]
        try:
            res = llm.chat(msgs, json_schema=schema)
            m = re.search(r"\{.*\}", getattr(res, "content", "") or "", re.S)
            return (json.loads(m.group(0)) if m else {}).get("edits", [])
        except Exception:  # noqa: BLE001
            return []

    def apply_edits(self, name: str, edits: list, task_id: str = "") -> list:
        p, err = self._project_or_error(name)
        if err:
            return [err]
        root, out = Path(p["path"]).resolve(), []
        for e in edits:
            rel = str(e.get("path", "")).replace("\\", "/")
            target = (root / rel).resolve()
            if root not in target.parents:
                out.append({"path": rel, "ok": False, "error": "path outside project"})
                continue
            try:
                if "search" in e:
                    old = target.read_text(encoding="utf-8")
                    n = old.count(e["search"])
                    if n != 1:
                        out.append({"path": rel, "ok": False, "error": f"search text found {n} times (need exactly 1)"})
                        continue
                    new = old.replace(e["search"], e.get("replace", ""), 1)
                else:
                    new = e["content"]
                uid = self._write(target, new, task_id)
                out.append({"path": rel, "ok": True, "undo_id": uid})
            except Exception as ex:  # noqa: BLE001
                out.append({"path": rel, "ok": False, "error": f"{type(ex).__name__}: {ex}"})
        return out

    def fix_loop(self, name: str, fixer=None, max_rounds: int = 3, task_id: str = "", approved=(),
                 initial: dict | None = None) -> dict:
        p, err = self._project_or_error(name)
        if err:
            return err
        result = initial or self.test(p["name"], task_id, approved)
        history, rnd = [], 0
        fix = fixer or self._llm_fixer
        while not result.get("ok") and rnd < max_rounds:
            rnd += 1
            self._step(task_id, f"fix_{rnd}", f"Fix round {rnd}", "running", ", ".join(result.get("failed", [])))
            try:
                edits = fix(self._fix_context(self.get(p["name"]), result)) or []
            except Exception as e:  # noqa: BLE001
                edits, note = [], f"fixer error: {e}"
            else:
                note = "" if edits else ("no language model available to propose fixes"
                                         if fixer is None and getattr(self.app, "llm", None) is None else "fixer proposed no edits")
            if not edits:
                history.append({"round": rnd, "applied": [], "note": note})
                self._step(task_id, f"fix_{rnd}", f"Fix round {rnd}", "failed", note)
                break
            applied = self.apply_edits(p["name"], edits, task_id)
            history.append({"round": rnd, "failing": result.get("failed", []), "applied": applied})
            self._step(task_id, f"fix_{rnd}", f"Fix round {rnd}", "done",
                       f"applied {sum(a['ok'] for a in applied)}/{len(applied)} edits")
            if p["name"] in self._servers:
                self.stop(p["name"])
            result = self.test(p["name"], task_id, approved)
        return {"ok": bool(result.get("ok")), "rounds": rnd, "history": history, "final": result}

    # ------------------------------------------------------------------ website pipeline
    def build_website(self, name: str, description: str, template: str = "vite-site", task_id: str = "",
                      files: dict | None = None, open_browser: bool = True, approved=(), fixer=None) -> dict:
        task_id = task_id or "site-" + uuid.uuid4().hex[:8]
        steps: list = []
        if template not in KINDS or template == "python-cli":
            template = "vite-site"
        tc = getattr(self.app, "toolchain", None)
        self._step(task_id, "check_env", "Check development environment", "running", steps=steps)
        tools = tc.detect(["python", "node", "npm", "git"], visible=True, task_id=task_id) if tc else {}
        self._step(task_id, "check_env", "Check development environment", "done",
                   ", ".join(f"{k} {v.get('version') or 'missing'}" for k, v in tools.items()), steps=steps)
        missing = [t for t in KINDS[template]["needs"] if not tools.get(t, {}).get("installed")]
        if missing:
            self._step(task_id, "install_tools", f"Install missing tools: {', '.join(missing)}", "running", steps=steps)
            r = tc.install("node", task_id=task_id) if tc else {"ok": False, "error": "toolchain unavailable"}
            if r.get("ok"):
                self._step(task_id, "install_tools", "Install missing tools", "done", f"node {r.get('version')}", steps=steps)
            else:
                self._step(task_id, "install_tools", "Install missing tools", "failed",
                           f"{r.get('error')} - switching to the static-site template (no Node.js needed)", steps=steps)
                template = "static-site"
        p = self.get(name)
        if p and Path(p["path"]).is_dir():
            self._step(task_id, "create_project", "Create project", "skipped", f"reusing existing project {p['path']}", steps=steps)
        else:
            c = self.create(name, template, description, files, task_id)
            if not c.get("ok"):
                self._step(task_id, "create_project", "Create project", "failed", c.get("error"), steps=steps)
                return {"ok": False, "verified": False, "error": c.get("error"), "steps": steps, "task_id": task_id}
            self._step(task_id, "create_project", "Create project and write files", "done",
                       f"{c['path']} ({len(c['files'])} files: {', '.join(c['files'][:8])})", steps=steps)
            p = self.get(name)
        if p["commands"].get("install"):
            self._step(task_id, "install_deps", "Install dependencies", "running", p["commands"]["install"], steps=steps)
            r = self.install(p["name"], task_id, approved)
            self._step(task_id, "install_deps", "Install dependencies", "done" if r["ok"] else "failed",
                       r.get("error") or f"exit code {r.get('exit_code')}", steps=steps)
            if not r["ok"]:
                return {"ok": False, "verified": False, "error": "dependency install failed", "steps": steps,
                        "install": r, "task_id": task_id, "project": p["name"], "path": p["path"]}
        self._step(task_id, "start_server", "Start dev server", "running", steps=steps)
        s = self.start(p["name"], task_id, approved=approved)
        self._step(task_id, "start_server", "Start dev server", "done" if s.get("ok") else "failed",
                   s.get("url") or s.get("error"), steps=steps)
        if s.get("ok") and open_browser:
            o = self.open_browser(s["url"], task_id)
            self._step(task_id, "open_browser", "Open the site in the browser",
                       "done" if o.get("opened") else ("skipped" if o.get("skipped") else "failed"),
                       o.get("reason") or o.get("url"), steps=steps)
        t = self.test(p["name"], task_id, approved, steps=steps)
        fix = None
        if not t["ok"]:
            fix = self.fix_loop(p["name"], fixer=fixer, task_id=task_id, approved=approved, initial=t)
            t = fix["final"]
        verified = bool(t.get("ok"))
        self._step(task_id, "verify", "Final verification", "done" if verified else "failed",
                   "all checks passed" if verified else "failed: " + ", ".join(t.get("failed", [])), steps=steps)
        res = {"ok": verified, "verified": verified, "task_id": task_id, "project": p["name"], "path": p["path"],
               "template": template, "url": t.get("url") or s.get("url"), "steps": steps, "evidence": t.get("evidence", []),
               "fix": fix, "server_session": (self._servers.get(p["name"]) or {}).get("session_id")}
        self.app.audit.record("website_build", project=p["name"], verified=verified, url=res["url"], template=template)
        return res

    # ------------------------------------------------------------------ tools
    def register_tools(self, registry):
        ws, dd = lambda: str(self.app.workspace), lambda: str(self.app.data_dir)

        def cmd_assess(key):
            def f(a, c):
                p = self.get(a.get("name", ""))
                cmd = self._cmd((p or {}).get("commands", {}).get(key), port=0) if p else None
                return analyze_command(cmd, p["path"], ws(), dd()) if cmd else Assessment({"read"})
            return f

        def test_assess(a, c):
            out = Assessment({"read"})
            for k in ("test", "start"):
                out.merge(cmd_assess(k)(a, c))
            if len(out.categories) > 1:
                out.categories.discard("read")
            return out

        def http_assess(a, c):
            return Assessment({"read"}) if is_loopback(a.get("url", "")) else Assessment({"network"}, ["request to a remote site"])

        approved = lambda c, a=None: ("write", "install_project", "execute")  # noqa: E731
        templates = sorted(KINDS)
        reg = registry.register
        reg(Tool("project_create", "Create a new real project from a template in the workspace (writes all files).",
                 {"type": "object", "properties": {"name": {"type": "string"}, "template": {"type": "string", "enum": templates},
                                                   "description": {"type": "string"}}, "required": ["name"]},
                 lambda a, c: self.create(a["name"], a.get("template", "vite-site"), a.get("description", ""), task_id=c.task_id),
                 categories=("write",), group="dev", summary=lambda a: f"Create project {a.get('name')} ({a.get('template', 'vite-site')})"))
        reg(Tool("project_import", "Register an existing folder (e.g. a cloned repo) as a project so it can be installed, run and tested.",
                 {"type": "object", "properties": {"path": {"type": "string"}, "name": {"type": "string"}}, "required": ["path"]},
                 lambda a, c: self.import_project(a["path"], a.get("name")), categories=("read",), group="dev"))
        reg(Tool("project_install", "Install the project's dependencies (npm install / pip ...), shown live.",
                 {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                 lambda a, c: self.install(a["name"], c.task_id, approved(c)), assess=cmd_assess("install"), group="dev",
                 summary=lambda a: f"Install dependencies of {a.get('name')}"))
        reg(Tool("project_start", "Start the project's dev server in the background and wait until it answers.",
                 {"type": "object", "properties": {"name": {"type": "string"}, "port": {"type": "integer"}}, "required": ["name"]},
                 lambda a, c: self.start(a["name"], c.task_id, a.get("port"), approved(c)), assess=cmd_assess("start"),
                 group="dev", summary=lambda a: f"Start dev server of {a.get('name')}"))
        reg(Tool("project_stop", "Stop the dev server WONBA started for a project.",
                 {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                 lambda a, c: self.stop(a["name"]), categories=("write",), group="dev"))
        reg(Tool("project_test", "Run the project's tests: unit tests, HTTP checks of pages/assets and real-browser checks.",
                 {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                 lambda a, c: self.test(a["name"], c.task_id, approved(c)), assess=test_assess, group="dev",
                 summary=lambda a: f"Test project {a.get('name')}"))
        reg(Tool("project_fix", "Run the fix loop: test, ask the local model for minimal edits, apply them, retest.",
                 {"type": "object", "properties": {"name": {"type": "string"}, "max_rounds": {"type": "integer"}}, "required": ["name"]},
                 lambda a, c: self.fix_loop(a["name"], max_rounds=a.get("max_rounds", 3), task_id=c.task_id, approved=approved(c)),
                 assess=test_assess, group="dev"))
        reg(Tool("project_open", "Open a running project (or a URL) in the desktop browser.",
                 {"type": "object", "properties": {"name_or_url": {"type": "string"}}, "required": ["name_or_url"]},
                 lambda a, c: self.open_browser(a["name_or_url"], c.task_id), categories=("read",), group="dev"))
        reg(Tool("project_list", "List WONBA projects with status and URL.", {"type": "object", "properties": {}},
                 lambda a, c: {"projects": self.list()}, categories=("read",), group="dev"))
        reg(Tool("website_build", "Build a website end to end: check tools, install missing ones (separate approval), "
                                  "create the project, install dependencies, start the dev server, open the browser, "
                                  "test pages and functions in a real browser, fix and retest.",
                 {"type": "object", "properties": {"name": {"type": "string"}, "description": {"type": "string"},
                                                   "template": {"type": "string", "enum": ["vite-site", "node-web", "static-site", "wonba-fullstack"]}},
                  "required": ["name", "description"]},
                 lambda a, c: self.build_website(a["name"], a["description"], a.get("template", "vite-site"), c.task_id,
                                                 approved=approved(c)),
                 categories=("write", "install_project", "execute"), group="dev",
                 summary=lambda a: f"Build website '{a.get('name')}' ({a.get('template', 'vite-site')})"))
        reg(Tool("http_check", "Fetch a URL and check its HTTP status / content.",
                 {"type": "object", "properties": {"url": {"type": "string"}, "expect_status": {"type": "integer"},
                                                   "contains": {"type": "string"}}, "required": ["url"]},
                 lambda a, c: {k: v for k, v in self.http_check(a["url"], a.get("expect_status", 200), a.get("contains")).items()
                               if k != "_body"}, assess=http_assess, group="dev"))
