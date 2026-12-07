"""Visual computer control: the observe -> act -> verify -> recover loop, the three modes and their approvals,
pause/resume/stop, saved runs, and the picture check for models. The screen here is a small simulated program drawn
with Pillow (real pixels, so change detection is real); the real-screen runs are scripts/computer_e2e.py."""
import json
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import cleanup, make_app  # noqa: E402
from wonba.control import computer as cu  # noqa: E402
from wonba.core.risk import Assessment  # noqa: E402


class FakeScreen:
    """A tiny editor: a text area, buttons Save / Send / Dead, and an 'OK' dialog after saving."""
    BUTTONS = {"Save": (20, 20, 90, 44), "Send": (110, 20, 180, 44), "Dead": (200, 20, 270, 44), "OK": (300, 200, 360, 226)}

    def __init__(self, tmp: Path):
        self.tmp, self.text, self.dialog, self.status, self.n = tmp, "", False, "", 0
        self.file = tmp / "saved.txt"
        self.calls = []

    # --- what DesktopController offers
    def screenshot(self, region=None, path=None):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (640, 400), "white")
        d = ImageDraw.Draw(img)
        for name, b in self.BUTTONS.items():
            if name == "OK" and not self.dialog:
                continue
            d.rectangle(b, outline="black", width=2)
            d.text((b[0] + 8, b[1] + 6), name, fill="black")
        d.rectangle((20, 60, 600, 180), outline="gray")
        d.text((26, 66), self.text[:80], fill="black")
        d.text((26, 360), self.status, fill="black")
        self.n += 1
        p = self.tmp / f"s{self.n}.png"
        img.save(p)
        return {"path": str(p), "width": 640, "height": 400, "offset": [0, 0]}

    def foreground(self):
        return {"title": "Saved" if self.dialog else "Fake Editor", "process": "fake", "handle": 2 if self.dialog else 1}

    def window_list(self, limit=40):
        w = [{"title": "Fake Editor", "handle": 1, "process": "fake", "rect": [0, 0, 640, 400]}]
        if self.dialog:
            w.append({"title": "Saved", "handle": 2, "process": "fake", "rect": [280, 180, 380, 240]})
        return {"windows": w}

    def ocr(self, image=None, lang="", region=None, psm=3):
        words, line = [], 0
        for name, b in self.BUTTONS.items():
            if name == "OK" and not self.dialog:
                continue
            line += 1
            words.append({"text": name, "x": b[0] + 8, "y": b[1] + 6, "w": 30, "h": 12, "conf": 95, "line": f"b{line}"})
        if self.text:
            words.append({"text": self.text, "x": 26, "y": 66, "w": 8 * len(self.text), "h": 12, "conf": 90, "line": "t"})
        if self.status:
            words.append({"text": self.status, "x": 26, "y": 360, "w": 8 * len(self.status), "h": 12, "conf": 90, "line": "s"})
        return {"backend": "fake", "words": words, "text": "\n".join(w["text"] for w in words), "image": image}

    def find_text(self, query, image=None, lang="", region=None):
        res = []
        for w in self.ocr()["words"]:
            if query.lower() in w["text"].lower():
                res.append({"text": w["text"], "box": [w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"]],
                            "center": [w["x"] + w["w"] // 2, w["y"] + w["h"] // 2], "conf": 90})
        return {"query": query, "matches": res, "backend": "fake", "image": image}

    def _pg(self):
        return None

    def _tesseract_langs(self):
        return {"eng"}

    def mouse_click(self, x=None, y=None, button="left", clicks=1):
        self.calls.append(("click", x, y))
        for name, b in self.BUTTONS.items():
            if b[0] <= x <= b[2] and b[1] <= y <= b[3]:
                if name == "Save" and not self.dialog:
                    self.file.write_text(self.text, encoding="utf-8")
                    self.dialog, self.status = True, "Saved to disk"
                elif name == "Send":
                    self.status = "Message sent"
                elif name == "OK" and self.dialog:
                    self.dialog = False
                # 'Dead' does nothing at all
        return {"x": x, "y": y}

    def type_text(self, text, interval=0.0):
        self.calls.append(("type", text))
        self.text += text
        return {"typed_chars": len(text)}

    def key_press(self, keys):
        self.calls.append(("keys", keys))
        if keys in ("ctrl+s", ["ctrl", "s"]):
            self.mouse_click(30, 30)
        return {"pressed": keys}

    def typing_assessment(self, text):
        return Assessment().add("ui_control", "sends keystrokes")


def patch_desktop(app, fake):
    d = app.desktop
    for name in ("screenshot", "foreground", "window_list", "ocr", "find_text", "_pg", "_tesseract_langs",
                 "mouse_click", "type_text", "key_press", "typing_assessment"):
        setattr(d, name, getattr(fake, name))


def scripted(actions):
    it = iter(actions)

    def plan(run, obs):
        a = next(it, {"action": "fail", "summary": "script ended"})
        return a(obs) if callable(a) else dict(a)
    return plan


def by_label(label):
    return lambda obs: next(e["id"] for e in obs["elements"] if e["label"] == label)


class ComputerTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.app = make_app(approve=lambda req: (self.asked.append(req) or True, "once"))
        self.app.settings.data.setdefault("computer", {}).update({"step_delay": 0.0, "recover_delay": 0.05})
        self.fake = FakeScreen(Path(self.app._tmp))
        patch_desktop(self.app, self.fake)
        self.cu = self.app.computer

    def tearDown(self):
        cleanup(self.app)

    def run_script(self, actions, mode="supervised", **kw):
        r = self.cu.start("write hello and save", mode, planner=scripted(actions), approved=True, wait=True, timeout=60, **kw)
        return r, self.cu.runs[r["id"]]

    # ------------------------------------------------------------------ pieces
    def test_parse_action_takes_the_first_valid_json(self):
        self.assertEqual(cu.parse_action('ok {"x":1} then {"action": "CLICK", "target": 3}')["action"], "click")
        self.assertIsNone(cu.parse_action("I will click the button"))
        self.assertIsNone(cu.parse_action('{"action": "dance"}'))

    def test_ocr_words_become_separate_buttons(self):
        words = [{"text": "File", "x": 0, "y": 0, "w": 30, "h": 12, "conf": 90, "line": "1"},
                 {"text": "Edit", "x": 60, "y": 0, "w": 30, "h": 12, "conf": 90, "line": "1"},
                 {"text": "Save", "x": 0, "y": 40, "w": 30, "h": 12, "conf": 90, "line": "2"},
                 {"text": "as", "x": 34, "y": 40, "w": 14, "h": 12, "conf": 90, "line": "2"},
                 {"text": "~", "x": 0, "y": 80, "w": 8, "h": 12, "conf": 90, "line": "3"}]
        self.assertEqual([p["text"] for p in cu._phrases(words)], ["File", "Edit", "Save as"])

    def test_observation_numbers_things_and_sees_changes_and_new_windows(self):
        o1 = self.cu.observe()
        self.assertTrue(any(e["label"] == "Save" for e in o1["elements"]))
        self.assertIn('[1] text "Save"', self.cu.describe(o1))
        self.fake.text = "hello"
        self.fake.mouse_click(30, 30)                       # Save -> dialog 'Saved' opens
        o2 = self.cu.observe(o1)
        self.assertTrue(o2["change"]["changed"])
        self.assertIn("Saved", o2["change"]["new_windows"])
        self.assertTrue(any("new window appeared" in a for a in o2["alerts"]))
        o3 = self.cu.observe(o2)
        self.assertFalse(o3["change"]["changed"])           # nothing happened: no change

    def test_annotated_picture_is_a_jpeg(self):
        self.assertTrue(self.cu.annotated(self.cu.observe()).startswith(b"\xff\xd8"))

    # ------------------------------------------------------------------ whole runs
    def test_supervised_run_types_saves_handles_the_dialog_and_proves_the_file(self):
        f = str(self.fake.file)
        r, run = self.run_script([
            {"action": "type", "text": "hello", "target": {"x": 300, "y": 120}, "expect": {"text": "hello"}},
            lambda o: {"action": "click", "target": by_label("Save")(o), "expect": {"window": "Saved", "file": f}},
            lambda o: {"action": "click", "target": by_label("OK")(o), "expect": {"gone": "Saved"}},
            {"action": "done", "summary": "saved", "expect": {"file": f, "file_contains": "hello"}},
        ])
        self.assertEqual(run["status"], "done", run.get("result"))
        self.assertTrue(r["ok"])
        self.assertEqual(self.fake.file.read_text(), "hello")
        self.assertTrue(all(s["verify"]["ok"] for s in run["steps"] if s["verify"]), [s["outcome"] for s in run["steps"]])
        self.assertEqual(self.asked, [])                     # ordinary steps in supervised mode: no questions
        self.assertTrue(all(s["shot"] for s in run["steps"]))
        saved = json.loads((self.cu.dir / f"{run['id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "done")
        self.assertEqual(len(saved["steps"]), 4)

    def test_sensitive_click_asks_even_in_autonomous_mode(self):
        r, run = self.run_script([
            lambda o: {"action": "click", "target": by_label("Send")(o), "expect": {"text": "Message sent"}},
            {"action": "done", "summary": "sent", "expect": {"text": "Message sent"}},
        ], mode="autonomous")
        self.assertEqual(run["status"], "done")
        self.assertEqual(len(self.asked), 1)
        self.assertIn("network_send", self.asked[0].categories)
        self.assertFalse(self.asked[0].grantable)             # cannot be approved 'for the whole task'

    def test_denied_sensitive_step_is_not_done(self):
        self.app.approvals.interactive = lambda req: (False, "once")
        r, run = self.run_script([
            lambda o: {"action": "click", "target": by_label("Send")(o), "expect": {"text": "Message sent"}},
            {"action": "fail", "summary": "the user said no to sending"},
        ])
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["steps"][0]["result"]["status"], "denied")
        self.assertNotIn(("click", 145, 32), self.fake.calls)
        self.assertEqual(self.fake.status, "")

    def test_assist_mode_asks_before_every_step(self):
        r, run = self.run_script([
            {"action": "type", "text": "hi", "expect": {"text": "hi"}},
            {"action": "key", "keys": "ctrl+s", "expect": {"window": "Saved"}},
            {"action": "done", "summary": "ok", "expect": {"window": "Saved"}},
        ], mode="assist")
        self.assertEqual(run["status"], "done")
        self.assertEqual(len(self.asked), 2)
        self.assertTrue(all("assist_step" in q.categories for q in self.asked))

    def test_no_effect_is_noticed_recovered_from_and_finally_blocks(self):
        r, run = self.run_script([lambda o: {"action": "click", "target": by_label("Dead")(o)}] * 6)
        self.assertEqual(run["status"], "blocked")
        self.assertEqual(len(run["steps"]), cu.MAX_FAILS)
        s = run["steps"][0]
        self.assertFalse(s["verify"]["ok"])
        self.assertIn("NOT verified", s["outcome"])
        self.assertTrue(s["recovery"])

    def test_done_without_proof_is_reported_as_unverified(self):
        r, run = self.run_script([{"action": "done", "summary": "I think it worked"}])
        self.assertEqual(run["status"], "done_unverified")
        self.assertFalse(r["ok"])

    def test_done_with_a_failing_check_is_not_accepted(self):
        r, run = self.run_script([{"action": "done", "summary": "saved", "expect": {"file": str(self.fake.file)}}] * 5)
        self.assertEqual(run["status"], "blocked")
        self.assertFalse(self.fake.file.exists())

    def test_password_field_is_never_typed_into(self):
        self.fake.BUTTONS = dict(FakeScreen.BUTTONS)
        orig = self.cu.observe

        def observe(prev=None, with_ocr=True):
            o = orig(prev, with_ocr)
            for e in o["elements"]:
                if e["label"] == "Dead":
                    e["password"] = True
            return o
        self.cu.observe = observe
        r, run = self.run_script([
            lambda o: {"action": "type", "text": "secret", "target": by_label("Dead")(o)},
            {"action": "fail", "summary": "refused"}])
        self.assertEqual(run["steps"][0]["result"]["status"], "blocked")
        self.assertNotIn(("type", "secret"), self.fake.calls)

    def test_pause_resume_and_stop(self):
        go = threading.Event()

        def plan(run, obs):
            go.wait(5)
            return {"action": "wait", "seconds": 0.2}
        r = self.cu.start("wait around", "supervised", planner=plan, approved=True)
        rid = r["id"]
        self.assertTrue(self.cu.pause(rid)["ok"])
        self.assertEqual(self.cu.runs[rid]["status"], "paused")
        go.set()
        time.sleep(0.5)
        n = len(self.cu.runs[rid]["steps"])
        time.sleep(0.6)
        self.assertEqual(len(self.cu.runs[rid]["steps"]), n)   # paused: no new steps
        self.assertEqual(self.cu.resume(rid)["status"], "running")
        time.sleep(0.8)
        self.assertGreater(len(self.cu.runs[rid]["steps"]), n)
        self.cu.stop(rid)
        self.cu.runs[rid]["_thread"].join(5)
        self.assertEqual(self.cu.runs[rid]["status"], "stopped")

    def test_start_approval_for_supervised_runs_started_by_the_model(self):
        self.app.approvals.interactive = lambda req: (self.asked.append(req) or False, "once")
        r = self.cu.start("do it", "supervised", planner=scripted([]))
        self.assertFalse(r["ok"])
        self.assertEqual(self.cu.runs[r["id"]]["status"], "stopped")
        self.assertIn("ui_control", self.asked[0].categories)

    def test_interrupted_runs_come_back_after_a_restart(self):
        rid = "cu-test-1"
        (self.cu.dir / f"{rid}.json").write_text(json.dumps({"id": rid, "goal": "g", "mode": "supervised",
                                                              "status": "running", "steps": []}), encoding="utf-8")
        again = cu.ComputerUse(self.app)
        self.assertEqual(again.runs[rid]["status"], "interrupted")

    def test_the_model_is_asked_with_text_and_a_picture_only_when_it_can_read_one(self):
        class LLM:
            model = "m1"

            def __init__(self, sees):
                self.sees, self.calls = sees, []

            def chat(self, msgs, **kw):
                self.calls.append(msgs)
                c = msgs[-1]["content"]
                if isinstance(c, list) and "What number" in c[0]["text"]:
                    import re as _re
                    from PIL import Image
                    import base64 as b64
                    import io
                    return type("R", (), {"content": self.sees or "1234"})()
                return type("R", (), {"content": '{"thought": "t", "action": "wait", "seconds": 1}'})()
        blind = LLM(None)
        self.app.llm = blind
        run = {"goal": "g", "mode": "supervised", "steps": [], "max_steps": 5, "vision": "auto"}
        act = self.cu._plan(run, self.cu.observe())
        self.assertEqual(act["action"], "wait")
        self.assertIsInstance(blind.calls[-1][-1]["content"], str)          # no picture for a model that cannot see
        self.assertFalse(json.loads((self.cu.dir / "vision.json").read_text())["m1"]["ok"])

    def test_computer_task_tool_runs_and_reports(self):
        self.app.llm = type("L", (), {"model": "x", "chat": lambda s, m, **k: type("R", (), {"content": '{"action": "fail", "summary": "nothing to do"}'})()})()
        self.app.settings.data["computer"]["vision"] = "off"
        from wonba.agent.tools import ToolContext
        out = self.app.executor.execute("computer_task", {"goal": "nothing", "mode": "supervised"}, ToolContext(self.app, "t1"))
        self.assertFalse(out.ok)
        self.assertIn("failed", out.error)
        self.assertEqual(len(self.asked), 1)                                   # the run itself was approved once


class PathTests(unittest.TestCase):
    def test_desktop_words_expand_to_the_desktop_folder(self):
        self.assertTrue(cu.expand_path("Desktop/a.txt").endswith(str(Path("Desktop") / "a.txt")) or
                        cu.expand_path("Desktop/a.txt").endswith("a.txt"))
        self.assertTrue(cu.expand_path("~/x.txt").endswith("x.txt"))


if __name__ == "__main__":
    unittest.main()


class OfficeTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.app = make_app(approve=lambda req: (self.asked.append(req) or True, "once"))
        self.out = Path(self.app._tmp) / "Desktop"

    def tearDown(self):
        cleanup(self.app)

    def test_spreadsheet_is_built_saved_outside_the_workspace_and_read_back(self):
        from wonba.agent.tools import ToolContext
        rows = [["المنتج", "الكمية", "السعر"], ["قهوة", 3, 12.5], ["شاي", 5, 7.25], ["المجموع", "=SUM(B2:B3)", "=SUM(C2:C3)"]]
        out = self.app.executor.execute("excel_build", {"path": str(self.out / "مبيعات.xlsx"), "open": False,
                                                        "sheets": [{"name": "المبيعات", "rows": rows}]},
                                        ToolContext(self.app, "x1"))
        self.assertTrue(out.ok, out.error)
        d = out.data
        self.assertTrue(d["verified"])
        self.assertEqual(d["way"], "file")
        sh = d["read_back"]["sheets"][0]
        self.assertEqual(sh["name"], "المبيعات")
        self.assertEqual(sh["first_row"][:3], ["المنتج", "الكمية", "السعر"])
        self.assertTrue(sh["bold_header"] and sh["rtl"])
        import openpyxl
        ws = openpyxl.load_workbook(d["path"]).active
        self.assertEqual(ws["B4"].value, "=SUM(B2:B3)")
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertEqual(len(self.asked), 1)                       # saving to the user's folder asked first
        self.assertIn("save_file", self.asked[0].categories)

    def test_existing_file_is_not_replaced_without_overwrite(self):
        self.out.mkdir(parents=True)
        (self.out / "a.xlsx").write_bytes(b"old")
        with self.assertRaises(Exception):
            self.app.office.excel(str(self.out / "a.xlsx"), [{"rows": [["x"]]}], open_after=False)
        self.assertEqual((self.out / "a.xlsx").read_bytes(), b"old")

    def test_opening_reports_honestly_when_no_program_opens_it(self):
        import shutil as sh
        if sh.which("xdg-open") or sys.platform in ("win32", "darwin"):
            self.skipTest("this machine may open .xlsx files (a real program or a 'choose an app' dialog)")
        self.out.mkdir(parents=True)
        self.app.office.excel(str(self.out / "wonba_open_check.xlsx"), [{"rows": [["a", "b"], [1, 2]]}], open_after=False)
        r = self.app.office.open_file(str(self.out / "wonba_open_check.xlsx"))
        self.assertFalse(r["ok"])
        self.assertTrue(r["read_back"]["ok"])
        self.assertIn("error", r)


class ModelMistakeTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app(approve=lambda req: (True, "once"))
        self.app.settings.data.setdefault("computer", {}).update({"step_delay": 0.0, "recover_delay": 0.05})
        self.fake = FakeScreen(Path(self.app._tmp))
        patch_desktop(self.app, self.fake)

    def tearDown(self):
        cleanup(self.app)

    def test_bracketed_ids_shortcuts_typed_as_text_and_replace(self):
        r = self.app.computer.start("g", "supervised", approved=True, wait=True, timeout=30, planner=scripted([
            lambda o: {"action": "click", "target": "[%d]" % by_label("Save")(o), "expect": {"window": "Saved"}},
            lambda o: {"action": "type", "text": "ctrl+s"},
            {"action": "type", "text": "new", "replace": True},
            {"action": "fail", "summary": "end"}]))
        run = self.app.computer.runs[r["id"]]
        self.assertTrue(run["steps"][0]["result"]["ok"], run["steps"][0]["outcome"])      # "[1]" found the element
        self.assertIn(("keys", ["ctrl", "s"]) if False else ("keys", "ctrl+s"), self.fake.calls)
        self.assertNotIn(("type", "ctrl+s"), self.fake.calls)                             # never typed as words
        i = self.fake.calls.index(("type", "new"))
        self.assertEqual(self.fake.calls[i - 1], ("keys", "ctrl+a"))                      # replace selects first


class ConfirmDialogTests(unittest.TestCase):
    def test_yes_on_a_replace_dialog_needs_its_own_approval(self):
        app = make_app(approve=lambda req: (asked.append(req) or True, "once"))
        asked = []
        try:
            app.settings.data.setdefault("computer", {}).update({"step_delay": 0.0, "recover_delay": 0.05})
            fake = FakeScreen(Path(app._tmp))
            fake.BUTTONS = {**FakeScreen.BUTTONS, "Yes": (400, 300, 460, 330)}
            fake.status = "wonba.txt already exists. Do you want to replace it?"
            patch_desktop(app, fake)
            r = app.computer.start("g", "autonomous", approved=True, wait=True, timeout=30, planner=scripted([
                lambda o: {"action": "click", "target": by_label("Yes")(o)}, {"action": "fail", "summary": "end"}]))
            self.assertTrue(any("destructive" in q.categories for q in asked), [q.categories for q in asked])
        finally:
            cleanup(app)
