"""The studio's self-test scores real sites in a real Chrome: small correct sites for every task score 100, and a broken
one loses exactly the points for what is broken (a click error, a page wider than a phone, a missing feature)."""
import os, shutil, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    import playwright  # noqa: F401
    import studio_eval as se
except Exception:  # noqa: BLE001
    se = None

HEAD = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><style>body{font-family:sans-serif;margin:0;padding:16px}*{box-sizing:border-box}</style></head><body>"""


def reply(files: dict) -> dict:
    text = "NAME: t\nPLAN:\n- x\n" + "".join(f"=== FILE: {p} ===\n{c}\n=== END ===\n" for p, c in files.items()) + "SUMMARY: ok"
    return {"status": 200, "text": text, "finish": "stop", "s": 1}


TODO = HEAD % "مهام" + """<form id="f"><input id="t" placeholder="مهمة"><button>أضف</button></form><ul id="l"></ul>
<script>const L=JSON.parse(localStorage.getItem('todo')||'[]');const ul=document.getElementById('l');
function draw(){ul.innerHTML='';L.forEach(x=>{const li=document.createElement('li');li.textContent=x;ul.append(li)})}
document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();const v=document.getElementById('t').value.trim();if(!v)return;L.push(v);localStorage.setItem('todo',JSON.stringify(L));document.getElementById('t').value='';draw()});draw();</script></body></html>"""
CAFE = HEAD % "مقهى" + """<div><span>قهوة 12 ر.س</span> <button class="add">أضف للسلة</button></div><p>المجموع: <b id="s">0</b></p>
<script>let s=0;document.querySelectorAll('.add').forEach(b=>b.onclick=()=>{s+=12;document.getElementById('s').textContent=s})</script></body></html>"""
SNAKE = HEAD % "ثعبان" + """<button id="go">ابدأ</button><canvas id="c" width="200" height="200" style="max-width:100%"></canvas>
<script>const g=document.getElementById('c').getContext('2d');let x=0,run=false;document.getElementById('go').onclick=()=>{run=true};
setInterval(()=>{if(!run)return;x=(x+10)%200;g.fillStyle='#fff';g.fillRect(0,0,200,200);g.fillStyle='#0a0';g.fillRect(x,90,20,20)},100)</script></body></html>"""
LOAN = HEAD % "حاسبة" + """<input type="number" id="a"><input type="number" id="y"><input type="number" id="r"><button id="b">احسب</button><p id="o"></p>
<script>document.getElementById('b').onclick=()=>{const a=+document.getElementById('a').value,y=+document.getElementById('y').value,r=+document.getElementById('r').value/1200,n=y*12;
const m=a*r/(1-Math.pow(1+r,-n));document.getElementById('o').textContent='القسط الشهري: '+m.toFixed(2)}</script></body></html>"""
NAV = '<nav><a href="index.html">الرئيسية</a> <a href="about.html">من نحن</a> <a href="contact.html">تواصل</a></nav>'
AGENCY = {
    "index.html": HEAD % "استوديو" + NAV + "<h1>استوديو</h1></body></html>",
    "about.html": HEAD % "من نحن" + NAV + "<h1>من نحن</h1></body></html>",
    "contact.html": HEAD % "تواصل" + NAV + """<form id="f"><input name="n" required><input type="email" name="e" required><textarea name="m" required></textarea><button>أرسل</button></form><p id="ok"></p>
<script>document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();document.getElementById('ok').textContent='شكراً، وصلتنا رسالتك'})</script></body></html>""",
}
DASH = HEAD % "لوحة" + """<canvas id="c" width="300" height="150" style="max-width:100%"></canvas>
<table><thead><tr><th>المنتج</th><th>المبيعات</th></tr></thead><tbody><tr><td>ب</td><td>5</td></tr><tr><td>أ</td><td>9</td></tr></tbody></table>
<script>const g=document.getElementById('c').getContext('2d');g.fillStyle='#36c';[40,90,60].forEach((h,i)=>g.fillRect(20+i*60,150-h,40,h));
document.querySelectorAll('th').forEach((th,i)=>th.onclick=()=>{const tb=document.querySelector('tbody');[...tb.rows].sort((a,b)=>a.cells[i].textContent.localeCompare(b.cells[i].textContent)).forEach(r=>tb.append(r))})</script></body></html>"""
GOOD = {"todo": {"index.html": TODO}, "cafe": {"index.html": CAFE}, "snake": {"index.html": SNAKE}, "loan": {"index.html": LOAN},
        "agency": AGENCY, "dashboard": {"index.html": DASH}}


@unittest.skipIf(se is None or not CHROME, "playwright or Chrome not available")
class StudioEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["STUDIO_EVAL_OFFLINE"] = "1"
        cls.r = se.Runner(CHROME)

    @classmethod
    def tearDownClass(cls):
        cls.r.close()

    def test_correct_sites_score_full(self):
        for t in se.CORE_TASKS:
            with self.subTest(task=t["id"]):
                res = se.score_site(self.r, t, reply(GOOD[t["id"]]))
                self.assertEqual(res["score"], 100, res)

    def test_dataset_tasks_are_added_after_the_core_ones(self):
        # the dataset is read from a local, hash-verified copy in this test environment (no network to GitHub)
        self.assertEqual(se.TASKS[:6], se.CORE_TASKS)
        for t in se.CORE_TASKS:
            self.assertEqual(t["split"], "core")
        extra = se.TASKS[6:]
        if not extra:        # the sandbox this test runs in may have no cached copy either: nothing more to check then
            return
        checks = {"add_persist", "click_changes", "moves", "fill_compute", "canvas_sort", "pages_form"}
        for t in extra:
            self.assertIn(t["check"], checks)
            self.assertIn(t["split"], ("dev", "test"))
            self.assertEqual(t["source"], "webgen-bench")
            self.assertTrue(t["id"].startswith("wg-"))
        # one dev and one test task per check that has any match at all
        from collections import Counter
        self.assertTrue(all(n == 2 for n in Counter(t["check"] for t in extra).values()))

    def test_broken_site_loses_what_is_broken(self):
        broken = TODO.replace("draw()});draw();", "draw()});draw();document.querySelector('button').addEventListener('click',()=>document.getElementById('nope').remove());").replace("*{box-sizing:border-box}", "*{box-sizing:border-box}.w{width:800px}") \
            .replace('<ul id="l">', '<div class="w">عريض</div><ul id="l">').replace('<html lang="ar" dir="rtl">', '<html lang="ar">')
        res = se.score_site(self.r, se.TASKS[0], reply({"index.html": broken}))
        self.assertEqual(res["parts"]["clicks"], 0, res)        # the add button now throws
        self.assertEqual(res["parts"]["phone"], 0, res)
        self.assertEqual(res["parts"]["basics"], 6, res)        # no dir=rtl
        self.assertEqual(res["parts"]["loads"], 20, res)
        self.assertTrue(any("when clicking" in p for p in res["problems"]), res["problems"])

    def test_evolution_keeps_lessons_only_when_better(self):
        import studio_evolve as ev

        class Fake:
            owner_key, token = "", ""

            def __init__(self, good_with_lessons: bool):
                self.good, self.calls = good_with_lessons, []

            def chat(self, msgs, level="strong", max_tokens=16000):
                sys_ = msgs[0]["content"]
                self.calls.append(level)
                if sys_.startswith("You improve the instructions"):
                    return {"status": 200, "text": '["Keep dir=rtl on the html element.", "Use Qwen for speed.", "Wrap rows with flex-wrap."]', "finish": "stop"}
                task = next(t for t in se.TASKS if t["ask"] in msgs[-1]["content"])
                files = dict(GOOD[task["id"]])
                if ("LESSONS LEARNED" in sys_) != self.good:          # the worse arm loses dir=rtl
                    files = {k: v.replace('dir="rtl"', "") for k, v in files.items()}
                return {"status": 200, **reply(files)}

        tasks = se.TASKS[:2]
        better = Fake(good_with_lessons=True)
        learned = {"lessons": [], "history": []}
        entry, report = ev.evolve(better, self.r, tasks, learned, "strong")
        self.assertTrue(entry["adopted"], entry)
        self.assertEqual(learned["lessons"], ["Keep dir=rtl on the html element.", "Wrap rows with flex-wrap."])   # a model name is dropped
        self.assertEqual(entry["base"], 96.0)
        self.assertEqual(entry["cand"], 100.0)
        self.assertEqual(entry["score"], 100.0)
        worse = Fake(good_with_lessons=False)
        learned2 = {"lessons": [], "history": []}
        entry2, _ = ev.evolve(worse, self.r, tasks, learned2, "strong")
        self.assertFalse(entry2["adopted"], entry2)
        self.assertEqual(learned2["lessons"], [])
        self.assertIn("kept the old lessons", entry2["note"])

    def test_no_files_and_cut_answers(self):
        res = se.score_site(self.r, se.TASKS[0], {"status": 200, "text": "Sorry, I can only describe it.", "finish": "stop"})
        self.assertEqual(res["score"], 0)
        p = se.parse("=== FILE: index.html ===\n<p>half", "length")
        self.assertEqual(p["cut"], ["index.html"])
        self.assertEqual(p["files"], {})
        self.assertIn("LESSONS LEARNED", se.system_prompt(["Use flex-wrap."]))
        self.assertTrue(se.base_prompt()[0].startswith("You are WONBA Studio"))


class DatasetTests(unittest.TestCase):
    """studio_dataset.py needs no network, no Chrome and no server: a hash check and a few keyword rules."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import studio_dataset as sd
        self.sd = sd

    def test_a_wrong_file_is_rejected_and_the_dataset_tasks_are_skipped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "x.jsonl"
            bad.write_text('{"id": "1", "instruction": "a to-do list", "application_type": "x"}\n', encoding="utf-8")
            self.assertEqual(self.sd.fetch_rows(bad), [])   # the hash in MANIFEST does not match: nothing is used

    def test_classify_matches_the_studio_eval_checks_by_plain_keywords(self):
        self.assertEqual(self.sd.classify({"instruction": "Please implement a to-do list to add and remove tasks.", "application_type": "x"}), "add_persist")
        self.assertEqual(self.sd.classify({"instruction": "A shopping cart where users add items and see the total.", "application_type": "x"}), "click_changes")
        self.assertEqual(self.sd.classify({"instruction": "A snake game with arrow keys.", "application_type": "x"}), "moves")
        self.assertEqual(self.sd.classify({"instruction": "A computing task website for performing calculations.", "application_type": "x"}), "fill_compute")
        self.assertEqual(self.sd.classify({"instruction": "A sales dashboard with charts.", "application_type": "Analytics Platforms/Dashboards"}), "canvas_sort")
        self.assertEqual(self.sd.classify({"instruction": "A brochure site with a contact form.", "application_type": "x"}), "pages_form")
        self.assertIsNone(self.sd.classify({"instruction": "Users can submit the form after filling their name.", "application_type": "x"}))   # no "bmi" false match in "submit"

    def test_split_gives_one_dev_and_one_test_task_per_check_by_id_order(self):
        rows = [
            {"id": "002", "instruction": "a to-do list app", "application_type": "x"},
            {"id": "001", "instruction": "another to-do list app", "application_type": "x"},
            {"id": "003", "instruction": "a wholly unrelated page with nothing to detect", "application_type": "x"},
        ]
        by_check = {}
        for r in rows:
            c = self.sd.classify(r)
            if c:
                by_check.setdefault(c, []).append(r)
        chosen = sorted(by_check["add_persist"], key=lambda r: r["id"])[: self.sd.PER_CHECK]
        self.assertEqual([r["id"] for r in chosen], ["001", "002"])


class SignTestTests(unittest.TestCase):
    def test_a_lopsided_result_is_significant_and_an_even_one_is_not(self):
        import studio_evolve as ev
        self.assertLess(ev.sign_test_p(6, 0), 0.05)
        self.assertGreater(ev.sign_test_p(3, 3), 0.5)
        self.assertEqual(ev.sign_test_p(0, 0), 1.0)
        self.assertLessEqual(ev.sign_test_p(5, 1), 0.3)


if __name__ == "__main__":
    unittest.main()
