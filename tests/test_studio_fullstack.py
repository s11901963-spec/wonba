"""A full-stack app in WONBA Studio, in a real Chrome. The model (a stand-in here) writes a shop with pages, an API and a
database; the studio starts the app's server inside the browser (sandboxed, SQLite in WebAssembly), its own check runs
the API end to end and finds a route that crashes and a call to a route that does not exist, asks for the fix by itself,
and then the shop works in the preview: an account, an order, the server's view of its tables and log, the data kept
after the studio is reloaded, a full-size tab that reaches the same server, a ZIP that runs with Node, and a publish
dialog that does not pretend a static link can run a server."""
import functools, http.server, io, json, re, shutil, tempfile, threading, unittest, zipfile
from pathlib import Path

from wonba.dev import fullstack as fs

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
SHOP = ROOT / "tests" / "fixtures" / "fullstack_shop"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None


def shop() -> dict:
    files = {str(p.relative_to(SHOP)).replace("\\", "/"): p.read_text(encoding="utf-8") for p in SHOP.rglob("*") if p.is_file()}
    # the page also asks for a route the server does not have: the check must say so
    files["app.js"] += '\nasync function categories() { try { return await api.get("/api/categories"); } catch (e) { return []; } }\n'
    return files


BUILD = "NAME: perfume-shop\nPLAN:\n- متجر بخادم وقاعدة بيانات\n" + "".join(
    f"=== FILE: {p} ===\n{c.rstrip()}\n=== END ===\n" for p, c in shop().items()) + "SUMMARY: بنيت المتجر بخادمه."
FIX = """PLAN:
- إصلاح مسار الخادم وإضافة الفئات
=== EDIT: server/api.js ===
<<<<<<< SEARCH
  "GET /api/boom": async () => { throw new Error("a bug on purpose"); },
=======
  "GET /api/categories": async ({ db }) => (await db.all("SELECT DISTINCT category FROM products ORDER BY category")).map((r) => r.category),
>>>>>>> REPLACE
=== END ===
SUMMARY: أصلحت الخادم."""


def completion(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "model": "wonba-strong"}


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class StudioFullStackTests(unittest.TestCase):
    def setUp(self):
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
        h.log_message = lambda *a, **k: None
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/build.html?solo=1"
        self.calls = []

    def tearDown(self):
        self.srv.shutdown()

    def answer(self, route):
        body = json.loads(route.request.post_data or "{}")
        self.calls.append(body)
        text = FIX if "PROBLEMS:" in body["messages"][-1]["content"] else BUILD
        route.fulfill(status=200, content_type="application/json", body=json.dumps(completion(text)), headers={"access-control-allow-origin": "*"})

    def test_a_shop_with_its_server_is_built_checked_fixed_used_and_exported(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", self.answer)
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            pg.fill("#prompt", "متجر عطور بحسابات وطلبات ولوحة مدير")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => [...document.querySelectorAll('.msg.sys')].some(n => n.textContent.includes('أصلحت الملاحظات'))", timeout=90000)

            # the builder's rules explain full-stack apps; the check found the crash and the missing route by running them
            self.assertIn("FULL-STACK APPS", self.calls[0]["messages"][0]["content"])
            problems = next(c for c in self.calls if "PROBLEMS:" in c["messages"][-1]["content"])["messages"][-1]["content"]
            self.assertIn("Server error 500 on GET /api/boom", problems)
            self.assertIn("a bug on purpose", problems)
            self.assertRegex(problems, r"server/api\.js:\d+:\d+")                     # the line in the app's own file
            self.assertIn("app.js calls GET /api/categories, but the server has no such route", problems)
            self.assertEqual(pg.locator("#health").inner_text().strip(), "✓ الفحص سليم")
            pg.wait_for_function("() => document.querySelector('#srvPill').textContent.includes('يعمل')", timeout=20000)

            # the shop in the preview: products from the database, the first account is the admin, an order is saved
            fr = pg.frame_locator("#preview")
            fr.locator("#list li[data-id]").first.wait_for(timeout=15000)
            self.assertEqual(fr.locator("#list li[data-id]").count(), 2)
            fr.locator("#email").fill("owner@shop.test")
            fr.locator("#pass").fill("owner-pass-1")
            fr.locator("#reg").click()
            fr.locator("#who").filter(has_text="مدير").wait_for(timeout=15000)
            fr.locator("#buy").click()
            fr.locator("#msg").filter(has_text="تم الطلب رقم 1").wait_for(timeout=15000)
            fr.locator("#orders li").filter(has_text="طلب 1").wait_for(timeout=15000)
            fr.locator("#list li").filter(has_text="متوفر 9").wait_for(timeout=15000)
            pg.wait_for_function("() => WONBA_STUDIO.project.db && WONBA_STUDIO.project.db.length > 1000", timeout=10000)

            # the server's view: its routes, its tables and rows (secrets hidden), its log
            pg.click("#srvTab")
            pg.wait_for_selector("#srvTables button:has-text('orders (1)')", timeout=10000)
            self.assertIn("users (1)", pg.inner_text("#srvTables"))                     # the check's own account was on a copy
            self.assertIn("/api/categories", pg.inner_text("#srvRoutes"))
            pg.click("#srvTables button:has-text('users (1)')")
            pg.wait_for_selector("#srvRows table")
            self.assertIn("owner@shop.test", pg.inner_text("#srvRows"))
            self.assertIn("••••", pg.inner_text("#srvRows"))
            self.assertNotIn("pbkdf2$", pg.inner_text("#srvRows"))
            pg.fill("#srvSql", "SELECT id, total, status FROM orders")
            pg.click("#srvRun")
            pg.wait_for_selector("#srvRows td:has-text('pending payment')", timeout=5000)
            pg.fill("#srvSql", "DELETE FROM orders")
            pg.click("#srvRun")
            pg.wait_for_selector("#srvRows .err", timeout=5000)                           # the data view only reads
            self.assertIn("POST /api/orders → 201", pg.inner_text("#srvLog"))
            shot = Path(tempfile.gettempdir()) / "wonba-studio-server.png"
            pg.screenshot(path=str(shot))

            # a full-size tab reaches the same server and the same data
            pg.click("[data-view=prev]")
            with ctx.expect_page() as tab_info:
                pg.click("#openTab")
            tab = tab_info.value
            tab.frame_locator("#f").locator("#list li").filter(has_text="متوفر 9").wait_for(timeout=15000)
            tab.close()

            # ZIP: the app with everything it needs to run with Node
            with pg.expect_download() as dl:
                pg.click("#zip")
            z = zipfile.ZipFile(io.BytesIO(Path(dl.value.path()).read_bytes()))
            names = set(z.namelist())
            for need in ("server.js", "server/wonba-runtime.js", "wonba-api.js", "package.json", "README.md", "server/api.js", "server/schema.sql", "index.html"):
                self.assertIn(need, names)
            exported = {n: z.read(n).decode("utf-8") for n in names}
            self.assertNotIn("/api/boom", exported["server/api.js"])

            # publishing says what a static link can and cannot run
            pg.click("#pubBtn")
            self.assertTrue(pg.locator("#pubFull").is_visible())
            self.assertTrue(pg.locator("#pubWonba").is_disabled())
            pg.keyboard.press("Escape")

            # the studio is reloaded: the project and its data come back, the account signs in, the order is there
            pg.wait_for_timeout(800)
            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_function("() => WONBA_STUDIO.project.name === 'perfume-shop'", timeout=10000)
            fr = pg.frame_locator("#preview")
            fr.locator("#list li").filter(has_text="متوفر 9").wait_for(timeout=20000)
            fr.locator("#email").fill("owner@shop.test")
            fr.locator("#pass").fill("owner-pass-1")
            fr.locator("#login").click()
            fr.locator("#orders li").filter(has_text="طلب 1").wait_for(timeout=15000)
            self.assertEqual(errors, [])
            b.close()

        # the exported ZIP runs on a real Node server with the same API
        if fs.node_exe():
            d = Path(tempfile.mkdtemp(prefix="wonba-zip-"))
            try:
                for n, c in exported.items():
                    (d / n).parent.mkdir(parents=True, exist_ok=True)
                    (d / n).write_text(c, encoding="utf-8")
                app = fs.start(d)
                try:
                    report = fs.api_check(app.url, exported)
                    self.assertTrue(report["ok"], report["problems"])
                    self.assertEqual(fs.call(app.url, "GET", "/api/categories")[1], ["بخور", "عطور"])
                finally:
                    app.stop()
            finally:
                shutil.rmtree(d, ignore_errors=True)

    def test_a_handler_that_never_ends_is_stopped_and_the_server_comes_back(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            pg = b.new_page()
            pg.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            out = pg.evaluate("""async () => {
              const files = { "server/api.js": 'api({ "GET /api/loop": async () => { while (true) {} }, "POST /api/notes": async ({ db, body }) => { await db.run("INSERT INTO notes (t) VALUES (?)", [String(body.t)]); return db.all("SELECT t FROM notes"); }, "GET /api/notes": async ({ db }) => db.all("SELECT t FROM notes") });',
                              "server/schema.sql": "CREATE TABLE notes (t TEXT NOT NULL);" };
              const srv = WonbaServer.create({ files, timeout: 1500 });
              await srv.start(); await srv.ready();
              const call = (method, url, body) => srv.request({ method, url, headers: { "content-type": "application/json" }, body: body ? JSON.stringify(body) : "" });
              const a = await call("POST", "/api/notes", { t: "first" });
              const loop = await call("GET", "/api/loop");
              const after = await call("GET", "/api/notes");
              const env = await call("GET", "/api/health");
              const logs = srv.logs.filter((x) => x.status === 504).map((x) => x.error);
              srv.stop();
              return { a: a.status, loop: loop.status, after: after.body, health: env.status, logs };
            }""")
            self.assertEqual(out["a"], 200)
            self.assertEqual(out["loop"], 504)
            self.assertEqual(json.loads(out["after"]), [{"t": "first"}])                 # restarted from its saved data
            self.assertEqual(out["health"], 200)
            self.assertIn("endless loop", out["logs"][0])
            b.close()


if __name__ == "__main__":
    unittest.main()
