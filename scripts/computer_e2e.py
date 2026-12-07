"""Real-screen test of WONBA's visual computer control (no simulation): real screenshots, real text reading, real
mouse and keyboard input into a real program, a real file on disk checked at the end.

  python scripts/computer_e2e.py                 scripted steps chosen from what is on the screen (no model)
  python scripts/computer_e2e.py --live strong   the WONBA server's model chooses every step (needs internet)

Windows: Notepad -> type Arabic+English -> Ctrl+S -> Save As dialog -> file on the Desktop -> edit again -> Alt+F4
         -> the "save changes?" dialog appears -> Don't Save -> the file on disk still has only the saved text.
Linux (X11): a small page in a Chrome app window -> Save with an empty box shows an error -> type -> Save downloads
         the file and opens a popup window -> Close the popup -> the downloaded file is checked.
Writes every step's screenshot to shots/computer-<n>.jpg and a JSON report to shots/computer-report.json.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wonba.app import App  # noqa: E402
from wonba.control.computer import desktop_dir  # noqa: E402
from wonba.control.desktop import norm_text  # noqa: E402

SHOTS = ROOT / "shots"
PAGE = """<!doctype html><meta charset="utf-8"><title>WONBA Test Pad</title>
<body style="font:30px sans-serif;margin:30px">
<div>WONBA Test Pad</div>
<textarea id="t" rows="2" cols="24" style="font:30px sans-serif;display:block;margin:20px 0"></textarea>
<button id="save" style="font:30px sans-serif;padding:6px 24px">Save</button> <span id="st"></span>
<script>
document.getElementById('save').onclick = () => {
  const t = document.getElementById('t').value, st = document.getElementById('st');
  if (!t.trim()) { st.textContent = 'Error: nothing to save'; return; }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([t], {type: 'text/plain'})); a.download = 'wonba_e2e.txt'; a.click();
  st.textContent = 'Saved';
  const w = window.open('', 'popup', 'width=420,height=220,left=520,top=80');
  w.document.write('<title>Saved OK</title><body style="font:30px sans-serif"><p>File saved</p>' +
                   '<button onclick="window.close()" style="font:30px sans-serif">Close</button></body>');
};
</script>"""


def find(obs, *labels, role=None):
    for lab in labels:
        q = norm_text(lab)
        for e in obs["elements"]:
            if q in norm_text(e["label"]) and (role is None or e.get("role") == role):
                return e
    return None


def windows_plan(path: Path, text: str):
    """Steps chosen from the current screen (like a careful user), not fixed coordinates."""
    stage = {"n": 0}

    def plan(run, obs):
        n = stage["n"]
        stage["n"] += 1
        titles = " | ".join(w.get("title") or "" for w in obs["windows"])
        if n == 0:
            return {"action": "open_app", "app": "notepad", "expect": {"window": "Notepad"}}
        if n == 1:
            return {"action": "type", "text": text, "expect": {"text": "WONBA test 123"}}
        if n == 2:
            return {"action": "key", "keys": "ctrl+s", "expect": {"window": "Save"}}
        if n == 3:               # the file name box of the Save As dialog has focus with '*.txt' selected
            return {"action": "type", "text": str(path)}
        if n == 4:
            return {"action": "key", "keys": "enter", "expect": {"file": str(path), "file_contains": "WONBA test 123"}}
        if n == 5:
            return {"action": "type", "text": " and more", "expect": {"text": "and more"}}
        if n == 6:
            return {"action": "key", "keys": "alt+f4", "expect": {"text": "save"}}
        if n == 7:                # the 'Do you want to save changes' dialog: read its buttons from the screen
            b = find(obs, "Don't Save", "Don’t Save", "Do not save", "لا تحفظ", "عدم الحفظ")
            if b is None:
                return {"action": "fail", "summary": "no 'Don't Save' button found; windows: " + titles}
            return {"action": "click", "target": b["id"], "expect": {"gone": path.name}}
        return {"action": "done", "summary": "saved, then closed without saving the extra text",
                "expect": {"file": str(path), "file_contains": "WONBA test 123", "gone": path.name}}
    return plan


def linux_plan(path: Path, text: str):
    stage = {"n": 0}

    def plan(run, obs):
        n = stage["n"]
        stage["n"] += 1
        save = find(obs, "Save")
        if n == 0:
            if save is None:
                return {"action": "fail", "summary": "the Save button is not readable on the screen"}
            return {"action": "click", "target": save["id"], "expect": {"text": "Saved"}}     # empty box -> error
        if n == 1:
            err = [a for a in obs.get("alerts", []) if "error" in a.lower()]
            if not err:
                return {"action": "fail", "summary": "expected the error message to be noticed"}
            box = {"x": save["box"][0] + 150, "y": save["box"][1] - 70}                        # the text box above Save
            return {"action": "type", "target": box, "text": text, "expect": {"text": "WONBA works"}}
        if n == 2:
            return {"action": "click", "target": save["id"], "expect": {"window": "Saved OK", "file": str(path)}}
        if n == 3:
            close = find(obs, "Close")
            if close is None:
                return {"action": "fail", "summary": "the popup's Close button is not readable"}
            return {"action": "click", "target": close["id"], "expect": {"gone": "Saved OK"}}
        return {"action": "done", "summary": "typed, saved (downloaded) and closed the popup",
                "expect": {"file": str(path), "file_contains": "WONBA works 123"}}
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", default="", help="a server level: the model chooses the steps")
    ap.add_argument("--mode", default="autonomous")
    ap.add_argument("--goal", default="")
    ap.add_argument("--tag", default="computer", help="prefix of the picture and report files in shots/")
    ap.add_argument("--budget", default="12", help="minutes before the run is stopped")
    ap.add_argument("--max-steps", default="")
    args = ap.parse_args()
    SHOTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="wonba-e2e-"))
    app = App(data_dir=tmp / "data", workspace=tmp / "ws")
    asked = []
    app.approvals.interactive = lambda req: (asked.append({"summary": req.summary, "categories": req.categories}) or True, "once")
    app.settings.data.setdefault("computer", {}).update({"step_delay": 0.8})
    procs = []
    if os.name == "nt":
        path = Path(desktop_dir()) / ("wonba_live.txt" if args.live else "wonba_e2e.txt")
        text = "WONBA test 123 مرحبا من وونبا"
        plan = None if args.live else windows_plan(path, text)
        goal = args.goal or (f"افتح المفكرة Notepad واكتب فيها: {text}\nثم احفظ الملف على سطح المكتب باسم {path.name} "
                             f"(المسار الكامل {path}) وتأكد أنه انحفظ، ثم أغلق المفكرة.")
    else:
        path = Path.home() / "Downloads" / "wonba_e2e.txt"
        text = "WONBA works 123"
        page = tmp / "pad.html"
        page.write_text(PAGE, encoding="utf-8")
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        procs.append(subprocess.Popen([chrome, "--no-sandbox", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                                       f"--user-data-dir={tmp / 'chrome'}", "--window-position=0,0", "--window-size=1000,700",
                                       "--force-device-scale-factor=1", f"--app=file://{page}"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(6)
        plan = None if args.live else linux_plan(path, text)
        goal = args.goal or f"In the 'WONBA Test Pad' window, type '{text}' into the text box, press Save, close the popup."
    for old in (path,):
        try:
            old.unlink()
        except FileNotFoundError:
            pass
    level = args.live
    if args.live:
        c = app.models.connect_cloud()
        print("cloud:", json.dumps(c, ensure_ascii=False), flush=True)
        if not c.get("ok"):
            sys.exit(2)
        if os.environ.get("WONBA_E2E_EMAIL"):          # a test account: its daily balance instead of the visitors' one
            li = app.models.cloud_login(os.environ["WONBA_E2E_EMAIL"], os.environ.get("WONBA_E2E_PASSWORD", ""))
            print("account:", json.dumps({k: li.get(k) for k in ("ok", "account", "unlimited", "error")}, ensure_ascii=False), flush=True)
    t0 = time.time()
    r = app.computer.start(goal, args.mode, level=level, planner=plan, approved=True,
                           max_steps=int(args.max_steps) if args.max_steps else (20 if args.live else 14))
    print("start:", json.dumps(r, ensure_ascii=False), flush=True)
    run = app.computer.runs[r["id"]]
    seen = 0
    while True:                       # live progress: every step printed and its picture kept as soon as it happens
        steps = run.get("steps", [])
        for s in steps[seen:]:
            got = app.pictures.get(s["shot"]) if s.get("shot") else None
            if got:
                (SHOTS / f"{args.tag}-{s['n']:02d}.jpg").write_bytes(got[0])
            print(f"[{time.time() - t0:6.1f}s] step {s['n']} (model {s.get('think_s')}s): {s['say']} -> {s['outcome']}"
                  + (f" | alerts: {s['alerts']}" if s.get("alerts") else "") + (f" | {s['thought']}" if s.get("thought") else ""),
                  flush=True)
        seen = len(steps)
        if run.get("status") not in ("running", "starting", "paused"):
            break
        if time.time() - t0 > float(args.budget) * 60:
            print(f"budget of {args.budget} min used up: stopping", flush=True)
            app.computer.stop(run["id"])
            th = run.get("_thread")
            if th is not None:
                th.join(60)
            break
        time.sleep(2)
    report = {"platform": app.platform, "live": args.live, "goal": goal, "status": run["status"], "result": run["result"],
              "seconds": round(time.time() - t0, 1), "file": str(path), "file_exists": path.exists(),
              "file_text": path.read_text(encoding="utf-8-sig", errors="replace")[:300] if path.exists() else None,
              "approvals_asked": asked, "vision_error": run.get("vision_error"),
              "steps": [{"n": s["n"], "say": s["say"], "outcome": s["outcome"], "alerts": s["alerts"],
                         "thought": s.get("thought", ""), "think_s": s.get("think_s")} for s in run["steps"]]}
    (SHOTS / f"{args.tag}-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    for p in procs:
        p.terminate()
    app.close()
    ok = run["status"] == "done" and path.exists()
    if not args.live and os.name == "nt":
        ok = ok and "and more" not in report["file_text"]
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
