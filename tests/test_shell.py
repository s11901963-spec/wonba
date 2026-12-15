"""One WONBA (site/app.html + assets/shell.js): every part of the site in one app, in a real Chrome. Five groups on a rail
(a bar at the bottom of a phone), their parts as tabs, the studio and the other pages inside as parts without their own
header, links between parts, old addresses that move into the app, and an address that opens the same part again."""
import functools, http.server, re, shutil, threading, unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a, **k):
        pass


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class ShellTests(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/"

    def tearDown(self):
        self.srv.shutdown()

    def browser(self, pw, **kw):
        b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        ctx = b.new_context(**kw)
        ctx.route(re.compile(r"https://(fonts\.(googleapis|gstatic)\.com|cdn\.jsdelivr\.net|api\.github\.com)/.*"), lambda r: r.abort())
        ctx.route(re.compile(r"http://127\.0\.0\.1:8787/.*"), lambda r: r.abort())
        return b, ctx

    def test_every_part_in_one_app(self):
        with sync_playwright() as pw:
            b, ctx = self.browser(pw, viewport={"width": 1366, "height": 820})
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.base + "app.html", wait_until="domcontentloaded")
            pg.wait_for_selector(".rail .row")
            self.assertEqual([x.strip() for x in pg.locator(".rail .sec-name").all_inner_texts()], ["المحادثة", "البناء", "التحكم", "العقل", "حسابي"])
            self.assertTrue(pg.url.endswith("#chat/chat"))
            self.assertEqual(pg.locator(".rail .row").count(), 19)  # +1: "الوكلاء المخصصة" (custom agents) added under "العقل"
            self.assertEqual(pg.locator(".rail .row.on").inner_text().strip(), "المحادثة")
            self.assertEqual(pg.locator(".rail .row.on svg.wi").count(), 1)                 # line icons, no emoji
            self.assertTrue(pg.locator("#chat").is_visible())
            self.assertFalse(pg.locator("#menuBtn").is_visible())                       # the old menu is gone: everything is on the rail
            rail = pg.locator(".rail").bounding_box()
            self.assertGreaterEqual(rail["x"] + rail["width"], 1360)                     # right-to-left: the side bar is on the right
            self.assertLessEqual(rail["width"], 280)

            # building: the studio is a part, without the site's header, and it works there
            pg.click(".rail .row[data-p='build/studio']")
            pg.wait_for_function("() => location.hash === '#build/studio'")
            studio = pg.frame_locator("#studio iframe")
            studio.locator("#starters button").first.wait_for(timeout=15000)
            self.assertEqual(studio.locator("header.site").count(), 0)
            self.assertEqual(studio.locator(".topbar").count(), 0)
            self.assertIn("الاستوديو", pg.title())
            # a link inside the studio to another part opens that part of the app
            studio.locator("a[href='evolution.html']").click()
            pg.wait_for_function("() => location.hash === '#mind/evo'", timeout=10000)
            pg.frame_locator("#evo iframe").locator("#kScore").wait_for(timeout=10000)
            self.assertEqual(pg.locator(".rail .row.on").inner_text().strip(), "سجل التطور")

            # every part of every group opens
            for g, parts in (("chat", ["chat", "chats", "tpls"]), ("build", ["studio", "files", "prev"]), ("control", ["screen", "browser", "term"]),
                             ("mind", ["models", "skills", "evo", "mind", "log"]), ("me", ["acct", "dl", "settings"])):
                for i, part in enumerate(parts):
                    pg.click(f".rail .row[data-p='{g}/{part}']")
                    pg.wait_for_function(f"() => location.hash === '#{g}/{part}'")
                    self.assertTrue(pg.locator(f"main > section#{part}").is_visible(), part)
            # the account part: signed out it is the sign-in form, and its link to sign up stays in the part
            pg.click(".rail .row[data-p='me/acct']")
            acct = pg.frame_locator("#acct iframe")
            acct.locator("form[data-auth=login]").wait_for(timeout=10000)
            acct.locator("a[href='signup.html']").click()
            acct.locator("form[data-auth=signup]").wait_for(timeout=10000)
            # settings hold the buttons of the old menu
            pg.click(".rail .row[data-p='me/settings']")
            self.assertGreaterEqual(pg.locator("#shSet button").count(), 3)
            # the browser part offers the real extension file
            pg.click(".rail .row[data-p='control/browser']")
            self.assertTrue((SITE / pg.locator("#browser a[download]").get_attribute("href")).is_file())

            # the address opens the same part again, and the app remembers the last part
            pg.goto(self.base + "app.html#mind/skills", wait_until="domcontentloaded")
            pg.wait_for_function("() => document.querySelector('#skills').classList.contains('sel')")
            pg.goto(self.base + "app.html", wait_until="domcontentloaded")
            pg.wait_for_function("() => location.hash === '#mind/skills'")
            self.assertEqual(errors, [])
            b.close()

    def test_a_site_from_the_conversation_continues_in_the_studio(self):
        with sync_playwright() as pw:
            b, ctx = self.browser(pw, viewport={"width": 1366, "height": 820})
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.base + "app.html#chat/chat", wait_until="domcontentloaded")
            pg.wait_for_selector(".rail .row")
            # an html block as the conversation shows it, with its buttons
            html = '<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>مخبز</title></head><body><h1>مخبز الحي</h1></body></html>'
            pg.evaluate("""(html) => { const d = document.createElement('div'); d.className = 'md-code'; d.dataset.lang = 'html';
              d.innerHTML = '<div class="md-bar"><span>html</span><span class="md-acts"><button type="button" class="md-studio">كمّله في الاستوديو</button></span></div><pre><code></code></pre>';
              d.querySelector('code').textContent = html; document.querySelector('#msgs').append(d); }""", html)
            pg.locator(".md-studio").first.click()
            pg.wait_for_function("() => location.hash === '#build/studio'")
            pg.wait_for_function("() => { const f = document.querySelector('#studio iframe'); try { return !!(f && f.contentWindow.WONBA_STUDIO); } catch (e) { return false; } }", timeout=15000)
            studio = [f for f in pg.frames if "build.html" in f.url][0]
            studio.wait_for_function("() => window.WONBA_STUDIO && WONBA_STUDIO.project.files['index.html'] && WONBA_STUDIO.project.files['index.html'].includes('مخبز الحي')", timeout=15000)
            self.assertEqual(studio.evaluate("() => WONBA_STUDIO.project.versions[0].label"), "من المحادثة")
            pg.frame_locator("#studio iframe").frame_locator("#preview").locator("h1").filter(has_text="مخبز الحي").wait_for(timeout=10000)
            # the suggestion "make a website" goes to the studio with the request in its box
            pg.click(".rail .row[data-p='chat/chat']")
            calls = []
            ctx.route("http://127.0.0.1:8787/api/chat", lambda r: (calls.append(r.request.post_data), r.abort()))
            pg.locator('#quick button[data-qk="q1p"]').click()
            pg.wait_for_function("() => location.hash === '#build/studio'")
            pg.wait_for_function("() => document.querySelector('#studio iframe').src.includes('go=1')")
            self.assertEqual(errors, [])
            b.close()

    def test_old_addresses_move_into_the_app(self):
        with sync_playwright() as pw:
            b, ctx = self.browser(pw, viewport={"width": 1200, "height": 800})
            pg = ctx.new_page()
            for page, route in (("build.html", "build/studio"), ("evolution.html", "mind/evo"), ("download.html", "me/dl"),
                                ("login.html?next=app.html", "me/acct"), ("signup.html", "me/signup"), ("account.html", "me/acct")):
                pg.goto(self.base + page, wait_until="domcontentloaded")
                pg.wait_for_function(f"() => location.pathname.endsWith('/app.html') && location.hash === '#{route}'", timeout=10000)
            # a build request in the old address reaches the studio's box
            pg.goto(self.base + "build.html?q=" + "موقع مقهى", wait_until="domcontentloaded")
            pg.wait_for_function("() => location.hash === '#build/studio'", timeout=10000)
            pg.frame_locator("#studio iframe").locator("#prompt").wait_for(timeout=10000)
            self.assertEqual(pg.frame_locator("#studio iframe").locator("#prompt").input_value(), "موقع مقهى")
            # on its own when asked (tools and tests)
            pg.goto(self.base + "build.html?solo=1", wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            self.assertTrue(pg.url.endswith("build.html?solo=1"))
            # the front page leads into the app
            pg.goto(self.base + "index.html", wait_until="domcontentloaded")
            hrefs = pg.eval_on_selector_all("header.site a", "as => as.map(a => a.getAttribute('href'))")
            self.assertIn("app.html#build/studio", hrefs)
            self.assertIn("app.html#me/dl", hrefs)
            self.assertFalse(any(h in hrefs for h in ("build.html", "download.html", "evolution.html")))
            b.close()

    def test_a_phone_has_the_groups_at_the_bottom(self):
        with sync_playwright() as pw:
            b, ctx = self.browser(pw, viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True)
            pg = ctx.new_page()
            pg.goto(self.base + "app.html#build/studio", wait_until="domcontentloaded")
            pg.wait_for_selector(".rail .bar button")
            box = pg.locator(".rail .bar").bounding_box()
            self.assertGreater(box["y"], 700)
            self.assertEqual(pg.locator(".rail .bar button").count(), 5)
            self.assertEqual(pg.locator(".parts button").count(), 3)                    # the parts of the group as tabs
            self.assertLessEqual(box["width"], 390)
            head = pg.locator("header").bounding_box()
            self.assertLess(head["height"], 80)                                         # one line: the buttons fit a phone
            self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)
            pg.frame_locator("#studio iframe").locator("#prompt").wait_for(timeout=15000)
            b.close()


if __name__ == "__main__":
    unittest.main()
