"""The side-panel extension: its in-page tools run on a real page in Chrome, and the agent loop asks before risky steps."""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
CHROME = os.environ.get("WONBA_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001
    sync_playwright = None

HTML = ("<html><head><title>اختبار</title></head><body><h1>أهلاً</h1><form onsubmit=\"event.preventDefault();document.getElementById('o').textContent='أُرسل '+document.getElementById('n').value\">"
        "<input id='n' placeholder='الاسم'><input id='p' type='password' placeholder='سر'><button type='button' onclick=\"document.getElementById('o').textContent='ضغط'\">تحية</button>"
        "<button type='submit'>إرسال</button></form><p id='o'>لا شيء</p></body></html>")


class ManifestTests(unittest.TestCase):
    def test_manifest_and_files(self):
        m = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["manifest_version"], 3)
        self.assertIn("sidePanel", m["permissions"])
        self.assertNotIn("<all_urls>", json.dumps(m))
        for f in ("background.js", "panel.html", "panel.js", "agent.js", "pagetools.js"):
            self.assertTrue((EXT / f).is_file(), f)
        blob = "".join((EXT / f).read_text(encoding="utf-8") for f in ("panel.html", "panel.js", "agent.js", "manifest.json"))
        self.assertNotIn("claude", blob.lower())
        self.assertNotRegex(blob, r"(sk-|gsk_|AIza)[A-Za-z0-9]{10,}")


class AgentLoopTests(unittest.TestCase):
    def run_node(self, script):
        p = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=str(EXT), timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def test_asks_before_risky_click_and_obeys_refusal(self):
        out = self.run_node("""
const { wonbaAgent, wonbaRisk } = require('./agent.js');
let asked = [], ran = [], n = 0;
const replies = [
  { role: 'assistant', content: '', tool_calls: [{ id: 'a', function: { name: 'page_click', arguments: '{"ref":2}' } }] },
  { role: 'assistant', content: 'تم، لم أضغط لأنك رفضت.' }];
const deps = { stopped: () => false, say: () => {}, callModel: async () => replies[n++],
  risk: async (name, args) => wonbaRisk(name, args, { text: 'إرسال', type: 'submit' }),
  ask: async (t) => { asked.push(t); return false; }, run: async (name, args) => { ran.push(name); return { ok: true }; } };
wonbaAgent([{ role: 'user', content: 'ارسل' }], deps).then(r => console.log(JSON.stringify({ r, asked, ran })));
""")
        d = json.loads(out)
        self.assertEqual(d["ran"], [])
        self.assertEqual(len(d["asked"]), 1)
        self.assertIn("لم أضغط", d["r"])

    def test_safe_step_runs_without_asking_and_stop_works(self):
        out = self.run_node("""
const { wonbaAgent, wonbaRisk } = require('./agent.js');
let asked = 0, ran = [], n = 0, stop = false;
const replies = [
  { role: 'assistant', content: '', tool_calls: [{ id: 'a', function: { name: 'page_read', arguments: '{}' } }] },
  { role: 'assistant', content: 'الصفحة فيها عنوان.' }];
const deps = { stopped: () => stop, say: () => {}, callModel: async () => replies[n++], risk: async (nm, a) => wonbaRisk(nm, a, null),
  ask: async () => { asked++; return true; }, run: async (nm) => { ran.push(nm); return { ok: true, text: 'x' }; } };
wonbaAgent([{ role: 'user', content: 'اقرأ' }], deps).then(r => console.log(JSON.stringify({ r, asked, ran })));
""")
        d = json.loads(out)
        self.assertEqual((d["asked"], d["ran"]), (0, ["page_read"]))


@unittest.skipIf(sync_playwright is None or not CHROME, "playwright or Chrome not available")
class PageToolsTests(unittest.TestCase):
    def test_collect_type_click_and_password_refusal(self):
        src = (EXT / "pagetools.js").read_text(encoding="utf-8")
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
            pg = b.new_page()
            pg.set_content(HTML)
            pg.evaluate(src.replace("if (typeof module", "window.__x = WONBA_PAGE; if (typeof module"))
            d = pg.evaluate("() => window.__x.collect()")
            self.assertIn("أهلاً", d["text"])
            refs = {e["text"] or e["type"]: e["ref"] for e in d["elements"]}
            name_ref = next(e["ref"] for e in d["elements"] if e["text"] == "الاسم")
            pw_ref = next(e["ref"] for e in d["elements"] if e["type"] == "password")
            self.assertFalse(pg.evaluate("(r) => window.__x.type(r, 'x', false)", pw_ref)["ok"])
            self.assertTrue(pg.evaluate("(r) => window.__x.type(r, 'ونبا', false)", name_ref)["ok"])
            self.assertEqual(pg.input_value("#n"), "ونبا")
            self.assertTrue(pg.evaluate("(r) => window.__x.click(r)", refs["تحية"])["ok"])
            self.assertEqual(pg.inner_text("#o"), "ضغط")
            self.assertTrue(pg.evaluate("(r) => window.__x.type(r, 'ونبا2', true)", name_ref)["ok"])
            self.assertEqual(pg.inner_text("#o"), "أُرسل ونبا2")
            info = pg.evaluate("(r) => window.__x.info(r)", refs["إرسال"])
            self.assertEqual(info["type"], "submit")
            b.close()


if __name__ == "__main__":
    unittest.main()
