"""Visual computer control: look at the real screen, choose ONE action, do it with the real mouse and keyboard,
look again, check that the expected change really happened, and recover when it did not.

One step:  observe (screenshot + windows + accessibility elements + text read from the screen, numbered)
        -> choose an action (the model, or a planner given by code)
        -> approval by mode -> do it through the normal tools (real operating-system input, audited)
        -> capture again -> verify (expected text / window / file, and "did anything change at all")
        -> recover when nothing happened (look again after a pause, then another method) -> next step.

Modes:
  assist      every step is shown first and waits for the user's yes
  supervised  ordinary steps run; sensitive ones (send, buy, delete, install, system settings, closing windows) ask
  autonomous  the user approves the workflow once (its ordinary permissions are granted for this run only);
              sensitive steps still ask one by one and blocked ones stay blocked.

Runs are saved after every step (data/computer/<id>.json), so a run survives a restart as 'interrupted'
and can be resumed with its history.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

from ..agent.tools import Tool, ToolContext
from ..core.risk import Assessment
from .desktop import norm_text
from ..agent.budget import plan as task_budget

MODES = ("assist", "supervised", "autonomous")
ACTIONS = ("click", "double_click", "right_click", "move", "drag", "scroll", "type", "key", "focus_window",
           "close_window", "open_app", "wait", "done", "fail")
POINT_ACTIONS = {"click", "double_click", "right_click", "move"}
NEEDS_CHANGE = {"click", "double_click", "right_click", "type", "key", "drag", "scroll", "open_app",
                "close_window", "focus_window"}
FINAL = {"done", "done_unverified", "failed", "blocked", "stopped"}
MAX_ELEMENTS = 110
MAX_FAILS = 4
# "ask"-level permissions an approved autonomous run may use without asking again (never the per-action ones)
AUTONOMOUS_GRANTS = ("ui_control", "execute", "process_control", "write_outside", "network")

# Words on the thing being clicked that make a step sensitive (matched on folded text: no hamza, ة -> ه).
SENSITIVE = [
    ("purchase", r"\b(buy|pay|checkout|place order|purchase|subscribe|order now)\b|\b(شراء|اشتر|اشتري|ادفع|الدفع|دفع|"
                 r"اتمام الطلب|اكمال الشراء|اطلب الان|اشترك)\b"),
    ("network_send", r"\b(send|submit|post|publish|reply|tweet|share)\b|\b(ارسال|ارسل|نشر|انشر|مشاركه|شارك|"
                     r"تقديم|قدم|ارسل الان)\b"),
    ("delete", r"\b(delete|remove|erase|trash|discard|uninstall|format|empty recycle bin)\b|"
               r"\b(حذف|احذف|مسح|امسح|ازاله|ازل|تفريغ|الغاء التثبيت)\b"),
    ("install", r"\b(install|setup|update now|upgrade now)\b|\b(تثبيت|ثبت|حدث الان)\b"),
    ("system_change", r"\b(registry|regedit|turn off firewall|disable antivirus|factory reset)\b|"
                      r"\b(سجل النظام|ايقاف جدار الحمايه|ضبط المصنع)\b"),
]
# a "Yes/OK" on a dialog that asks to replace or delete something is as sensitive as the deletion itself
CONFIRM_WORDS = r"\s*(yes|ok|replace|overwrite|delete|enter|نعم|موافق|استبدال|حذف)\s*"
REPLACE_WORDS = r"already exists|do you want to replace|overwrite|موجود بالفعل|هل تريد استبدال|استبداله|الكتابه فوق"
DELETE_CONFIRM = r"are you sure you want to (permanently )?delete|delete \d+ items|هل تريد بالتاكيد حذف|حذف نهائي"
ERROR_WORDS = re.compile(r"\b(error|failed|failure|exception|not responding|warning|denied|cannot|can't|unable|"
                         r"invalid|crash)\b|\b(خطا|فشل|تحذير|لا يستجيب|مرفوض|تعذر|غير صالح|لا يمكن)\b", re.I)

SYSTEM = """You operate a real computer through its screen, one small step at a time.
Each turn you get the user's goal, the steps so far with their results, and the current screen: active window,
open windows, alerts, and a numbered list of things on the screen:
  [id] ui Role "label" (x1,y1,x2,y2)   = an accessibility element (most reliable)
  [id] text "label" (x1,y1,x2,y2)      = text read from the screen picture
You may also get a screenshot with the same numbers drawn on it.

Reply with ONE JSON object only, no other text:
{"thought": "<one short sentence>", "action": "<action>", ...fields..., "expect": {...}}
Actions and fields:
- click | double_click | right_click | move: "target" = an id from the list (best), or {"x":..,"y":..} in screen
  pixels, or the visible text to click (string).
- drag: "target" and "to" (id or {"x","y"}).   scroll: "amount" (positive = up, negative = down), optional "target".
- type: "text"; optional "target" to click first; "replace": true selects all the field's text first so the
  typed text replaces it.   key: "keys", e.g. "enter", "ctrl+s", "ctrl+a", "alt+f4", "tab", "escape" (shortcuts always
  go in a key action, never in type).
- Write a target id as a plain number: "target": 5 (not "[5]").
- focus_window | close_window: "window" = part of the window title.
- open_app: "app" = a program name (notepad, calc, excel, winword, powerpnt, chrome, msedge, code, explorer, mspaint).
- wait: "seconds" (max 10).
- done: "summary" of what was achieved, plus "expect" proving it on screen or on disk.
- fail: "summary" of why it cannot be done (in the user's language).
"expect" (give it on every step): what must be true after the step, any of
  {"text": "text that must be visible", "window": "part of a window title", "gone": "text or window that must disappear",
   "file": "full path that must exist", "file_contains": "text that must be inside that file"}
Rules:
- After each step you see the new screen. Prefer element ids over coordinates. Keyboard shortcuts are often the most
  reliable (ctrl+s save, ctrl+a select all, alt+f4 close, win+d desktop).
- Before typing, make sure the right field has focus (give "target", or click it first).
- If an alert reports a new dialog or an error, read it and deal with it first.
- If a step had no visible effect, do not repeat it blindly: try another way.
- Never type passwords or secret codes. Never try to get around a permission prompt; if a step was denied, find
  another way or fail.
- Say done only when the screen or a file check proves the goal is complete. Write summaries in the user's language."""


# The short form for models trained on WONBA's own steps (they already know the format).
SYSTEM_COMPACT = """You operate a real computer one step at a time. Reply with ONE JSON object: {"thought", "action", ...,
"expect"}. Actions: click/double_click/right_click/move (target), drag (target, to), scroll (amount), type (text,
target?, replace?), key (keys), focus_window/close_window (window), open_app (app), wait (seconds), done (summary,
expect), fail (summary). Targets are element ids (numbers). Never type passwords."""


_SEEDS: list | None = None
_WORDS = re.compile(r"[a-z\u0621-\u064a][a-z\u0621-\u064a_]{2,}")      # words, not the coordinates


def seed_examples() -> list:
    """Proven example steps shipped with WONBA (screen_examples.jsonl: [user, assistant] pairs, all situations)."""
    global _SEEDS
    if _SEEDS is None:
        try:
            text = Path(__file__).with_name("screen_examples.jsonl").read_text(encoding="utf-8")
            _SEEDS = [json.loads(line) for line in text.splitlines() if line.strip()]
        except Exception:  # noqa: BLE001
            _SEEDS = []
    return _SEEDS


def _words(text: str) -> set:
    return set(_WORDS.findall(norm_text(text)))


def pick_examples(prompt: str, pool: list, k: int = 3) -> list:
    """The k examples most like this step (words of the goal and the screen), at most one per kind of situation,
    as [user, assistant] pairs. Steps proven on this computer win ties over the shipped ones."""
    if k <= 0 or not pool:
        return []
    def parts(t: str):                       # the screen and the steps so far decide the next step more than the goal
        goal, _, state = t.partition("Steps so far:")
        return _words(goal), _words(state)

    def jac(a: set, b: set) -> float:
        return len(a & b) / max(1, len(a | b))

    want_goal, want_state = parts(prompt)
    scored = []
    for ex in pool:
        msgs = [m for m in ex.get("messages", []) if m.get("role") in ("user", "assistant")]
        if len(msgs) < 2 or msgs[0]["content"] == prompt:
            continue
        g, st = parts(msgs[0]["content"])
        score = 0.3 * jac(want_goal, g) + 0.7 * jac(want_state, st) + (0.03 if ex.get("source") == "real" else 0.0)
        try:
            kind = ex.get("scenario") or json.loads(msgs[1]["content"]).get("action", "")
        except ValueError:
            kind = ""
        scored.append((score, kind, msgs[:2]))
    scored.sort(key=lambda x: -x[0])
    out, kinds = [], set()
    for score, kind, msgs in scored:
        if kind in kinds:
            continue
        kinds.add(kind)
        out.append(msgs)
        if len(out) >= k:
            break
    return out


def planner_text(goal: str, mode: str, step: int, max_steps: int, history: str, note: str, screen: str) -> str:
    """The text the model reads for one step (the same function builds the training examples)."""
    text = f"Goal: {goal}\nMode: {mode}. Step {step} of at most {max_steps}.\nSteps so far:\n{history}\n"
    if note:
        text += f"Note: {note}\n"
    return text + "\nCurrent screen:\n" + screen


def _jpeg(img, width: int = 1280, quality: int = 70) -> bytes:
    im = img.convert("RGB")
    if im.width > width:
        im = im.resize((width, max(1, int(im.height * width / im.width))))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _virtual_origin() -> tuple[int, int]:
    """Top-left of the whole desktop (Windows: can be negative with a monitor left/above the main one)."""
    if os.name != "nt":
        return 0, 0
    try:
        import ctypes
        m = ctypes.windll.user32.GetSystemMetrics
        return int(m(76)), int(m(77))       # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
    except Exception:  # noqa: BLE001
        return 0, 0


def _phrases(words: list, min_conf: float = 35) -> list:
    """OCR words -> clickable phrases. Words are put in rows by their position (not by the OCR engine's line ids,
    which sparse-text reading splits apart), then a row is cut where the gap is wide (separate buttons and menus)."""
    ws = [w for w in words if w.get("conf", 100) >= min_conf and w.get("text", "").strip()]
    ws.sort(key=lambda q: (q["y"] + q["h"] / 2, q["x"]))
    rows: list[list] = []
    for w in ws:
        cy = w["y"] + w["h"] / 2
        for row in rows:
            ry1, ry2 = min(q["y"] for q in row), max(q["y"] + q["h"] for q in row)
            if ry1 - 2 <= cy <= ry2 + 2 and abs(w["h"] - row[0]["h"]) <= max(row[0]["h"], w["h"]) * 0.6:
                row.append(w)
                break
        else:
            rows.append([w])
    res = []
    for row in rows:
        row.sort(key=lambda q: q["x"])
        h = sum(q["h"] for q in row) / len(row)
        segs, cur = [], [row[0]]
        for q in row[1:]:
            prev = cur[-1]
            if q["x"] - (prev["x"] + prev["w"]) > max(12.0, 0.9 * h):
                segs.append(cur)
                cur = [q]
            else:
                cur.append(q)
        segs.append(cur)
        for seg in segs:
            text = " ".join(q["text"] for q in seg).strip()
            if len(text) == 1 and not text.isalnum():
                continue
            x1, y1 = min(q["x"] for q in seg), min(q["y"] for q in seg)
            x2, y2 = max(q["x"] + q["w"] for q in seg), max(q["y"] + q["h"] for q in seg)
            res.append({"text": text, "box": [x1, y1, x2, y2], "conf": round(sum(q["conf"] for q in seg) / len(seg), 1)})
    res.sort(key=lambda r: (r["box"][1] // 10, r["box"][0]))
    return res


def _overlap(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1
    return inter / small


def parse_action(text: str) -> dict | None:
    """The first JSON object in a model reply that names a known action."""
    dec = json.JSONDecoder()
    s = text or ""
    for i, ch in enumerate(s):
        if ch != "{":
            continue
        try:
            obj, _ = dec.raw_decode(s[i:])
        except ValueError:
            continue
        if isinstance(obj, dict) and str(obj.get("action", "")).lower() in ACTIONS:
            obj["action"] = str(obj["action"]).lower()
            return obj
    return None


def desktop_dir() -> str:
    """The user's real Desktop folder (on Windows it can be moved, e.g. into OneDrive)."""
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(520)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:  # noqa: BLE001
            pass
    return str(Path.home() / "Desktop")


def expand_path(p: str) -> str:
    p = (p or "").strip().strip('"')
    p = re.sub(r"^(~[/\\]|%USERPROFILE%[/\\])?(desktop|سطح المكتب)(?=$|[/\\])", lambda m: desktop_dir(), p, flags=re.I)
    return os.path.expandvars(os.path.expanduser(p))


class ComputerUse:
    def __init__(self, app):
        self.app = app
        self.dir = app.settings.sub("computer")
        self.runs: dict[str, dict] = {}
        self._lock = threading.RLock()
        self._no_vision: set = set()
        for f in sorted(self.dir.glob("cu-*.json"))[-50:]:
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if r.get("status") in ("running", "paused", "starting"):
                r["status"] = "interrupted"
            self.runs[r["id"]] = r

    # ------------------------------------------------------------------ settings
    def _cfg(self, key, default):
        v = self.app.settings.get(f"computer.{key}", default)
        return default if v is None else v

    def capabilities(self) -> dict:
        d = getattr(self.app, "desktop", None)
        out = {"platform": self.app.platform, "modes": list(MODES), "screen": False, "ui_automation": os.name == "nt",
               "ocr": False, "model": self._llm(None) is not None}
        if d is not None:
            try:
                d._pg()
                out["screen"] = True
            except Exception as e:  # noqa: BLE001
                out["screen_error"] = str(e)
            out["ocr"] = bool(os.name == "nt" or d._tesseract_langs())
        return out

    # ------------------------------------------------------------------ observation
    def observe(self, prev: dict | None = None, with_ocr: bool = True) -> dict:
        from PIL import Image
        desk = self.app.desktop
        shot = desk.screenshot()
        img = Image.open(shot["path"])
        img.load()
        fg = desk.foreground() or {}
        try:
            wins = [{"title": w.get("title", "")[:100], "handle": w.get("handle"), "process": w.get("process", ""),
                     "rect": w.get("rect"), "state": w.get("state", "normal")} for w in desk.window_list(30)["windows"]]
        except Exception as e:  # noqa: BLE001
            wins = [{"title": f"(window list unavailable: {e})"[:100], "handle": 0}]
        elements, errors = [], {}
        if os.name == "nt":
            try:
                t = desk.ui_tree(depth=7, max_elements=170)
                for it in t.get("items", []):
                    r = it["rect"]
                    if r[2] - r[0] < 4 or r[3] - r[1] < 4 or (not it["name"] and it["type"] not in ("Edit", "Document", "ComboBox")):
                        continue
                    elements.append({"src": "ui", "ref": it["ref"], "role": it["type"], "label": it["name"], "box": r,
                                     "enabled": it["enabled"], "password": it.get("password", False)})
            except Exception as e:  # noqa: BLE001
                errors["ui"] = str(e)[:200]
        ocr_text = ""
        if with_ocr:
            try:
                res = desk.ocr(shot["path"], psm=11)        # sparse text: finds button and menu labels best
                ox, oy = _virtual_origin()
                for ph in _phrases(res["words"]):
                    box = [ph["box"][0] + ox, ph["box"][1] + oy, ph["box"][2] + ox, ph["box"][3] + oy]
                    nt = norm_text(ph["text"])
                    if any(_overlap(box, e["box"]) > 0.5 and (nt in norm_text(e["label"]) or norm_text(e["label"]) in nt)
                           for e in elements if e["label"]):
                        continue
                    elements.append({"src": "text", "role": "text", "label": ph["text"], "box": box})
                ocr_text = res.get("text", "")
            except Exception as e:  # noqa: BLE001
                errors["ocr"] = str(e)[:200]
        focused = desk.focused_text() if hasattr(desk, "focused_text") else None
        elements = elements[:MAX_ELEMENTS]
        for i, e in enumerate(elements, 1):
            e["id"] = i
            e["center"] = [(e["box"][0] + e["box"][2]) // 2, (e["box"][1] + e["box"][3]) // 2]
        obs = {"t": time.time(), "shot": shot["path"], "size": [img.width, img.height],
               "foreground": {k: fg.get(k) for k in ("title", "process", "handle")}, "windows": wins,
               "elements": elements, "ocr_text": ocr_text[:5000], "errors": errors, "focused_text": (focused or "")[:4000],
               "_img": img, "_thumb": img.convert("L").resize((640, max(1, int(img.height * 640 / img.width))))}
        obs["change"] = self._change(prev, obs) if prev else {}
        obs["alerts"] = self._alerts(prev, obs)
        return obs

    @staticmethod
    def _change(prev: dict, obs: dict) -> dict:
        out = {"pixels": 0, "ratio": 0.0}
        try:
            from PIL import ImageChops
            a, b = prev["_thumb"], obs["_thumb"]
            if a.size == b.size:
                diff = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)
                n = diff.histogram()[255]
                out = {"pixels": n, "ratio": round(n / (a.size[0] * a.size[1]), 4)}
            else:
                out = {"pixels": -1, "ratio": 1.0}
        except Exception:  # noqa: BLE001
            pass
        before = {w.get("handle"): w.get("title") for w in prev.get("windows", [])}
        after = {w.get("handle"): w.get("title") for w in obs.get("windows", [])}
        out["new_windows"] = [t for h, t in after.items() if h not in before and t]
        out["closed_windows"] = [t for h, t in before.items() if h not in after and t]
        out["foreground_changed"] = (prev.get("foreground", {}).get("handle") != obs.get("foreground", {}).get("handle")
                                     or prev.get("foreground", {}).get("title") != obs.get("foreground", {}).get("title"))
        out["changed"] = out["pixels"] > 25 or out["pixels"] < 0 or bool(out["new_windows"] or out["closed_windows"]
                                                                         or out["foreground_changed"])
        return out

    @staticmethod
    def _alerts(prev: dict | None, obs: dict) -> list:
        al = []
        ch = obs.get("change") or {}
        for t in ch.get("new_windows", [])[:4]:
            al.append(f"new window appeared: {t!r}")
        fg = obs.get("foreground") or {}
        if ch.get("foreground_changed") and fg.get("title"):
            al.append(f"active window is now {fg.get('title')!r}")
        old = set(norm_text(prev.get("ocr_text", "")).split("\n")) if prev else set()
        fresh = [ln for ln in obs.get("ocr_text", "").split("\n") if ln.strip() and norm_text(ln) not in old]
        for ln in fresh:
            if ERROR_WORDS.search(norm_text(ln)):
                al.append(f"possible error message on screen: {ln.strip()[:120]!r}")
                if len(al) > 6:
                    break
        for w in obs.get("windows", []):
            if ERROR_WORDS.search(norm_text(w.get("title") or "")) and f"{w.get('title')!r}" not in " ".join(al):
                al.append(f"window title mentions a problem: {w.get('title')!r}")
        if obs.get("errors"):
            al.append("screen reading problems: " + "; ".join(f"{k}: {v}" for k, v in obs["errors"].items()))
        return al[:8]

    def describe(self, obs: dict) -> str:
        fg = obs["foreground"]
        lines = [f"Screen {obs['size'][0]}x{obs['size'][1]}. Active window: {fg.get('title') or '(none)'!r}"
                 f" [{fg.get('process') or '?'}]"]
        lines.append("Open windows: " + "; ".join(f"{w['title'] or '(untitled)'!r}" + ("" if w.get("state") in (None, "normal") else f" ({w['state']})")
                                                 for w in obs["windows"][:20]))
        ch = obs.get("change") or {}
        if ch:
            bits = [f"{ch.get('ratio', 0) * 100:.2f}% of the screen changed"]
            if ch.get("new_windows"):
                bits.append("new windows: " + ", ".join(map(repr, ch["new_windows"])))
            if ch.get("closed_windows"):
                bits.append("closed windows: " + ", ".join(map(repr, ch["closed_windows"])))
            lines.append("Since the last step: " + "; ".join(bits))
        if obs.get("alerts"):
            lines.append("Alerts:\n" + "\n".join("- " + a for a in obs["alerts"]))
        if obs.get("focused_text"):
            ft = obs["focused_text"]
            lines.append(f"Text in the focused field ({len(ft)} chars): {ft[:400]!r}" + (" ..." if len(ft) > 400 else ""))
        lines.append("Things on the screen:")
        for e in obs["elements"]:
            b = e["box"]
            flag = "" if e.get("enabled", True) else " disabled"
            flag += " password-field" if e.get("password") else ""
            lines.append(f"[{e['id']}] {e['src']}{' ' + e['role'] if e['src'] == 'ui' else ''} \"{e['label'][:80]}\""
                         f" ({b[0]},{b[1]},{b[2]},{b[3]}){flag}")
        if not obs["elements"]:
            lines.append("(nothing could be read; use keyboard shortcuts or wait)")
        return "\n".join(lines)

    def annotated(self, obs: dict, width: int = 1280) -> bytes:
        """The screenshot with each element's number drawn on it (for models that can see pictures)."""
        from PIL import ImageDraw
        img = obs["_img"].convert("RGB")
        d = ImageDraw.Draw(img)
        ox, oy = _virtual_origin()
        for e in obs["elements"]:
            x1, y1, x2, y2 = e["box"][0] - ox, e["box"][1] - oy, e["box"][2] - ox, e["box"][3] - oy
            col = (220, 30, 30) if e["src"] == "ui" else (20, 110, 230)
            d.rectangle([x1, y1, x2, y2], outline=col, width=2)
            tag = str(e["id"])
            d.rectangle([x1, max(0, y1 - 14), x1 + 8 * len(tag) + 4, max(14, y1)], fill=col)
            d.text((x1 + 2, max(0, y1 - 13)), tag, fill=(255, 255, 255))
        return _jpeg(img, width)

    # ------------------------------------------------------------------ runs
    def start(self, goal: str, mode: str | None = None, level: str = "", max_steps: int | None = None,
              approved: bool = False, planner=None, wait: bool = False, timeout: float = 3600) -> dict:
        goal = (goal or "").strip()
        if not goal:
            return {"ok": False, "error": "empty goal"}
        mode = (mode or self._cfg("mode", "supervised")).lower()
        if mode not in MODES:
            return {"ok": False, "error": f"mode must be one of {', '.join(MODES)}"}
        rid = "cu-" + time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]
        budget = task_budget(goal, self.app.settings)          # "for 8 hours" = a time budget instead of the step limit
        run = {"id": rid, "goal": goal, "mode": mode, "level": level, "status": "starting", "created": time.time(),
               "max_steps": int(max_steps or (budget["max_steps"] if budget["long"] else self._cfg("max_steps", 40))),
               "deadline": budget["deadline"], "hours": budget["hours"], "steps": [], "result": "",
               "fails": 0, "vision": str(self._cfg("vision", "auto"))}
        with self._lock:
            self.runs[rid] = run
        run["_gate"] = threading.Event()
        run["_gate"].set()
        run["_planner"] = planner
        self._save(run)
        return self._launch(run, approved, wait, timeout)

    def resume(self, rid: str, approved: bool = False, wait: bool = False, timeout: float = 3600) -> dict:
        run = self.runs.get(rid)
        if run is None:
            return {"ok": False, "error": "unknown run"}
        if run.get("status") == "paused":
            run["_gate"].set()
            run["status"] = "running"
            self._event(run)
            return {"ok": True, "id": rid, "status": "running"}
        if run.get("status") not in ("interrupted", "blocked", "failed", "stopped"):
            return {"ok": False, "error": f"run is {run.get('status')}"}
        run["fails"] = 0
        run["_gate"] = threading.Event()
        run["_gate"].set()
        run.pop("_stop", None)
        return self._launch(run, approved, wait, timeout)

    def _launch(self, run, approved, wait, timeout) -> dict:
        task = "cu:" + run["id"]
        if run["mode"] != "assist":
            cats = ["ui_control"] if run["mode"] == "supervised" else list(AUTONOMOUS_GRANTS)
            if not approved:
                text = ("التحكم بالماوس والكيبورد لتنفيذ: " if run["mode"] == "supervised" else
                        "تنفيذ ذاتي كامل (الخطوات الحساسة ستسألك) لـ: ") + run["goal"][:300]
                dec = self.app.approvals.request("computer_task", Assessment(set(cats), [f"mode: {run['mode']}"]), text,
                                                 {"goal": run["goal"], "mode": run["mode"]}, task)
                if not dec.approved:
                    run["status"], run["result"] = "stopped", f"not approved: {dec.reason or dec.mode}"
                    self._save(run)
                    self._event(run)
                    return {"ok": False, "id": run["id"], "status": run["status"], "error": run["result"]}
            run["granted"] = self.app.approvals.grant(task, cats)
        run["status"] = "running"
        self._save(run)
        self._event(run)
        th = threading.Thread(target=self._loop, args=(run,), daemon=True, name="wonba-computer")
        run["_thread"] = th
        th.start()
        if wait:
            th.join(timeout)
            return self.report(run["id"])
        return {"ok": True, "id": run["id"], "status": run["status"], "mode": run["mode"]}

    def pause(self, rid: str) -> dict:
        run = self.runs.get(rid)
        if run is None or run.get("status") != "running":
            return {"ok": False, "error": "not running"}
        run["_gate"].clear()
        run["status"] = "paused"
        self._save(run)
        self._event(run)
        return {"ok": True, "id": rid, "status": "paused"}

    def stop(self, rid: str) -> dict:
        run = self.runs.get(rid)
        if run is None:
            return {"ok": False, "error": "unknown run"}
        run["_stop"] = True
        if "_gate" in run:
            run["_gate"].set()
        self.app.approvals.cancel_task("cu:" + rid, "stopped by user")
        if run.get("status") not in FINAL and not (run.get("_thread") and run["_thread"].is_alive()):
            run["status"] = "stopped"
            self._save(run)
            self._event(run)
        return {"ok": True, "id": rid}

    def list(self, limit: int = 20) -> list:
        rs = sorted(self.runs.values(), key=lambda r: r.get("created", 0), reverse=True)[:limit]
        return [{k: r.get(k) for k in ("id", "goal", "mode", "status", "created", "result")} | {"steps": len(r.get("steps", []))}
                for r in rs]

    def get(self, rid: str) -> dict | None:
        r = self.runs.get(rid)
        return self._public(r) if r else None

    def report(self, rid: str) -> dict:
        r = self.runs.get(rid)
        if r is None:
            return {"ok": False, "error": "unknown run"}
        steps = r.get("steps", [])
        return {"ok": r["status"] == "done", "id": rid,
                **({} if r["status"] == "done" else {"error": f"{r['status']}: {r.get('result', '')}"}), "status": r["status"], "goal": r["goal"], "mode": r["mode"],
                "result": r.get("result", ""), "steps": len(steps),
                "verified_steps": sum(1 for s in steps if (s.get("verify") or {}).get("ok")),
                "last_screenshot": steps[-1].get("shot") if steps else None,
                "log": [f"{s['n']}. {s['say']} -> {s['outcome']}" for s in steps[-12:]]}

    # ------------------------------------------------------------------ the loop
    def _loop(self, run):
        task = "cu:" + run["id"]
        ctx = ToolContext(self.app, task_id=task, extra={"assess_extra": self._assess_hook(run),
                                                         "summary_prefix": "🖥️ "})
        obs, fresh = None, False
        try:
            while True:
                run["_gate"].wait()
                if run.get("_stop") or self.app.stop.stopped:
                    return self._end(run, "stopped", "stopped by user" if run.get("_stop") else "emergency stop")
                if len(run["steps"]) >= run["max_steps"]:
                    return self._end(run, "blocked", f"reached the step limit ({run['max_steps']}) before the goal was proven")
                if run.get("deadline") and time.time() >= run["deadline"]:
                    return self._end(run, "blocked", f"the time budget ({run['hours']:g} hours) ended before the goal was proven")
                if not fresh or time.time() - obs["t"] > 4:
                    obs = self.observe(obs)
                fresh = False
                t_plan = time.time()
                try:
                    act = self._plan(run, obs)
                    run["_think_s"] = round(time.time() - t_plan, 1)
                except Exception as e:  # noqa: BLE001
                    run["_think_s"] = round(time.time() - t_plan, 1)
                    run["fails"] += 1
                    self._record(run, {"action": "think"}, obs, None, {"ok": False, "error": f"model: {e}"}, None, "")
                    if run["fails"] >= MAX_FAILS:
                        return self._end(run, "blocked", f"the model could not choose a step: {e}")
                    time.sleep(2)
                    continue
                fresh = True
                if act is None:
                    run["fails"] += 1
                    self._record(run, {"action": "think"}, obs, None, {"ok": False, "error": "no valid action in the reply"}, None, "")
                    if run["fails"] >= MAX_FAILS:
                        return self._end(run, "blocked", "the model did not answer with a valid step")
                    continue
                a = act["action"]
                if a == "fail":
                    self._record(run, act, obs, obs, {"ok": True}, None, "")
                    return self._end(run, "failed", str(act.get("summary") or act.get("thought") or "the goal cannot be done"))
                if a == "done":
                    ver = self._verify(act, obs, obs, final=True)
                    self._record(run, act, obs, obs, {"ok": True}, ver, "")
                    if ver["ok"] is True:
                        return self._end(run, "done", str(act.get("summary") or "done"))
                    if ver["ok"] is None:
                        return self._end(run, "done_unverified", str(act.get("summary") or "done") +
                                         " (no check could prove it)")
                    run["fails"] += 1
                    run["note"] = "The 'done' check failed: " + "; ".join(c["what"] for c in ver["checks"] if not c["ok"])
                    if run["fails"] >= MAX_FAILS:
                        return self._end(run, "blocked", run["note"])
                    continue
                ctx.extra["summary_prefix"] = f"🖥️ {self._say(act)} — "
                res = self._do(run, act, obs, ctx)
                time.sleep(float(self._cfg("step_delay", 0.6)) + (0.8 if a == "open_app" else 0))
                after = self.observe(obs)
                ver = self._verify(act, obs, after) if res.get("ok") else None
                how = ""
                if res.get("ok") and ver and ver["ok"] is False:
                    after, ver, how = self._recover(run, act, obs, after, ver, ctx)
                self._record(run, act, obs, after, res, ver, how)
                obs, fresh = after, True
                good = res.get("ok") and (ver is None or ver["ok"] is not False)
                if res.get("status") in ("blocked", "denied"):
                    run["note"] = f"Step {a} was {res['status']}: {res.get('error')}. Do not try to get around it."
                run["fails"] = 0 if good else run["fails"] + 1
                if run["fails"] >= MAX_FAILS:
                    return self._end(run, "blocked", f"{MAX_FAILS} steps in a row did not work; last: {res.get('error') or 'no visible effect'}")
        except Exception as e:  # noqa: BLE001
            return self._end(run, "stopped" if self.app.stop.stopped else "failed", f"{type(e).__name__}: {e}")

    # ------------------------------------------------------------------ choosing a step
    def _llm(self, run):
        lv = (run or {}).get("level") or ""
        models = getattr(self.app, "models", None)
        if lv and models is not None:
            try:
                cl = models.client("chat", level=lv)
                if cl is not None:
                    try:                                   # a fresh client per run: one step never waits > 150 s
                        cl.timeout = min(float(getattr(cl, "timeout", 150) or 150), 150.0)
                    except Exception:  # noqa: BLE001
                        pass
                    return cl
            except Exception:  # noqa: BLE001
                pass
        return getattr(self.app, "llm", None)

    def _vision_ok(self, llm, key: str) -> bool:
        """Can this model really read a picture? Asked once with a generated number (cached for 3 days), because a
        model that cannot see may still answer confidently - and a wrong picture reading is worse than none."""
        f = self.dir / "vision.json"
        try:
            cache = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        except Exception:  # noqa: BLE001
            cache = {}
        hit = cache.get(key)
        if hit and time.time() - hit.get("t", 0) < 3 * 86400:
            return bool(hit.get("ok"))
        from PIL import Image, ImageDraw
        import random
        n = str(random.randint(1000, 9999))
        small = Image.new("RGB", (60, 20), "white")
        ImageDraw.Draw(small).text((6, 4), n, fill="black")
        img = small.resize((360, 120), Image.NEAREST)
        url = "data:image/jpeg;base64," + base64.b64encode(_jpeg(img, 360, 90)).decode()
        ok = False
        try:
            res = llm.chat([{"role": "user", "content": [
                {"type": "text", "text": "What number is written in this picture? Answer with the number only."},
                {"type": "image_url", "image_url": {"url": url}}]}], temperature=0.0, max_tokens=50)
            ok = n in (res.content or "")
        except Exception:  # noqa: BLE001
            ok = False
        cache[key] = {"ok": ok, "t": time.time()}
        try:
            f.write_text(json.dumps(cache), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        self.app.audit.record("vision_probe", model=key, ok=ok)
        if not ok:
            self._no_vision.add(key)
        return ok

    def _history(self, run) -> str:
        out = []
        for s in run["steps"][-10:]:
            out.append(f"{s['n']}. {s['say']} -> {s['outcome']}")
        return "\n".join(out) or "(no steps yet)"

    def _plan(self, run, obs) -> dict | None:
        if run.get("_planner") is not None:
            return run["_planner"](run, obs)
        llm = self._llm(run)
        if llm is None:
            raise RuntimeError("no model is connected")
        text = planner_text(run["goal"], run["mode"], len(run["steps"]) + 1, run["max_steps"], self._history(run),
                            run.pop("note", ""), self.describe(obs))
        key = getattr(llm, "model", "") or "default"
        compact = "wonba-tuned" in key.lower() or bool(self._cfg("compact_prompt", False))
        vmode = run.get("vision", "auto")
        use_img = not compact and (vmode == "on" or (vmode == "auto" and key not in self._no_vision and self._vision_ok(llm, key)))
        run["_prompt"] = text
        learned = ((self.app.settings.get("evolution.active", {}) or {}).get("prompt", {}) or {}).get("screen", "")
        msgs = [{"role": "system", "content": SYSTEM_COMPACT if compact else SYSTEM + ("\n" + learned if learned else "")}]
        n_ex = int(self._cfg("examples", 3) or 0)
        if n_ex and not compact:                     # teach by example: proven steps most like this one
            for pair in pick_examples(text, self._example_pool(), n_ex):
                msgs += [{"role": "user", "content": "(example)\n" + pair[0]["content"]}, dict(pair[1])]
        if use_img:
            url = "data:image/jpeg;base64," + base64.b64encode(self.annotated(obs)).decode()
            msgs.append({"role": "user", "content": [{"type": "text", "text": text},
                                                     {"type": "image_url", "image_url": {"url": url}}]})
        else:
            msgs.append({"role": "user", "content": text})
        try:
            res = llm.chat(msgs, temperature=0.1, max_tokens=900)
        except Exception as e:  # noqa: BLE001
            if not use_img or run.get("vision") == "on":
                raise
            self._no_vision.add(key)               # this model refused the picture: continue with text only
            msgs[-1] = {"role": "user", "content": text}
            res = llm.chat(msgs, temperature=0.1, max_tokens=900)
            run["vision_error"] = str(e)[:200]
        act = parse_action(res.content)
        if act is None:
            msgs += [{"role": "assistant", "content": (res.content or "")[:2000]},
                     {"role": "user", "content": "Reply with ONE JSON object only, with a valid \"action\"."}]
            act = parse_action(llm.chat(msgs, temperature=0.0, max_tokens=600).content)
        return act

    # ------------------------------------------------------------------ doing a step
    def _assess_hook(self, run):
        def hook(name, args):
            a = Assessment()
            if run["mode"] == "assist":
                a.add("assist_step", "assist mode: every step waits for your yes")
            label = norm_text(run.get("_label") or "")
            if label and name in ("mouse_click", "ui_click", "key_press", "mouse_drag"):
                for cat, rx in SENSITIVE:
                    if re.search(rx, label):
                        a.add(cat, f"the target says {run.get('_label')!r}")
            if name in ("mouse_click", "ui_click", "key_press") and re.fullmatch(CONFIRM_WORDS, label or "enter"):
                screen = norm_text(run.get("_screen") or "")
                if re.search(REPLACE_WORDS, screen):
                    a.add("destructive", "confirms replacing an existing file")
                elif re.search(DELETE_CONFIRM, screen):
                    a.add("delete", "confirms deleting")
            if run.get("_password") and name in ("keyboard_type", "ui_set_text"):
                a.add("credential", "the target is a password field")
            return a
        return hook

    def _element(self, target, obs):
        if isinstance(target, bool) or target is None:
            return None
        if isinstance(target, str):                     # models also write "[5]", "#5", "id 5", "element 5"
            m = re.fullmatch(r"\s*(?:\[\s*(\d+)\s*\]|#\s*(\d+)|(?:id|element|elem)\s*[:#]?\s*(\d+)|(\d+))\s*", target, re.I)
            if m:
                target = int(next(g for g in m.groups() if g))
        if isinstance(target, dict) and "id" in target and "x" not in target:
            target = target["id"]
        if isinstance(target, (int, float)):
            n = int(target)
            return next((e for e in obs["elements"] if e["id"] == n), None)
        if isinstance(target, str):
            q = norm_text(target)
            if not q:
                return None
            exact = [e for e in obs["elements"] if norm_text(e["label"]) == q]
            part = [e for e in obs["elements"] if q in norm_text(e["label"])]
            pool = exact or part
            if pool:
                pool.sort(key=lambda e: (e["src"] != "ui", len(e["label"])))
                return pool[0]
        return None

    def _point(self, target, obs):
        if isinstance(target, dict) and "x" in target and "y" in target:
            return (int(target["x"]), int(target["y"])), None
        el = self._element(target, obs)
        if el is not None:
            return tuple(el["center"]), el
        if isinstance(target, str) and target.strip():
            try:
                found = self.app.desktop.find_text(target, image=obs["shot"])
                if found["matches"]:
                    ox, oy = _virtual_origin()
                    cx, cy = found["matches"][0]["center"]
                    return (cx + ox, cy + oy), {"src": "text", "role": "text", "label": found["matches"][0]["text"],
                                                "box": found["matches"][0]["box"], "center": [cx + ox, cy + oy]}
            except Exception:  # noqa: BLE001
                pass
        return None, None

    def _tool(self, ctx, name, args) -> dict:
        out = self.app.executor.execute(name, args, ctx)
        return {"ok": out.ok, "status": out.status, "error": out.error, "tool": name, "approval": out.approval}

    def _do(self, run, act, obs, ctx) -> dict:
        a = act["action"]
        run["_screen"] = " ".join([obs.get("ocr_text", "")[:3000]] + [w.get("title") or "" for w in obs.get("windows", [])])
        if a == "type" and re.fullmatch(r"\s*((ctrl|control|alt|shift|win|cmd)\s*\+\s*)+[\w]+\s*|\s*(enter|tab|escape|esc)\s*",
                                        str(act.get("text") or ""), re.I):
            act["keys"] = str(act["text"]).strip().lower().replace(" ", "")   # a shortcut written as text:
            act["action"] = a = "key"                                          # press it, never type the words
            act.pop("text", None)
        run["_label"], run["_password"] = "", False
        if a == "wait":
            secs = max(0.2, min(float(act.get("seconds") or 1), 10.0))
            end = time.time() + secs
            while time.time() < end and not (run.get("_stop") or self.app.stop.stopped):
                time.sleep(0.2)
            return {"ok": True, "tool": "wait"}
        if a in POINT_ACTIONS or (a == "type" and act.get("target") is not None) or a == "drag":
            pt, el = self._point(act.get("target"), obs)
            if pt is None:
                return {"ok": False, "status": "error", "error": f"target not found on screen: {act.get('target')!r}"}
            run["_label"] = (el or {}).get("label") or (act.get("target") if isinstance(act.get("target"), str) else "")
            run["_password"] = bool((el or {}).get("password"))
            run["_el"] = el
            if a == "move":
                return self._tool(ctx, "mouse_move", {"x": pt[0], "y": pt[1]})
            if a == "drag":
                p2, _ = self._point(act.get("to"), obs)
                if p2 is None:
                    return {"ok": False, "status": "error", "error": f"drag destination not found: {act.get('to')!r}"}
                return self._tool(ctx, "mouse_drag", {"x1": pt[0], "y1": pt[1], "x2": p2[0], "y2": p2[1]})
            res = self._tool(ctx, "mouse_click", {"x": pt[0], "y": pt[1],
                                                  "button": "right" if a == "right_click" else "left",
                                                  "clicks": 2 if a == "double_click" else 1})
            if a != "type" or not res["ok"]:
                return res
            time.sleep(0.25)
        if a == "type":
            text = str(act.get("text") or "")
            if not text:
                return {"ok": False, "status": "invalid", "error": "nothing to type"}
            if act.get("replace"):                  # replace what the field holds instead of adding to it
                sel = self._tool(ctx, "key_press", {"keys": "command+a" if os.name != "nt" and sys.platform == "darwin" else "ctrl+a"})
                if not sel["ok"]:
                    return sel
                time.sleep(0.15)
            return self._tool(ctx, "keyboard_type", {"text": text})
        if a == "key":
            keys = str(act.get("keys") or "").strip()
            if not keys:
                return {"ok": False, "status": "invalid", "error": "no keys given"}
            fg = obs.get("foreground") or {}
            run["_label"] = fg.get("title") or "" if keys.lower() in ("enter", "ctrl+enter", "alt+s") else ""
            if run["_label"] and not any(re.search(rx, norm_text(run["_label"])) for _, rx in SENSITIVE):
                run["_label"] = ""
            return self._tool(ctx, "key_press", {"keys": keys})
        if a == "scroll":
            args = {"amount": int(act.get("amount") or -5)}
            if act.get("target") is not None:
                pt, _ = self._point(act.get("target"), obs)
                if pt is not None:
                    args.update({"x": pt[0], "y": pt[1]})
            return self._tool(ctx, "mouse_scroll", args)
        if a == "focus_window":
            return self._tool(ctx, "window_focus", {"title": str(act.get("window") or "")})
        if a == "close_window":
            return self._tool(ctx, "window_manage", {"action": "close", "title": str(act.get("window") or "")})
        if a == "open_app":
            app = str(act.get("app") or "").strip()
            if not app:
                return {"ok": False, "status": "invalid", "error": "no app name"}
            name = "app_open" if self.app.tools.get("app_open") else "app_launch"
            return self._tool(ctx, name, {"name": app})
        return {"ok": False, "status": "invalid", "error": f"unknown action {a}"}

    # ------------------------------------------------------------------ checking a step
    def _verify(self, act, before, after, final: bool = False) -> dict:
        exp = act.get("expect") if isinstance(act.get("expect"), dict) else {}
        hay = norm_text(" \n".join([after.get("ocr_text", ""), after.get("focused_text", ""),
                                    " ".join(e["label"] for e in after["elements"]),
                                    " ".join(w.get("title") or "" for w in after["windows"]),
                                    after["foreground"].get("title") or ""]))
        titles = [norm_text(w.get("title") or "") for w in after["windows"]] + [norm_text(after["foreground"].get("title") or "")]
        checks = []
        if exp.get("text"):
            q = norm_text(str(exp["text"]))
            stem = re.sub(r"\.[a-z0-9]{1,5}$", "", q) if re.search(r"\w\.[a-z0-9]{1,5}$", q) else ""
            seen = bool(q) and (q in hay or bool(stem and len(stem) >= 4 and any(stem in t for t in titles)))
            checks.append({"what": f"text {exp['text']!r} visible", "ok": seen})
        if exp.get("window"):
            q = norm_text(str(exp["window"]))
            checks.append({"what": f"window {exp['window']!r} open", "ok": bool(q) and any(q in t for t in titles)})
        if exp.get("gone"):
            q = norm_text(str(exp["gone"]))
            was_window = bool(q) and any(q in norm_text(w.get("title") or "") for w in before.get("windows", []))
            gone = not any(q in t for t in titles) if was_window else q not in hay   # a closed dialog, or vanished text
            checks.append({"what": f"{exp['gone']!r} gone", "ok": bool(q) and gone})
        if exp.get("file"):
            p = expand_path(str(exp["file"]))
            ok = os.path.isfile(p)
            checks.append({"what": f"file {p} exists", "ok": ok})
            if ok and exp.get("file_contains"):
                checks.append({"what": f"file contains {exp['file_contains']!r}", "ok": self._file_has(p, str(exp["file_contains"]))})
        ch = after.get("change") or {}
        moved = bool(ch.get("changed"))
        if not final and act["action"] in NEEDS_CHANGE and not checks:
            checks.append({"what": "the screen changed", "ok": moved})
        if act["action"] == "type" and act.get("text") and len(str(act["text"])) <= 80:
            q = norm_text(str(act["text"]))[:24]
            seen = bool(q) and q in hay
            if seen or not checks:
                checks.append({"what": "typed text visible", "ok": seen or moved, "soft": True})
        ok = all(c["ok"] for c in checks) if checks else None
        return {"ok": ok, "checks": checks, "changed": moved, "ratio": ch.get("ratio", 0)}

    def _file_has(self, path: str, text: str) -> bool:
        q = norm_text(text)
        try:
            if path.lower().endswith((".docx", ".xlsx", ".pptx")) and getattr(self.app, "documents", None) is not None:
                body = json.dumps(self.app.documents.read(path), ensure_ascii=False)
            else:
                raw = Path(path).read_bytes()[:2_000_000]
                body = next((raw.decode(enc) for enc in ("utf-8-sig", "utf-16") if _decodes(raw, enc)), raw.decode("latin-1"))
            return q in norm_text(body)
        except Exception:  # noqa: BLE001
            return False

    def _recover(self, run, act, before, after, ver, ctx):
        """The step ran but the expected change did not show: look again after a pause, then try another way."""
        time.sleep(float(self._cfg("recover_delay", 1.2)))
        after2 = self.observe(before)
        ver2 = self._verify(act, before, after2)
        if ver2["ok"] is not False:
            return after2, ver2, "slow: it showed after a short wait"
        el = run.get("_el") or {}
        if any(re.search(rx, norm_text(el.get("label") or "")) for _, rx in SENSITIVE):
            return after2, ver2, "looked again after a pause: still no effect (a sensitive button is never clicked twice by itself)"
        if act["action"] in ("click", "double_click") and el:
            if el.get("src") == "ui" and os.name == "nt":
                same = next((e for e in after2["elements"] if e["src"] == "ui" and e["label"] == el.get("label")
                             and e["role"] == el.get("role")), None)
                if same is not None:
                    self._tool(ctx, "ui_click", {"ref": same["ref"]})
                    time.sleep(min(0.8, float(self._cfg('recover_delay', 1.2))))
                    after3 = self.observe(before)
                    ver3 = self._verify(act, before, after3)
                    return after3, ver3, "clicked again through UI Automation" + ("" if ver3["ok"] is not False else " (still no effect)")
            if el.get("label"):
                try:
                    found = self.app.desktop.find_text(el["label"], image=after2["shot"])
                except Exception:  # noqa: BLE001
                    found = {"matches": []}
                if found["matches"]:
                    ox, oy = _virtual_origin()
                    cx, cy = found["matches"][0]["center"]
                    cx, cy = cx + ox, cy + oy
                    if abs(cx - el["center"][0]) + abs(cy - el["center"][1]) > 20:      # it moved: click its new place
                        self._tool(ctx, "mouse_click", {"x": cx, "y": cy, "clicks": 2 if act["action"] == "double_click" else 1})
                        time.sleep(min(0.8, float(self._cfg('recover_delay', 1.2))))
                        after3 = self.observe(before)
                        ver3 = self._verify(act, before, after3)
                        return after3, ver3, "found the text again and clicked its new place" + ("" if ver3["ok"] is not False else " (still no effect)")
        return after2, ver2, "looked again after a pause: still no effect"

    # ------------------------------------------------------------------ log, events, saving
    def _say(self, act) -> str:
        a = act.get("action", "")
        tgt = act.get("target")
        el = act.get("_target_label")
        bits = {"type": f"type {str(act.get('text', ''))[:60]!r}", "key": f"press {act.get('keys')}",
                "open_app": f"open {act.get('app')}", "focus_window": f"switch to {act.get('window')!r}",
                "close_window": f"close {act.get('window')!r}", "wait": f"wait {act.get('seconds', 1)}s",
                "scroll": f"scroll {act.get('amount')}", "done": "done: " + str(act.get("summary", ""))[:160],
                "fail": "cannot: " + str(act.get("summary", ""))[:160], "think": "choose a step"}
        if a in bits:
            return bits[a]
        return f"{a.replace('_', ' ')} {el or tgt!r}"

    def _record(self, run, act, before, after, res, ver, how):
        n = len(run["steps"]) + 1
        if run.get("_label"):
            act = {**act, "_target_label": run["_label"]}
        shot = None
        try:
            src = after or before
            if src is not None and getattr(self.app, "pictures", None) is not None:
                pic = self.app.pictures.add(_jpeg(src["_img"], 1100, 65), "image/jpeg", caption=f"{n}. {self._say(act)}",
                                            source="screen", task_id="cu:" + run["id"], announce=False)
                shot = pic["id"]
        except Exception:  # noqa: BLE001
            pass
        if res is None or not res.get("ok"):
            outcome = f"{(res or {}).get('status', 'error')}: {(res or {}).get('error', '')}"[:200]
        elif ver is None:
            outcome = "ok"
        elif ver["ok"] is True:
            outcome = "ok, verified (" + "; ".join(c["what"] for c in ver["checks"]) + ")"
        elif ver["ok"] is None:
            outcome = "ok, nothing to check"
        else:
            outcome = "ran but NOT verified (" + "; ".join(c["what"] for c in ver["checks"] if not c["ok"]) + ")"
        if how:
            outcome += f" [recovery: {how}]"
        step = {"n": n, "t": time.time(), "thought": str(act.get("thought", ""))[:300], "action": {k: v for k, v in act.items()
                                                                                                   if k != "thought"},
                "say": self._say(act), "result": res, "verify": ver, "recovery": how, "outcome": outcome,
                "alerts": (after or before or {}).get("alerts", []), "shot": shot, "think_s": run.pop("_think_s", None)}
        run["steps"].append(step)
        prompt = run.pop("_prompt", None)
        if prompt and ver is not None and ver.get("ok") is True and self._cfg("keep_examples", True):
            self._keep_example(prompt, act)
        self.app.audit.record("computer_step", run=run["id"], n=n, action=step["action"], outcome=outcome)
        self.app.events.emit("computer_step", run_id=run["id"], step=step)
        self._save(run)

    def _example_pool(self) -> list:
        """The shipped examples plus the newest steps proven on this computer (data/computer/examples.jsonl)."""
        pool = list(seed_examples())
        f = self.dir / "examples.jsonl"
        try:
            if f.exists():
                lines = f.read_text(encoding="utf-8").splitlines()[-400:]
                pool += [json.loads(x) for x in lines if x.strip()]
        except Exception:  # noqa: BLE001
            pass
        return pool

    def _keep_example(self, prompt: str, act: dict):
        """A step that the screen proved right becomes a training example (stays on this computer; the training
        tools read data/computer/examples.jsonl only when the user hands it over)."""
        clean = {k: v for k, v in act.items() if not k.startswith("_")}
        line = json.dumps({"messages": [{"role": "system", "content": SYSTEM_COMPACT}, {"role": "user", "content": prompt},
                                        {"role": "assistant", "content": json.dumps(clean, ensure_ascii=False)}],
                           "source": "real", "t": time.time()}, ensure_ascii=False)
        try:
            with open(self.dir / "examples.jsonl", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:  # noqa: BLE001
            pass

    def _end(self, run, status, text):
        run["status"], run["result"], run["finished"] = status, text, time.time()
        self.app.approvals.cancel_task("cu:" + run["id"], "run ended")
        self._save(run)
        self._event(run)
        self.app.audit.record("computer_run_end", run=run["id"], status=status, result=text)
        steps = run.get("steps") or []
        if steps and steps[-1].get("shot") and getattr(self.app, "pictures", None) is not None:
            got = self.app.pictures.get(steps[-1]["shot"])
            if got:
                self.app.pictures.add(got[0], got[1], caption=f"🖥️ {status}: {text[:200]}", source="screen",
                                      task_id="cu:" + run["id"])
        return None

    def _event(self, run):
        self.app.events.emit("computer_run", run={k: run.get(k) for k in ("id", "goal", "mode", "status", "result")}
                             | {"steps": len(run.get("steps", []))})

    @staticmethod
    def _public(run) -> dict:
        return {k: v for k, v in run.items() if not k.startswith("_")}

    def _save(self, run):
        try:
            (self.dir / f"{run['id']}.json").write_text(json.dumps(self._public(run), ensure_ascii=False, default=str),
                                                        encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        def assess(a, ctx):
            mode = (a.get("mode") or self._cfg("mode", "supervised")).lower()
            r = Assessment().add("ui_control", f"controls the mouse and keyboard ({mode} mode)")
            if mode == "autonomous":
                for c in AUTONOMOUS_GRANTS[1:]:
                    r.add(c, "autonomous run: ordinary permissions for this workflow")
            return r

        def run_tool(a, ctx):
            return self.start(a["goal"], a.get("mode"), a.get("level", ""), a.get("max_steps"), approved=True,
                              wait=True, timeout=float(a.get("timeout_minutes") or 30) * 60)

        reg.register(Tool(
            "computer_task", "Do a multi-step job on the REAL screen with the real mouse and keyboard (open apps, click, "
            "type, menus, dialogs, save files), checking the screen after every step and recovering from failures. "
            "Use it for work inside desktop programs. Modes: assist (each step waits for the user), supervised (sensitive "
            "steps ask), autonomous (approved once; sensitive steps still ask). Returns a verified report.",
            {"type": "object", "properties": {"goal": {"type": "string"},
                                              "mode": {"type": "string", "enum": list(MODES)},
                                              "max_steps": {"type": "integer"}, "timeout_minutes": {"type": "number"}},
             "required": ["goal"]},
            run_tool, assess=assess, group="control", platforms=("windows", "linux", "macos"),
            summary=lambda a: f"🖥️ {a.get('mode') or self._cfg('mode', 'supervised')}: {str(a.get('goal', ''))[:200]}"))
        reg.register(Tool(
            "computer_runs", "List recent screen-control runs, or one run's steps (with verification results).",
            {"type": "object", "properties": {"id": {"type": "string"}}},
            lambda a, c: (self.get(a["id"]) or {"ok": False, "error": "unknown run"}) if a.get("id") else {"runs": self.list()},
            group="control", platforms=("windows", "linux", "macos")))


def _decodes(raw: bytes, enc: str) -> bool:
    try:
        raw.decode(enc)
        return True
    except UnicodeDecodeError:
        return False
