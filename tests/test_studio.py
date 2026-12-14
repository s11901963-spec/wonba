"""WONBA Studio (site/build.html) in a real Chrome, with the WONBA server replaced by a stand-in that answers like a model:
a first build that has a real script error on a click and a page wider than a phone, the studio's own check finding both
and asking for a fix by itself, versions, undo, choosing an element, links between pages, storage in the sandbox, the
code editor, and the project coming back after a reload."""
import functools, http.server, json, os, re, shutil, threading, unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None

INDEX = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>سنا</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<h1 id="title">مقهى سنا</h1>
<nav><a id="toAbout" href="about.html">من نحن</a></nav>
<div class="wide">قائمة المشروبات</div>
<button id="add">أضف</button>
<p id="count">0</p>
<script src="script.js" defer></script>
</body>
</html>"""
ABOUT = """<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>من نحن</title>
<link rel="stylesheet" href="style.css"></head><body><h1>من نحن</h1><p>مقهى صغير في الحي.</p><a href="index.html">الرئيسية</a></body></html>"""
BUILD = f"""NAME: cafe-sana
PLAN:
- واجهة رئيسية وقائمة
- صفحة من نحن
=== FILE: index.html ===
{INDEX}
=== END ===
=== FILE: style.css ===
body{{font-family:sans-serif}}
.wide{{width:900px;background:#eee}}
=== END ===
=== FILE: script.js ===
let n = Number(localStorage.getItem('n') || 0);
document.getElementById('count').textContent = n;
document.getElementById('add').addEventListener('click', () => {{ n++; localStorage.setItem('n', n); document.getElementById('count').textContent = n; document.getElementById('missing').textContent = 'x'; }});
=== END ===
=== FILE: about.html ===
{ABOUT}
=== END ===
SUMMARY: بنيت موقع المقهى بصفحتين."""
FIX = """PLAN:
- إصلاح خطأ الزر وعرض الجوال
=== EDIT: style.css ===
<<<<<<< SEARCH
.wide{width:900px;background:#eee}
=======
.wide{max-width:100%;background:#eee}
>>>>>>> REPLACE
=== END ===
=== EDIT: script.js ===
<<<<<<< SEARCH
document.getElementById('missing').textContent = 'x';
=======
const m = document.getElementById('missing'); if (m) m.textContent = 'x';
>>>>>>> REPLACE
=== END ===
SUMMARY: أصلحت خطأ الزر والعرض على الجوال."""
PICK = """PLAN:
- تلوين العنوان
=== EDIT: style.css ===
<<<<<<< SEARCH
body{font-family:sans-serif}
=======
body{font-family:sans-serif}
#title{color:green}
>>>>>>> REPLACE
=== END ===
SUMMARY: لوّنت العنوان بالأخضر."""


def completion(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "model": "wonba-strong"}


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class StudioTests(unittest.TestCase):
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
        last = body["messages"][-1]["content"]
        text = FIX if "PROBLEMS:" in last else PICK if "THE USER SELECTED THIS ELEMENT" in last else BUILD
        route.fulfill(status=200, content_type="application/json", body=json.dumps(completion(text)),
                      headers={"access-control-allow-origin": "*"})

    def test_build_check_fix_versions_pick_and_reload(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1400, "height": 900})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", self.answer)
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            self.assertGreaterEqual(pg.locator("#starters button").count(), 6)

            pg.fill("#prompt", "موقع لمقهى اسمه سنا")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => [...document.querySelectorAll('.msg.sys')].some(n => n.textContent.includes('أصلحت الملاحظات'))", timeout=60000)

            # the first request: the builder's rules, a build request and a level, never a model name
            first = self.calls[0]
            self.assertEqual(first["model"], "wonba-strong")
            self.assertIs(first["search"], False)
            self.assertIn("=== FILE:", first["messages"][0]["content"])
            self.assertIn("BUILD REQUEST:", first["messages"][-1]["content"])
            # the studio's own check found the click error and the phone width, and asked for the fix by itself
            fix = next(c for c in self.calls if "PROBLEMS:" in c["messages"][-1]["content"])
            problems = fix["messages"][-1]["content"]
            self.assertIn("when clicking", problems)
            self.assertIn("missing", problems)
            self.assertIn("wider than", problems)
            self.assertIn("=== FILE: script.js ===", problems)       # the current files go with it
            p = pg.evaluate("() => WONBA_STUDIO.project")
            self.assertEqual(p["name"], "cafe-sana")
            self.assertEqual(len(p["versions"]), 2)
            self.assertIn("max-width:100%", p["files"]["style.css"])
            self.assertIn("if (m) m.textContent", p["files"]["script.js"])
            self.assertEqual(pg.locator("#health").inner_text().strip(), "مفحوص · سليم")
            # the only error so far is the built site's own click bug (inside the check's frame), which is now fixed
            self.assertEqual(set(errors), {"Cannot set properties of null (setting 'textContent')"})
            errors.clear()

            # the preview runs: storage works inside the sandbox, a click counts
            fr = pg.frame_locator("#preview")
            fr.locator("#add").click()
            fr.locator("#count").filter(has_text="1").wait_for(timeout=5000)
            # a link to the project's own page opens that page in the preview
            fr.locator("#toAbout").click()
            pg.wait_for_function("() => document.querySelector('#pageName').textContent === 'about.html'", timeout=5000)
            fr.locator("h1").filter(has_text="من نحن").wait_for(timeout=5000)
            fr.locator("a").click()
            pg.wait_for_function("() => document.querySelector('#pageName').textContent === 'index.html'", timeout=5000)

            # choosing an element: the next request carries it
            pg.click("#pickBtn")
            pg.wait_for_timeout(300)
            fr.locator("#title").click()
            pg.wait_for_selector("#pickChip:not([hidden])", timeout=5000)
            pg.fill("#prompt", "خلّه أخضر")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length === 3", timeout=30000)
            pick = next(c for c in self.calls if "THE USER SELECTED THIS ELEMENT" in c["messages"][-1]["content"])
            self.assertIn("#title", pick["messages"][-1]["content"])
            self.assertIn("#title{color:green}", pg.evaluate("() => WONBA_STUDIO.project.files['style.css']"))

            # undo and redo move between versions
            pg.wait_for_function("() => !document.querySelector('#undo').disabled", timeout=30000)
            pg.click("#undo")
            self.assertNotIn("#title{color:green}", pg.evaluate("() => WONBA_STUDIO.project.files['style.css']"))
            pg.click("#redo")
            self.assertIn("#title{color:green}", pg.evaluate("() => WONBA_STUDIO.project.files['style.css']"))

            # the code editor saves a manual change as a version
            pg.click("[data-view=code]")
            pg.click("#tree li:has-text('style.css')")
            pg.locator("#code").press("End")
            pg.locator("#code").type("\nh1{letter-spacing:1px}")
            pg.click("#saveCode")
            self.assertIn("letter-spacing", pg.evaluate("() => WONBA_STUDIO.project.files['style.css']"))
            self.assertEqual(pg.evaluate("() => WONBA_STUDIO.project.versions.length"), 4)

            # versions list and a reload: the project is still there
            pg.click("[data-view=vers]")
            self.assertEqual(pg.locator("#vers li").count(), 4)
            pg.wait_for_timeout(800)
            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length === 4", timeout=10000)
            self.assertEqual(pg.input_value("#pname"), "cafe-sana")
            self.assertEqual(errors, [])
            b.close()

    def test_publish_whole_site_keeps_its_address(self):
        pubs = []

        def pages(route):
            body = json.loads(route.request.post_data or "{}")
            pubs.append(body)
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"id": "abcdefghjk", "url": "http://127.0.0.1:8787/p/abcdefghjk/"}))
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", self.answer)
            ctx.route("http://127.0.0.1:8787/api/pages", pages)
            pg = ctx.new_page()
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            pg.fill("#prompt", "موقع")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length === 2 && !document.querySelector('#go').disabled", timeout=60000)
            pg.click("#pubBtn")
            pg.click("#pubWonba")
            pg.wait_for_selector("#pubOut a", timeout=10000)
            pg.click("#pubWonba")
            pg.wait_for_function("() => document.querySelector('#pubOut').textContent.includes('منشور')", timeout=10000)
            b.close()
        self.assertEqual(len(pubs), 2)
        self.assertEqual(sorted(pubs[0]["files"]), ["about.html", "index.html", "script.js", "style.css"])
        self.assertIn("<style", pubs[0]["html"])                       # a one-page copy for older servers
        self.assertNotIn("__WONBA_CFG", pubs[0]["html"])               # never the studio's probe
        self.assertNotIn("id", pubs[0])
        self.assertEqual(pubs[1]["id"], "abcdefghjk")                   # publishing again keeps the same address

    def test_changes_read_only_the_files_they_need(self):
        pad = "/* " + "x" * 26000 + " */"
        big = BUILD.replace("body{font-family:sans-serif}", "body{font-family:sans-serif}\n" + pad)
        asked = []

        def answer(route):
            body = json.loads(route.request.post_data or "{}")
            last = body["messages"][-1]["content"]
            asked.append(last)
            if "BUILD REQUEST" in last:
                text = big
            elif "PROBLEMS:" in last:
                text = FIX
            elif "OUTLINE ONLY: about.html" in last and "الصفحة الثانية" in last:
                text = "NEED: about.html"
            elif "الصفحة الثانية" in last:
                text = "PLAN:\n- x\n=== EDIT: about.html ===\n<<<<<<< SEARCH\n<p>مقهى صغير في الحي.</p>\n=======\n<p>مقهى صغير في حي النخيل.</p>\n>>>>>>> REPLACE\n=== END ===\nSUMMARY: عدلت."
            else:
                text = PICK
            route.fulfill(status=200, content_type="application/json", body=json.dumps(completion(text)))
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", answer)
            pg = ctx.new_page()
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            pg.fill("#prompt", "موقع")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length === 2 && !document.querySelector('#go').disabled", timeout=60000)
            # the fix after the first build read what its problems needed: the script (a click error) in full, the other page as an outline
            fix = next(a for a in asked if "PROBLEMS:" in a)
            self.assertIn("=== FILE: script.js ===", fix)
            self.assertIn("=== OUTLINE ONLY: about.html ===", fix)
            self.assertEqual(pg.evaluate("() => WONBA_STUDIO.fixFocus([{ en: 'Server error 500 on GET /api/x' }])"), ["index.html"])   # styles only for layout
            self.assertEqual(pg.evaluate("() => WONBA_STUDIO.fixFocus([{ en: 'about.html is wider than a 390px phone screen' }])"), ["about.html", "style.css"])
            focus = pg.evaluate("""() => [WONBA_STUDIO.focusFiles('خلّ لون الأزرار أخضر'), WONBA_STUDIO.focusFiles('خلّ السلة تحفظ المنتجات في المتصفح'),
                                         WONBA_STUDIO.focusFiles('غيّر العنوان في about.html')]""")
            self.assertEqual(focus[0], ["index.html", "style.css"])
            self.assertIn("script.js", focus[1])
            self.assertIn("about.html", focus[2])
            # a style change: the script and the other page go as an outline only
            pg.fill("#prompt", "خلّ لون العنوان أخضر")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length === 3 && !document.querySelector('#go').disabled", timeout=30000)
            last = asked[-1]
            self.assertIn("=== OUTLINE ONLY: script.js ===", last)
            self.assertNotIn("=== FILE: script.js ===", last)
            self.assertIn("=== FILE: style.css ===", last)
            # a change asked in Arabic is planned and summed up in Arabic (a live change came back with an English plan)
            self.assertIn("Write PLAN and SUMMARY in Arabic", last)
            # the model needs an outlined page: it says NEED and gets that page, the rest stays an outline
            n = len(asked)
            pg.fill("#prompt", "غيّر وصف المقهى في الصفحة الثانية")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length === 4 && !document.querySelector('#go').disabled", timeout=30000)
            self.assertEqual(len(asked) - n, 2)
            self.assertIn("=== FILE: about.html ===", asked[-1])
            self.assertIn("=== OUTLINE ONLY: script.js ===", asked[-1])
            self.assertIn("حي النخيل", pg.evaluate("() => WONBA_STUDIO.project.files['about.html']"))
            # a NEED for a file that does not exist yet (a new migration) adds nothing; a NEED for every page is everything
            more = pg.evaluate("""() => { const m = { focus: ['index.html', 'style.css'] };
                return [WONBA_STUDIO.needMore(m, 'NEED: server/migrations/001_x.sql, about.html'), WONBA_STUDIO.needMore(m, 'NEED: server/migrations/001_x.sql'),
                        WONBA_STUDIO.needMore(m, 'NEED: `about.html`, script.js')]; }""")
            self.assertEqual(more, [["index.html", "about.html", "style.css"], None, None])
            b.close()

    def test_parser_and_edits(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            pg = b.new_page()
            pg.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_function("() => !!window.WONBA_STUDIO")
            r = pg.evaluate("""() => {
              const S = WONBA_STUDIO;
              const out = {};
              // a last block without END and a summary after it; a cut file when the answer stopped at the length limit
              const a = S.parseReply("PLAN:\\n- x\\n=== FILE: a.html ===\\n<p>a</p>\\n=== FILE: b.css ===\\np{}\\nSUMMARY: done", "stop");
              out.a = [a.files.map(f => f.path + ':' + f.content), a.summary, a.cut];
              const c = S.parseReply("=== FILE: index.html ===\\n<p>half", "length");
              out.c = [c.cut, c.files.length];
              // looser markers some models write: two equals signs, no colon, a heading
              const l = S.parseReply("== FILE index.html ==\\n<p>a</p>\\n== END ==\\n### EDIT: style.css\\n<<<<<<< SEARCH\\na{}\\n=======\\nb{}\\n>>>>>>> REPLACE\\n=== END EDIT ===\\nSUMMARY: ok", "stop");
              out.l = [l.files.map(f => f.path + ':' + f.content), l.edits.map(e => e.path + ':' + e.pairs.length), l.summary];
              // fenced code instead of blocks
              const f = S.parseReply("Here:\\n```html\\n<h1>x</h1>\\n```\\n```css\\nh1{}\\n```");
              out.f = f.files.map(x => x.path);
              // an edit that only matches when indentation is ignored, and one that does not match at all
              out.e1 = S.replaceOnce("<div>\\n    <p>old</p>\\n</div>", "  <p>old</p>", "  <p>new</p>");
              out.e2 = S.replaceOnce("abc", "zzz", "y");
              // nearly the same block (one line of four changed by the model): replaced in its one place
              out.e3 = S.replaceOnce("a\\nb {\\n  color: red;\\n  margin: 0;\\n}\\nz", "b {\\n  color: blue;\\n  margin: 0;\\n}", "b {\\n  color: green;\\n}");
              // two equally close places: left alone
              out.e4 = S.replaceOnce("x\\n1\\ny\\nx\\n2\\ny", "x\\n3\\ny", "q");
              const ap = S.apply({"s.css": "a{}"}, { files: [], edits: [{ path: "s.css", pairs: [{ search: "nope", replace: "x" }] }], deletes: [], cut: [] });
              out.ap = ap.failed;
              out.paths = [S.norm("./css/../style.css"), S.norm("../etc/passwd"), S.norm("a b.html")];
              return out;
            }""")
            self.assertEqual(r["a"][0], ["a.html:<p>a</p>", "b.css:p{}"])
            self.assertEqual(r["a"][1], "done")
            self.assertEqual(r["a"][2], [])
            self.assertEqual(r["c"], [["index.html"], 1])
            self.assertEqual(r["f"], ["index.html", "style.css"])
            self.assertEqual(r["l"], [["index.html:<p>a</p>"], ["style.css:1"], "ok"])
            self.assertEqual(r["e1"], "<div>\n    <p>new</p>\n</div>")
            self.assertIsNone(r["e2"])
            self.assertEqual(r["e3"], "a\nb {\n  color: green;\n}\nz")
            self.assertIsNone(r["e4"])
            self.assertEqual(r["ap"], ["s.css"])
            self.assertEqual(r["paths"], ["style.css", None, None])
            b.close()


    def test_placeholder_pictures_are_sent_back_to_be_drawn(self):
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            pg = b.new_page()
            pg.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_function("() => !!window.WONBA_STUDIO")
            out = pg.evaluate("""() => WONBA_STUDIO.staticCheck({ "index.html": '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>x</title></head><body><div id="g"></div><script src="app.js"></script></body></html>',
              "app.js": "img.src = p.image_url || 'https://via.placeholder.com/300?text=No+Image';" })""")
            ph = [i for i in out if "placeholder service" in i["en"]]
            self.assertEqual(len(ph), 1)
            self.assertTrue(ph[0]["fix"])
            self.assertIn("app.js", ph[0]["en"])
            b.close()

    def test_pages_move_like_on_a_real_server(self):
        head = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{t}</title></head><body>'
        index = head.format(t="Home") + ('<h1>Home</h1><p id="seen"></p><button id="go">open 7</button><a id="nine" href="detail.html?id=9">nine</a>'
                 '<script>document.getElementById("seen").textContent = "seen:" + (localStorage.getItem("seen") || "none");'
                 'document.getElementById("go").onclick = () => { location.href = "/detail.html?id=7"; };</script></body></html>')
        detail = head.format(t="Detail") + ('<h1>Detail</h1><p id="id"></p><p id="origin"></p><p id="path"></p><a id="home" href="/">home</a>'
                  '<script>const id = new URLSearchParams(window.location.search).get("id"); document.getElementById("id").textContent = "id:" + id;'
                  'document.getElementById("origin").textContent = new URL("/api/x", location.href).origin;'
                  'document.getElementById("path").textContent = location.pathname; localStorage.setItem("seen", id);</script></body></html>')
        guard = head.format(t="Guard") + '<h1>Guard</h1><script>location.replace("index.html");</script></body></html>'
        build = "NAME: moves\nPLAN:\n- pages\n" + "".join(f"=== FILE: {n} ===\n{c}\n=== END ===\n" for n, c in (("index.html", index), ("detail.html", detail), ("guard.html", guard))) + "SUMMARY: done."
        asked = []

        def answer(route):
            asked.append(json.loads(route.request.post_data or "{}")["messages"][-1]["content"])
            route.fulfill(status=200, content_type="application/json", body=json.dumps(completion(build)))
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", answer)
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            pg.fill("#prompt", "pages")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length >= 1 && !document.querySelector('#go').disabled", timeout=60000)
            pg.wait_for_timeout(500)
            # the check: a page that redirects on load is not reported as one that never finished loading
            self.assertFalse(any("did not finish loading" in a for a in asked), asked[-1][-600:] if asked else "")
            self.assertNotIn("9", pg.inner_text("#health"))
            fr = pg.frame_locator("#preview")
            fr.locator("#seen").filter(has_text="seen:none").wait_for(timeout=10000)
            # a move by the script to an address that starts with "/" and has a query string
            fr.locator("#go").click()
            pg.wait_for_function("() => document.querySelector('#pageName').textContent === 'detail.html?id=7'", timeout=10000)
            fr.locator("#id").filter(has_text="id:7").wait_for(timeout=10000)
            self.assertEqual(fr.locator("#origin").inner_text(), "https://app.local")
            self.assertEqual(fr.locator("#path").inner_text(), "/detail.html")
            # "/" is the app's home; what the detail page saved is there on the home page
            fr.locator("#home").click()
            pg.wait_for_function("() => document.querySelector('#pageName').textContent === 'index.html'", timeout=10000)
            fr.locator("#seen").filter(has_text="seen:7").wait_for(timeout=10000)
            # a link with a query string
            fr.locator("#nine").click()
            fr.locator("#id").filter(has_text="id:9").wait_for(timeout=10000)
            self.assertEqual(pg.inner_text("#pageName"), "detail.html?id=9")
            self.assertEqual(errors, [])
            b.close()

    def test_a_request_made_while_the_studio_opens_waits_for_it(self):
        # found by the live check: the request was sent before the studio had opened (its checker still loading); the
        # opening then switched the build button back on in the middle of the build, and could open the last project
        # over the new one
        held, asked = [], []
        page = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>سنا</title></head><body><h1>مقهى سنا</h1><p>قهوة مختصة في الحي.</p></body></html>')
        clean = f"NAME: cafe-sana\nPLAN:\n- صفحة المقهى\n=== FILE: index.html ===\n{page}\n=== END ===\nSUMMARY: بنيت صفحة المقهى."

        def answer(route):
            asked.append(json.loads(route.request.post_data or "{}")["messages"][-1]["content"])
            route.fulfill(status=200, content_type="application/json", body=json.dumps(completion(clean)))
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", answer)
            ctx.route("**/assets/studio-probe.js", lambda r: held.append(r))       # the checker arrives late
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            pg.wait_for_function("() => true")
            self.assertTrue(held)
            pg.fill("#prompt", "موقع لمقهى سنا")
            pg.press("#prompt", "Enter")
            pg.wait_for_timeout(600)
            self.assertTrue(pg.evaluate("() => document.querySelector('#go').disabled"))
            self.assertEqual(asked, [])                                                # it waits for the studio
            self.assertEqual(pg.inner_text("#busyText"), "يجهّز الاستوديو…")
            held[0].continue_()
            pg.wait_for_function("() => document.body.dataset.ready === '1'", timeout=20000)
            seen = pg.evaluate("""() => new Promise((done) => { const out = []; const t = setInterval(() => {
                out.push(document.querySelector('#go').disabled ? 1 : 0);
                if (WONBA_STUDIO.project.versions.length && out.length > 3 && !document.querySelector('#go').disabled) { clearInterval(t); done(out); } }, 25); })""")
            self.assertEqual(asked[0].count("BUILD REQUEST"), 1)
            self.assertIn("موقع لمقهى سنا", asked[0])
            first_free = seen.index(0)                                                  # the button stays off until the build is done
            self.assertTrue(all(x == 1 for x in seen[:first_free]) and all(x == 0 for x in seen[first_free:]), seen)
            self.assertEqual(pg.evaluate("() => WONBA_STUDIO.project.name"), "cafe-sana")
            self.assertEqual(errors, [])
            b.close()

    def test_requests_carry_only_what_they_need_and_a_missed_edit_is_asked_again_small(self):
        # speed: a fix skips the design rules (and the full-stack rules in a site without a server); an edit whose SEARCH
        # missed is asked again with only that file as it is now, answered with a corrected EDIT, not the whole files again
        bad_edit = ("PLAN:\n- x\n=== EDIT: about.html ===\n<<<<<<< SEARCH\n<p>مقهى صغير في حارتنا.</p>\n=======\n<p>مقهى صغير في حي الورود.</p>\n"
                    ">>>>>>> REPLACE\n=== END ===\nSUMMARY: عدلت.")
        good_edit = ("=== EDIT: about.html ===\n<<<<<<< SEARCH\n<p>مقهى صغير في الحي.</p>\n=======\n<p>مقهى صغير في حي الورود.</p>\n"
                     ">>>>>>> REPLACE\n=== END ===\nSUMMARY: عدلت.")
        asked = []

        def answer(route):
            body = json.loads(route.request.post_data or "{}")
            last = body["messages"][-1]["content"]
            asked.append(body)
            text = (FIX if "PROBLEMS:" in last else good_edit if "could not be applied" in last else bad_edit if "CHANGE REQUEST" in last else BUILD)
            route.fulfill(status=200, content_type="application/json", body=json.dumps(completion(text)))
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", answer)
            pg = ctx.new_page()
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_function("() => document.body.dataset.ready === '1'", timeout=20000)
            pg.fill("#prompt", "موقع مقهى")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length >= 2 && !document.querySelector('#go').disabled", timeout=60000)
            build = asked[0]["messages"][0]["content"]
            fix = next(a for a in asked if "PROBLEMS:" in a["messages"][-1]["content"])["messages"][0]["content"]
            self.assertIn("FULL-STACK APPS", build)                  # a new build reads every rule
            self.assertIn("- Design (", build)
            self.assertNotIn("- Design (", fix)                       # a fix repairs, it does not restyle
            self.assertNotIn("FULL-STACK APPS", fix)                  # and this site has no server
            self.assertIn("REPLY FORMAT", fix)
            self.assertLess(len(fix), len(build) - 4000)
            shapes = pg.evaluate("""() => [WONBA_STUDIO.messagesFor('خلّ لون العنوان أخضر')[0].content.includes('FULL-STACK APPS'),
                                           WONBA_STUDIO.messagesFor('أضف تسجيل دخول للعملاء وطلباتهم')[0].content.includes('FULL-STACK APPS'),
                                           WONBA_STUDIO.messagesFor('خلّ لون العنوان أخضر')[0].content.includes('- Design (')]""")
            self.assertEqual(shapes, [False, True, True])
            # a change whose SEARCH missed: one small request with that file as it is, and the change is applied
            n = len(asked)
            pg.fill("#prompt", "غيّر وصف المقهى في صفحة من نحن")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length >= 3 && !document.querySelector('#go').disabled", timeout=30000)
            self.assertIn("حي الورود", pg.evaluate("() => WONBA_STUDIO.project.files['about.html']"))
            again = [a for a in asked[n:] if "could not be applied" in a["messages"][-1]["content"]]
            self.assertEqual(len(again), 1)
            u = again[0]["messages"][-1]["content"]
            self.assertIn("=== FILE: about.html ===", u)
            self.assertNotIn("=== FILE: script.js ===", u)
            self.assertNotIn("COMPLETE final content", "".join(a["messages"][-1]["content"] for a in asked[n:]))
            self.assertLess(len(again[0]["messages"][0]["content"]), 2500)   # the reply format only
            # the studio's own record of where the time went: each model call and each check
            kinds = pg.evaluate("() => WONBA_STUDIO.timeline.map(x => x.k)")
            self.assertIn("model", kinds)
            self.assertIn("check", kinds)
            b.close()

    def test_an_automatic_fix_never_removes_a_file(self):
        # a live fix came back with server/api.js removed and broke the app it was fixing
        fix = FIX.replace("SUMMARY:", "=== DELETE: about.html ===\nSUMMARY:")
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(
                completion(fix if "PROBLEMS:" in json.loads(r.request.post_data or "{}")["messages"][-1]["content"] else BUILD))))
            pg = ctx.new_page()
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_function("() => document.body.dataset.ready === '1'", timeout=20000)
            pg.fill("#prompt", "موقع مقهى")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length >= 2 && !document.querySelector('#go').disabled", timeout=60000)
            files = pg.evaluate("() => WONBA_STUDIO.project.files")
            self.assertIn("about.html", files)                                           # the fix's DELETE was not applied
            self.assertIn("max-width:100%", files["style.css"])                           # its edits were
            b.close()

    def test_the_check_sends_forms_like_a_visitor(self):
        # the check's frames had no allow-forms: the browser blocked every submit before the page's handler ran, so a
        # broken sign-in or order form passed the check. Now the empty fields get plausible values and the form is sent.
        page = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>حجز</title></head><body>'
                '<form id="f"><input type="email" id="mail" required><input type="password" id="pw" required minlength="8">'
                '<input type="number" id="n" min="2" max="6" required><select id="s" required><option value="">اختر</option><option value="cut">قص</option></select>'
                '<input type="date" id="d" required><textarea id="note" required></textarea><button>احجز</button></form><p id="out"></p>'
                '<script>document.getElementById("f").addEventListener("submit", (e) => { e.preventDefault();'
                'const v = ["mail", "pw", "n", "s", "d", "note"].map((id) => document.getElementById(id).value);'
                'document.getElementById("out").textContent = v.join("|");'
                'if (v.every(Boolean) && +v[2] >= 2 && +v[2] <= 6) document.getElementById("summary").textContent = v[3]; });</script></body></html>')
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            pg = b.new_page()
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_function("() => document.body.dataset.ready === '1'", timeout=20000)
            found = pg.evaluate("async (f) => (await WONBA_STUDIO.doctor(f)).map((i) => i.en)", {"index.html": page})
            # the handler ran with every field filled within its limits, and its error (no #summary) was found on the click
            self.assertTrue([x for x in found if 'when clicking "احجز"' in x and "null" in x], found)
            b.close()

    def test_a_script_file_that_moves_the_page_stays_in_the_project(self):
        # found by the live check: admin.html loaded script.js, which sends a visitor who is not signed in to the sign-in
        # page; the move in a script FILE (not inside the page) left the sandboxed frame for the studio's own address, so
        # the check waited 9 seconds for nothing and the preview showed a page that is not part of the project
        head = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{t}</title></head><body data-page="{p}">'
        index = head.format(t="Home", p="home") + '<h1>Home</h1><a id="adm" href="admin.html">admin</a><script src="script.js"></script></body></html>'
        admin = head.format(t="Admin", p="admin") + '<h1>Admin</h1><button id="out">sign out</button><script src="script.js"></script></body></html>'
        login = head.format(t="Sign in", p="login") + '<h1 id="h">Sign in to the shop</h1><script src="script.js"></script></body></html>'
        script = ('const page = document.body.dataset.page;\n'
                  'if (page === "admin" && !localStorage.getItem("user")) { setTimeout(() => { location.href = "login.html"; }, 50); }\n'
                  'const out = document.getElementById("out");\n'
                  'if (out) out.addEventListener("click", () => { localStorage.removeItem("user"); location.reload(); });\n')
        files = {"index.html": index, "admin.html": admin, "login.html": login, "script.js": script}
        build = "NAME: guard\nPLAN:\n- pages\n" + "".join(f"=== FILE: {n} ===\n{c}\n=== END ===\n" for n, c in files.items()) + "SUMMARY: done."
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            ctx = b.new_context(viewport={"width": 1300, "height": 850})
            ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), lambda r: r.abort())
            ctx.route("http://127.0.0.1:8787/api/chat", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(completion(build))))
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(self.url, wait_until="domcontentloaded")
            pg.wait_for_selector("#starters button")
            # the check: every page settles, the moving one too, without waiting out the 9 seconds
            found = pg.evaluate("async (f) => { const t = Date.now(); const out = await WONBA_STUDIO.doctor(f); return { ms: Date.now() - t, out: out.map((i) => i.en) }; }", files)
            self.assertFalse([x for x in found["out"] if "did not finish loading" in x], found["out"])
            self.assertLess(found["ms"], 8000)
            # the preview: the move opens the project's own sign-in page
            pg.fill("#prompt", "pages")
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => WONBA_STUDIO.project.versions.length >= 1 && !document.querySelector('#go').disabled", timeout=60000)
            fr = pg.frame_locator("#preview")
            fr.locator("#adm").click()
            pg.wait_for_function("() => document.querySelector('#pageName').textContent === 'login.html'", timeout=10000)
            fr.locator("#h").filter(has_text="Sign in to the shop").wait_for(timeout=10000)
            self.assertEqual(errors, [])
            b.close()


if __name__ == "__main__":
    unittest.main()
