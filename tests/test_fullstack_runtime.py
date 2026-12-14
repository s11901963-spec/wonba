"""The WONBA full-stack runtime on Node, for real: a shop app (pages, API, SQLite, accounts, roles) is written to a folder,
started with `node server.js` on a free port, used over HTTP like a browser would, stopped, started again (the data is
still there), and its own end-to-end check is run. Also: the runtime copies in the site and in the engine are the same."""
import json, shutil, tempfile, unittest
from pathlib import Path

from wonba.dev import fullstack as fs

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "tests" / "fixtures" / "fullstack_shop"


def shop_files() -> dict:
    return {str(p.relative_to(SHOP)).replace("\\", "/"): p.read_text(encoding="utf-8") for p in SHOP.rglob("*") if p.is_file()}


class RuntimeCopiesTests(unittest.TestCase):
    def test_site_and_engine_use_the_same_runtime(self):
        for name in ("wonba-runtime.js", "node-server.js", "wonba-api.js", "README.md"):
            self.assertEqual((ROOT / "site" / "assets" / "runtime" / name).read_text(encoding="utf-8"),
                             (ROOT / "wonba" / "dev" / "runtime" / name).read_text(encoding="utf-8"), name)

    def test_export_adds_what_it_needs_to_run(self):
        out = fs.export_files(shop_files(), "Perfume Shop")
        for need in ("server.js", "server/wonba-runtime.js", "wonba-api.js", "package.json", "README.md", "server/api.js"):
            self.assertIn(need, out)
        self.assertEqual(json.loads(out["package.json"])["name"], "perfume-shop")
        self.assertTrue(fs.is_fullstack(out))
        self.assertFalse(fs.is_fullstack({"index.html": "<p>hi</p>"}))


@unittest.skipIf(fs.node_exe() is None, "Node.js 22.5+ is not installed")
class ShopOnNodeTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="wonba-fullstack-"))
        fs.write_project(shop_files(), self.dir, "shop")
        self.app = fs.start(self.dir)

    def tearDown(self):
        self.app.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_a_whole_shop_works_end_to_end_and_keeps_its_data(self):
        base = self.app.url
        st, products = fs.call(base, "GET", "/api/products")
        self.assertEqual(st, 200)
        self.assertEqual([p["name"] for p in products], ["عطر عود (عينة)", "بخور (عينة)"])     # the seed ran once
        # the first account is the admin; passwords are stored as PBKDF2 hashes
        st, admin = fs.call(base, "POST", "/api/auth/register", {"email": "Owner@Shop.test", "password": "owner-pass-1", "name": "Owner"})
        self.assertEqual((st, admin["user"]["role"], admin["user"]["email"]), (201, "admin", "owner@shop.test"))
        st, cust = fs.call(base, "POST", "/api/auth/register", {"email": "sara@shop.test", "password": "sara-pass-1"})
        self.assertEqual((st, cust["user"]["role"]), (201, "customer"))
        self.assertEqual(fs.call(base, "POST", "/api/auth/register", {"email": "sara@shop.test", "password": "another-1"})[0], 409)
        self.assertEqual(fs.call(base, "POST", "/api/auth/register", {"email": "bad", "password": "short"})[0], 400)
        # roles: a customer cannot add products, the admin can; input is validated
        new = {"name": "مسك (عينة)", "category": "عطور", "price": 80, "stock": 2}
        self.assertEqual(fs.call(base, "POST", "/api/admin/products", new, cust["token"])[0], 403)
        self.assertEqual(fs.call(base, "POST", "/api/admin/products", new)[0], 401)
        st, bad = fs.call(base, "POST", "/api/admin/products", {"name": "", "price": -1}, admin["token"])
        self.assertEqual(st, 400)
        self.assertIn("price", bad["details"])
        st, made = fs.call(base, "POST", "/api/admin/products", new, admin["token"])
        self.assertEqual((st, made["stock"]), (201, 2))
        # search and filters reach the database
        st, found = fs.call(base, "GET", "/api/products?q=%D9%85%D8%B3%D9%83")
        self.assertEqual([p["id"] for p in found], [made["id"]])
        # an order checks stock in one transaction and takes it away
        self.assertEqual(fs.call(base, "POST", "/api/orders", {"items": [{"product_id": made["id"], "qty": 1}]})[0], 401)
        st, order = fs.call(base, "POST", "/api/orders", {"items": [{"product_id": made["id"], "qty": 2}]}, cust["token"])
        self.assertEqual((st, order["total"], order["status"]), (201, 160, "pending payment"))
        st, again = fs.call(base, "POST", "/api/orders", {"items": [{"product_id": made["id"], "qty": 1}]}, cust["token"])
        self.assertEqual(st, 409)
        self.assertEqual(fs.call(base, "GET", f"/api/products/{made['id']}")[1]["stock"], 0)
        st, mine = fs.call(base, "GET", "/api/orders", token=cust["token"])
        self.assertEqual([o["id"] for o in mine], [order["id"]])
        st, all_orders = fs.call(base, "GET", "/api/admin/orders", token=admin["token"])
        self.assertEqual(all_orders[0]["email"], "sara@shop.test")
        # errors: unknown route, wrong method, a crash inside a handler (logged with its stack, not shown to the client)
        self.assertEqual(fs.call(base, "GET", "/api/nothing")[0], 404)
        self.assertEqual(fs.call(base, "DELETE", "/api/products")[0], 405)
        st, boom = fs.call(base, "GET", "/api/boom")
        self.assertEqual((st, boom["error"]), (500, "Internal server error"))
        self.assertTrue(any("a bug on purpose" in line for line in self.app.log), self.app.log[-5:])
        # pages and the client helper are served; the server's own files are not
        st, page = fs.call(base, "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("متجر العطور", page)
        self.assertEqual(fs.call(base, "GET", "/wonba-api.js")[0], 200)
        for private in ("/server/api.js", "/server.js", "/data/app.db", "/package.json", "/%2e%2e/server.js", "/.env"):
            self.assertEqual(fs.call(base, "GET", private)[0], 404, private)
        # signing out ends the session
        self.assertEqual(fs.call(base, "POST", "/api/auth/logout", {}, cust["token"])[0], 200)
        self.assertEqual(fs.call(base, "GET", "/api/orders", token=cust["token"])[0], 401)
        # stop and start again: accounts, products and orders are still there; the seed did not run twice
        self.app.stop()
        self.app = fs.start(self.dir)
        base = self.app.url
        st, back = fs.call(base, "POST", "/api/auth/login", {"email": "sara@shop.test", "password": "sara-pass-1"})
        self.assertEqual(st, 200)
        self.assertEqual(len(fs.call(base, "GET", "/api/orders", token=back["token"])[1]), 1)
        self.assertEqual(len(fs.call(base, "GET", "/api/products")[1]), 3)
        # the end-to-end check the engine runs after every build
        report = fs.api_check(base, shop_files())
        self.assertFalse(report["ok"])                                    # it finds the route that crashes
        self.assertEqual([p for p in report["problems"] if "boom" not in p], [])
        self.assertTrue(any("GET /api/boom" in p and "500" in p for p in report["problems"]))


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(fs.node_exe() is None, "Node.js 22.5+ is not installed")
class ServerCodeShapesTests(unittest.TestCase):
    def test_a_server_file_that_defines_its_own_api_still_starts(self):
        # a live build wrote `const api = (routes) => { module.exports = routes; }` at the top of server/api.js: the server
        # did not start (Identifier 'api' has already been declared) until a fix by the model; now it runs as written
        for code in ('const api = (routes) => { module.exports = routes; };\napi({ "GET /api/ping": async () => ({ pong: 1 }) });',
                     '"use strict";\napi({ "GET /api/ping": async () => pong() });\nfunction pong() { return { pong: 1 }; }'):
            d = Path(tempfile.mkdtemp(prefix="wonba-shape-"))
            fs.write_project({"index.html": "<!doctype html><title>x</title><p>x</p>", "server/api.js": code}, d, "shape")
            app = fs.start(d)
            try:
                status, body = fs.call(app.url, "GET", "/api/ping")
                self.assertEqual((status, body), (200, {"pong": 1}), app.log[-5:])
            finally:
                app.stop()
                shutil.rmtree(d, ignore_errors=True)
