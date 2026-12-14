"""Conversations in the web app (site/app.html + assets/conversations.js + assets/profile.js), in a real Chrome with the
model answered by a stand-in for the WONBA server (every request it gets is kept, so each test can check exactly which
messages reached the model).

Acceptance Test A: a new conversation, messages, refresh, the conversation persists, another conversation, the contexts
stay separate, back to the first one, its history is restored. Also rename, delete with confirmation, search, projects,
edit a sent message, regenerate, stop, and an answer that arrives after a switch goes to the conversation it was asked in.
Acceptance Test B: a programming request changes the working context only after repeated evidence, the model's context
follows it, changing the role in Settings updates the context, and turning it off removes it."""
import functools
import http.server
import json
import re
import shutil
import threading
import time
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")
PROOF = Path("/tmp/proof/conv")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a, **k):
        pass


class FakeServer:
    """The WONBA server's /api/chat as the app calls it, answered at once or held until the test lets it go."""

    def __init__(self):
        self.requests, self.held, self.hold, self.n = [], [], False, 0

    def __call__(self, route):
        req = route.request
        cors = {"access-control-allow-origin": "*"}
        if req.url.endswith("/api/chat"):
            body = json.loads(req.post_data or "{}")
            self.requests.append(body)
            if self.hold:
                self.held.append(route)
                return None
            return route.fulfill(status=200, content_type="application/json", headers=cors, body=json.dumps(self.answer(body)))
        if "/api/levels" in req.url:
            return route.fulfill(status=200, content_type="application/json", headers=cors, body=json.dumps(
                {"default": "medium", "levels": [{"id": t, "available": True, "weight": 1} for t in ("max", "strong", "medium", "light", "fast")]}))
        return route.fulfill(status=404, content_type="application/json", headers=cors, body='{"error":{"message":"not here"}}')

    def answer(self, body):
        self.n += 1
        users = [m["content"] for m in body.get("messages", []) if m.get("role") == "user"]
        return {"choices": [{"message": {"role": "assistant", "content": f"رد {self.n} على: {users[-1] if users else ''}"}, "finish_reason": "stop"}]}

    def release(self):
        held, self.held = self.held, []
        for r in held:
            try:
                r.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"},
                          body=json.dumps(self.answer(json.loads(r.request.post_data or "{}"))))
            except Exception:  # noqa: BLE001  (the page already gave up on it: stopped)
                pass

    def system(self, i=-1):
        return self.requests[i]["messages"][0]["content"]

    def texts(self, i=-1):
        return [m["content"] for m in self.requests[i]["messages"][1:]]


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/"
        self.api = FakeServer()
        PROOF.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.srv.shutdown()

    def open(self, pw, **kw):
        b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        ctx = b.new_context(viewport=kw.pop("viewport", {"width": 1280, "height": 800}), **kw)
        ctx.route(re.compile(r"https://(fonts\.(googleapis|gstatic)\.com|cdn\.jsdelivr\.net|cdnjs\.cloudflare\.com|api\.github\.com)/.*"), lambda r: r.abort())
        ctx.route(re.compile(r"http://127\.0\.0\.1:8787/.*"), self.api)
        pg = ctx.new_page()
        self.errors = []
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.base + "app.html#chat/chat", wait_until="domcontentloaded")
        pg.wait_for_selector("#cvBar")
        return b, pg

    def reload(self, pg):
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_selector("#cvBar", state="attached")

    def send(self, pg, text, wait=True):
        n = len(self.api.requests)
        pg.fill("#inp", text)
        pg.press("#inp", "Enter")
        if wait:
            pg.wait_for_function("t => (WONBA.conversations.current()?.messages || []).some(m => m.role === 'assistant' && m.text.endsWith('على: ' + t))", arg=text, timeout=15000)
            pg.wait_for_function("() => !document.querySelector('#send').disabled")
            self.assertEqual(len(self.api.requests), n + 1)

    def cur(self, pg):
        return pg.evaluate("WONBA.conversations.current()")

    def shot(self, pg, name):
        pg.screenshot(path=str(PROOF / (time.strftime("%H%M") + "-" + name + ".png")))

    # ------------------------------------------------------------------ Test A
    def test_a_conversation_persists_and_contexts_stay_separate(self):
        with sync_playwright() as pw:
            b, pg = self.open(pw)
            self.assertIsNone(self.cur(pg))
            self.send(pg, "اسمي سالم وأعمل على متجر قهوة")
            self.send(pg, "ما اسمي؟")
            self.assertIn("اسمي سالم وأعمل على متجر قهوة", self.api.texts())          # the first message is in the context of the second
            first = pg.evaluate("WONBA.conversations.currentId()")
            self.assertTrue(first)
            # refresh: the same conversation, the same messages
            self.reload(pg)
            self.assertEqual(pg.evaluate("WONBA.conversations.currentId()"), first)
            self.assertEqual(pg.locator("#msgs > .m.u").count(), 2)
            self.assertEqual([m["role"] for m in self.cur(pg)["messages"]], ["user", "assistant", "user", "assistant"])
            self.assertIn("اسمي سالم", pg.locator("#msgs").inner_text())
            # a second conversation: a new id, an empty view, a clean context
            pg.click("#cvNew")
            second = pg.evaluate("WONBA.conversations.currentId()")
            self.assertTrue(second and second != first)
            self.assertEqual(pg.locator("#msgs > .m.u").count(), 0)
            self.send(pg, "ما هي عاصمة اليابان؟")
            self.assertEqual(self.api.texts(), ["ما هي عاصمة اليابان؟"])               # nothing from the first conversation
            self.assertNotIn("سالم", self.api.system())
            self.reload(pg)
            self.assertEqual(pg.evaluate("WONBA.conversations.currentId()"), second)
            # back to the first one from the list: its own history, and its own context for the next message
            pg.evaluate("WonbaShell.go('chat/chats')")
            pg.wait_for_selector(f"#chList .ch[data-id='{first}']")
            self.assertEqual(pg.locator("#chList .ch").count(), 2)
            self.shot(pg, "testA-list")
            pg.click(f"#chList .ch[data-id='{first}'] .tt")
            pg.wait_for_function("id => WONBA.conversations.currentId() === id", arg=first)
            view = pg.locator("#msgs").inner_text()
            self.assertIn("اسمي سالم", view)
            self.assertNotIn("عاصمة اليابان", view)
            self.send(pg, "ذكّرني بما قلته لك")
            ctx = self.api.texts()
            self.assertIn("اسمي سالم وأعمل على متجر قهوة", ctx)
            self.assertFalse(any("اليابان" in t for t in ctx))
            self.assertEqual(len(self.cur(pg)["messages"]), 6)
            self.shot(pg, "testA-restored")
            rep = pg.evaluate("WONBA.monitor.conversations()")
            self.assertEqual([f for f in rep["failures"] if not f.get("note")], [])
            self.assertGreater(rep["checks"]["persist"]["ok"], 0)
            self.assertGreater(rep["checks"]["isolation"]["ok"], 0)
            self.assertGreaterEqual(rep["checks"]["restore"]["ok"], 1)
            self.assertEqual(self.errors, [])
            b.close()

    def test_answer_goes_to_the_conversation_it_was_asked_in(self):
        with sync_playwright() as pw:
            b, pg = self.open(pw)
            self.send(pg, "سؤال أول")
            first = pg.evaluate("WONBA.conversations.currentId()")
            self.api.hold = True
            self.send(pg, "سؤال يتأخر جوابه", wait=False)
            pg.wait_for_function("() => document.querySelector('#send').disabled")
            pg.click("#cvNew")                                                        # switched while the answer is being written
            second = pg.evaluate("WONBA.conversations.currentId()")
            self.api.hold = False
            self.api.release()
            pg.wait_for_function("id => WONBA.conversations.get(id).messages.length === 4", arg=first, timeout=15000)
            self.assertTrue(self.cur(pg) is None or self.cur(pg)["messages"] == [])
            self.assertNotIn("سؤال يتأخر جوابه", pg.locator("#msgs").inner_text())
            self.assertEqual(pg.evaluate("WONBA.conversations.currentId()"), second)
            self.assertTrue(pg.evaluate("id => WONBA.conversations.get(id).messages[3].text", first).endswith("سؤال يتأخر جوابه"))
            self.send(pg, "سؤال في المحادثة الثانية")
            self.assertEqual(self.api.texts(), ["سؤال في المحادثة الثانية"])
            self.assertEqual(self.errors, [])
            b.close()

    def test_rename_projects_search_and_delete_with_confirmation(self):
        with sync_playwright() as pw:
            b, pg = self.open(pw)
            self.send(pg, "خطة تسويق لمتجر القهوة")
            a = pg.evaluate("WONBA.conversations.currentId()")
            # rename from the bar over the conversation
            pg.click("#cvTitle")
            pg.fill(".cv-rename input", "تسويق القهوة")
            pg.click(".cv-rename button.yes")
            self.assertEqual(pg.locator("#cvTitle").inner_text(), "تسويق القهوة")
            # a new project from the bar
            pg.once("dialog", lambda d: d.accept("متجر القهوة"))
            pg.select_option("#cvProject", "+")
            pg.wait_for_function("() => WONBA.conversations.current().project === 'متجر القهوة'")
            pg.click("#cvNew")
            self.send(pg, "واجب الرياضيات عن المصفوفات")
            c2 = pg.evaluate("WONBA.conversations.currentId()")
            self.assertEqual(self.cur(pg)["project"], None)
            self.reload(pg)
            pg.evaluate("WonbaShell.go('chat/chats')")
            pg.wait_for_selector("#chList .ch")
            self.assertEqual(pg.locator(f"#chList .ch[data-id='{a}'] b").inner_text(), "تسويق القهوة")
            # filter by project, then search in the messages
            pg.select_option("#cvFilter", "متجر القهوة")
            self.assertEqual(pg.locator("#chList .ch").count(), 1)
            pg.select_option("#cvFilter", "")
            self.assertEqual(pg.locator("#chList .ch").count(), 2)
            pg.fill("#chQ", "المصفوفات")
            self.assertEqual(pg.locator("#chList .ch").count(), 1)
            self.assertEqual(pg.locator("#chList .ch").first.get_attribute("data-id"), c2)
            pg.fill("#chQ", "")
            self.shot(pg, "chats-projects")
            # delete asks first; the second press deletes, and it stays deleted after a refresh
            d = pg.locator(f"#chList .ch[data-id='{c2}'] .del")
            d.click()
            self.assertIn("متأكد", d.inner_text())
            self.assertEqual(pg.locator("#chList .ch").count(), 2)
            d.click()
            pg.wait_for_function("() => document.querySelectorAll('#chList .ch').length === 1")
            self.reload(pg)
            self.assertEqual([c["id"] for c in pg.evaluate("WONBA.conversations.list()")], [a])
            self.assertEqual(self.errors, [])
            b.close()

    def test_edit_regenerate_and_stop(self):
        with sync_playwright() as pw:
            b, pg = self.open(pw)
            self.send(pg, "احسب 2+2")
            self.send(pg, "والآن 5+5")
            # edit the first message: everything after it goes, the new text is sent in its place
            pg.locator("#msgs > .m.u").first.hover()
            pg.locator("#msgs > .cv-act button").first.click()
            pg.fill(".cv-edit textarea", "احسب 3+3")
            pg.click(".cv-edit button.yes")
            pg.wait_for_function("() => (WONBA.conversations.current().messages.at(-1)?.text || '').endsWith('على: احسب 3+3')")
            pg.wait_for_function("() => !document.querySelector('#send').disabled")
            msgs = self.cur(pg)["messages"]
            self.assertEqual([m["text"] for m in msgs if m["role"] == "user"], ["احسب 3+3"])
            self.assertEqual(len(msgs), 2)
            self.assertEqual(self.api.texts(), ["احسب 3+3"])                         # the removed messages are not in the context
            # regenerate: the same question again, a new answer in place of the old one
            old = msgs[1]["text"]
            pg.click("#cvRegen")
            pg.wait_for_function("old => { const m = WONBA.conversations.current().messages; return m.length === 2 && m[1].text !== old; }", arg=old)
            self.assertEqual(self.api.texts(), ["احسب 3+3"])
            self.shot(pg, "edit-regenerate")
            # stop: the request is cancelled, the answer that comes later is not added
            self.api.hold = True
            self.send(pg, "اكتب قصة طويلة جداً", wait=False)
            pg.wait_for_selector("#cvStop:not([hidden])")
            self.shot(pg, "stop-button")
            pg.click("#cvStop")
            pg.wait_for_function("() => !document.querySelector('#send').disabled")
            self.assertIn("أوقفت الرد بطلبك", pg.locator("#msgs").inner_text())
            self.api.hold = False
            self.api.release()
            pg.wait_for_timeout(300)
            msgs = self.cur(pg)["messages"]
            self.assertEqual(msgs[-1]["error"], True)
            self.assertEqual(msgs[-2]["text"], "اكتب قصة طويلة جداً")
            self.assertFalse(any("على: اكتب قصة" in m["text"] for m in msgs))
            self.assertEqual(self.cur(pg)["tasks"]["pending"][-1]["why"], "stopped")
            self.assertTrue(pg.locator("#cvStop").is_hidden())
            # the stopped message is kept but the next context has no error line
            self.send(pg, "حسناً، باختصار")
            self.assertNotIn("أوقفت الرد بطلبك.", self.api.texts())
            self.assertEqual(self.errors, [])
            b.close()

    # ------------------------------------------------------------------ Test B
    def test_b_working_context_needs_repeated_evidence_and_follows_the_user(self):
        with sync_playwright() as pw:
            b, pg = self.open(pw)
            self.send(pg, "اكتب دالة بايثون تحسب متوسط قائمة أرقام")
            self.assertIsNone(pg.evaluate("WONBA.getProfile().role"))                  # one message never sets it
            self.assertNotIn("Working context", self.api.system())
            self.send(pg, "عندي خطأ TypeError في الكود عند تمرير قائمة فارغة")
            self.assertIsNone(pg.evaluate("WONBA.getProfile().role"))
            self.assertNotIn("Working context", self.api.system())
            self.send(pg, "كيف أكتب unit test لهذه الدالة؟")
            prof = pg.evaluate("WONBA.getProfile()")
            self.assertEqual(prof["role"], "developer")
            self.assertEqual(prof["source"], "evidence")
            self.assertEqual(len([e for e in prof["evidence"] if e["role"] == "developer"]), 3)
            self.assertIn("software developer", self.api.system())                      # the model's context adapts at once
            # Settings: the context, its evidence, correct it
            pg.evaluate("WonbaShell.go('me/settings')")
            pg.wait_for_selector("#cvProfile #cvProfNow")
            self.assertIn("مطوّر برمجيات", pg.locator("#cvProfNow").inner_text())
            self.assertEqual(pg.locator("#cvEvidence .sh-row").count(), 3)
            self.assertFalse(pg.locator("#cvTrain").is_checked())                       # training is off unless the user turns it on
            self.assertFalse(pg.evaluate("WONBA.trainingAllowed()"))
            self.shot(pg, "testB-settings")
            pg.select_option("#cvProfPick", "designer")
            self.assertIn("مصمّم", pg.locator("#cvProfNow").inner_text())
            pg.evaluate("WonbaShell.go('chat/chat')")
            self.send(pg, "اقترح ألواناً لصفحة الهبوط")
            self.assertIn("The user is a designer", self.api.system())
            self.assertNotIn("software developer", self.api.system())
            # an explicit statement needs one more message before it changes anything
            pg.evaluate("WonbaShell.go('me/settings')")
            pg.select_option("#cvProfPick", "")
            self.assertEqual(pg.evaluate("WONBA.getProfile().role"), "developer")
            pg.evaluate("WonbaShell.go('chat/chat')")
            self.send(pg, "أنا رائد أعمال وأؤسس شركة ناشئة")
            self.assertEqual(pg.evaluate("WONBA.getProfile().role"), "developer")
            self.send(pg, "ساعدني في تسعير الاشتراك لأول العملاء")
            self.assertEqual(pg.evaluate("WONBA.getProfile().role"), "entrepreneur")
            self.assertIn("The user is an entrepreneur", self.api.system())
            # off: nothing is added
            pg.evaluate("WonbaShell.go('me/settings')")
            pg.uncheck("#cvProfOn")
            pg.evaluate("WonbaShell.go('chat/chat')")
            self.send(pg, "سؤال عام")
            self.assertNotIn("Working context", self.api.system())
            # it stays as the user left it after a refresh
            self.reload(pg)
            self.assertFalse(pg.evaluate("WONBA.getProfile().enabled"))
            self.assertEqual(self.errors, [])
            b.close()

    def test_phone_layout(self):
        with sync_playwright() as pw:
            b, pg = self.open(pw, viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            self.send(pg, "مرحبا")
            bar = pg.locator("#cvBar").bounding_box()
            self.assertLessEqual(bar["width"], 390)
            self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)
            self.assertTrue(pg.locator("#cvNew").is_visible())
            self.assertTrue(pg.locator("#msgs > .cv-act button").first.is_visible())  # no hover on a phone: the edit button shows
            self.shot(pg, "phone-chat")
            pg.evaluate("WonbaShell.go('me/settings')")
            pg.wait_for_selector("#cvProfile")
            pg.locator("#cvProfile").scroll_into_view_if_needed()
            self.shot(pg, "phone-settings")
            self.assertEqual(self.errors, [])
            b.close()


if __name__ == "__main__":
    unittest.main()
