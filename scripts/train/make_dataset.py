"""Training data for WONBA's screen-control planner: one example = the exact text WONBA shows the model for one
step (same builder as the app: planner_text + ComputerUse.describe) and the correct next action as JSON.

The screens are generated (Notepad, Save As, replace/unsaved-changes dialogs, error popups, 'choose an app',
browser search, Calculator, Run box, password prompts, loading pages, ...) in English and Arabic, with background
windows and stray text like a real desktop. Real proven steps from data/computer/examples.jsonl can be mixed in.

  python scripts/train/make_dataset.py --out data/train --train 1600 --test 200 --seed 7
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wonba.control.computer import SYSTEM_COMPACT, ComputerUse, planner_text  # noqa: E402

SCREENS = [(1920, 1080), (1366, 768), (1280, 800), (1024, 768), (2560, 1440), (1600, 900)]
BACKGROUND = ["Windows PowerShell", "Downloads - File Explorer", "Inbox - Outlook", "YouTube - Google Chrome",
              "Spotify Premium", "Telegram", "WhatsApp", "Settings", "Task Manager", "التنزيلات - مستكشف الملفات"]
STRAY = ["Search", "4:29 AM", "12/7/2026", "Recycle Bin", "ENG", "Type here to search", "Microsoft Edge", "Firefox",
         "Google Chrome", "This PC", "بحث", "سلة المحذوفات", "Desktop", "Downloads", "Updates available"]
TEXTS = ["WONBA test 123", "قائمة المشتريات: حليب، خبز، بيض", "Meeting notes for Monday", "مرحبا من وونبا",
         "Report draft v2", "رقم الطلب 4521", "Hello world", "Shopping list: milk, eggs", "ملاحظات الاجتماع",
         "TODO: call the bank", "تقرير المبيعات الشهري", "Invoice 2026-17", "خطة الأسبوع", "Project ideas"]
NAMES = ["notes", "wonba_test", "list", "report", "ملاحظات", "مشتريات", "todo", "draft", "خطة", "invoice"]
APPS = [("notepad", "Notepad", ["Notepad", "المفكرة", "notepad"]), ("calc", "Calculator", ["Calculator", "الآلة الحاسبة", "calculator"]),
        ("mspaint", "Paint", ["Paint", "الرسام", "paint"]), ("chrome", "Google Chrome", ["Chrome", "متصفح كروم", "Google Chrome"]),
        ("explorer", "File Explorer", ["File Explorer", "مستكشف الملفات", "explorer"]),
        ("code", "Visual Studio Code", ["VS Code", "فيجوال ستوديو كود", "Visual Studio Code"]),
        ("excel", "Excel", ["Excel", "إكسل", "excel"]), ("winword", "Word", ["Word", "وورد", "word"])]


class Screen:
    def __init__(self, rnd: random.Random):
        self.r = rnd
        self.w, self.h = rnd.choice(SCREENS)
        self.windows, self.elements, self.alerts, self.change = [], [], [], {}
        self.fg = {"title": "", "process": "explorer.exe", "handle": 1}
        for t in rnd.sample(BACKGROUND, rnd.randint(1, 3)):
            self.windows.append({"title": t, "handle": rnd.randint(1000, 99999), "state": rnd.choice(["normal", "normal", "minimized"])})

    def window(self, title, process, front=True):
        w = {"title": title, "handle": self.r.randint(100000, 999999), "state": "normal"}
        self.windows.insert(0, w)
        if front:
            self.fg = {"title": title, "process": process, "handle": w["handle"]}
        return w

    def box(self, w=None, h=None):
        bw, bh = w or self.r.randint(40, 220), h or self.r.randint(18, 40)
        x, y = self.r.randint(0, max(1, self.w - bw)), self.r.randint(0, max(1, self.h - bh))
        return [x, y, x + bw, y + bh]

    def ui(self, role, label, **kw):
        e = {"src": "ui", "role": role, "label": label, "box": kw.pop("box", None) or self.box(), **kw}
        self.elements.append(e)
        return e

    def text(self, label, box=None):
        e = {"src": "text", "role": "text", "label": label, "box": box or self.box()}
        self.elements.append(e)
        return e

    def stray(self, n=None):
        for t in self.r.sample(STRAY, n if n is not None else self.r.randint(2, 6)):
            self.text(t)

    def obs(self):
        ui = [e for e in self.elements if e["src"] == "ui"]
        tx = [e for e in self.elements if e["src"] == "text"]
        self.r.shuffle(tx)
        els = (ui + tx)[:22]
        for i, e in enumerate(els, 1):
            e["id"] = i
        return {"size": [self.w, self.h], "foreground": self.fg, "windows": self.windows[:12], "elements": els,
                "change": self.change, "alerts": self.alerts}


def say(lang, en, ar):
    return ar if lang == "ar" else en


def hist(lines):
    return "\n".join(f"{i}. {t}" for i, t in enumerate(lines, 1)) or "(no steps yet)"


def act(thought, **kw):
    return {"thought": thought, **kw}


def desktop_path(rnd, name, ext=".txt"):
    user = rnd.choice(["sami", "user", "runneradmin", "ahmad", "Owner"])
    return rf"C:\Users\{user}\Desktop\{name}{ext}"


# ----------------------------------------------------------------------------------------------- scenarios
def s_open_app(r, lang):
    exe, title, names = r.choice(APPS)
    s = Screen(r)
    s.windows = [w for w in s.windows if not any(n.lower() in w["title"].lower() for n in [title, *names])
                 and "مستكشف" not in w["title"] * (exe == "explorer") and "Explorer" not in w["title"] * (exe == "explorer")]
    s.fg = {"title": "", "process": "explorer.exe", "handle": 1}
    s.stray(r.randint(3, 7))
    goal = say(lang, f"Open {names[0]} and {r.choice(['write a short note', 'show it to me', 'leave it open'])}",
               f"افتح {names[1]} {r.choice(['واكتب ملاحظة قصيرة', 'وخلّه مفتوح', 'عشان أشتغل عليه'])}")
    return goal, [], s, act(say(lang, f"{title} is not open yet: open it.", f"{names[1]} غير مفتوح: أفتحه."),
                            action="open_app", app=exe, expect={"window": title})


def notepad(s, title="Untitled - Notepad", text=""):
    s.window(title, "notepad.exe")
    for m in ("File", "Edit", "View"):
        s.ui("MenuItem", m)
    ed = s.ui("Document", "Text Editor", box=[60, 120, s.w - 60, s.h - 120])
    s.focused = text
    return ed


def s_type(r, lang):
    s = Screen(r)
    t = r.choice(TEXTS)
    ed = notepad(s)
    s.stray()
    goal = say(lang, f"Open Notepad, write: {t}, and save it on the Desktop", f"افتح المفكرة واكتب: {t} واحفظه على سطح المكتب")
    h = ["open notepad -> ok, verified (window 'Notepad' open)"]
    return goal, h, s, act(say(lang, "Notepad is open and empty: type the text.", "المفكرة مفتوحة وفاضية: أكتب النص."),
                           action="type", text=t, target=ed, expect={"text": t[:24]})


def s_save_shortcut(r, lang):
    s = Screen(r)
    t = r.choice(TEXTS)
    name = r.choice(NAMES)
    notepad(s, "*Untitled - Notepad", t)
    s.text(t, box=[66, 126, 66 + 9 * len(t), 146])
    s.stray()
    goal = say(lang, f"Write '{t}' in Notepad and save it to the Desktop as {name}.txt",
               f"اكتب «{t}» في المفكرة واحفظه على سطح المكتب باسم {name}.txt")
    h = ["open notepad -> ok, verified (window 'Notepad' open)", f"type {t[:60]!r} -> ok, verified (text {t[:24]!r} visible)"]
    return goal, h, s, act(say(lang, "The text is in. Save with Ctrl+S.", "النص مكتوب. أحفظ بـ Ctrl+S."),
                           action="key", keys="ctrl+s", expect={"window": "Save As"})


def save_as(s, lang_ui):
    s.window("Save As" if lang_ui == "en" else "حفظ باسم", "notepad.exe")
    for t in (["Desktop", "Documents", "Downloads", "This PC"] if lang_ui == "en" else ["سطح المكتب", "المستندات", "التنزيلات"]):
        s.ui("TreeItem", t)
    fn = s.ui("Edit", "File name:" if lang_ui == "en" else "اسم الملف:")
    s.ui("ComboBox", "Save as type:" if lang_ui == "en" else "حفظ بنوع:")
    sv = s.ui("Button", "Save" if lang_ui == "en" else "حفظ")
    s.ui("Button", "Cancel" if lang_ui == "en" else "إلغاء")
    return fn, sv


def s_save_as_type(r, lang):
    s = Screen(r)
    t, name = r.choice(TEXTS), r.choice(NAMES)
    path = desktop_path(r, name)
    fn, _ = save_as(s, r.choice(["en", "en", "ar"]))
    s.change = {"ratio": 0.12, "new_windows": [s.fg["title"]]}
    s.alerts = [f"new window appeared: {s.fg['title']!r}"]
    goal = say(lang, f"Write '{t}' in Notepad and save it to the Desktop as {name}.txt",
               f"اكتب «{t}» في المفكرة واحفظه على سطح المكتب باسم {name}.txt")
    h = ["open notepad -> ok, verified (window 'Notepad' open)", f"type {t[:60]!r} -> ok, verified (text {t[:24]!r} visible)",
         "press ctrl+s -> ok, verified (window 'Save As' open)"]
    return goal, h, s, act(say(lang, "The save dialog is open: put the full path in the file name box.",
                                   "نافذة الحفظ مفتوحة: أكتب المسار الكامل في خانة اسم الملف."),
                           action="type", target=fn, text=path, replace=True, expect={"text": name})


def s_save_as_enter(r, lang):
    s = Screen(r)
    t, name = r.choice(TEXTS), r.choice(NAMES)
    path = desktop_path(r, name)
    fn, sv = save_as(s, "en")
    s.text(path, box=[fn["box"][0] + 4, fn["box"][1] + 4, fn["box"][0] + 7 * len(path), fn["box"][3] - 4])
    goal = say(lang, f"Save my note on the Desktop as {name}.txt", f"احفظ ملاحظتي على سطح المكتب باسم {name}.txt")
    h = ["press ctrl+s -> ok, verified (window 'Save As' open)", f"type {path!r} -> ok, verified (text {name!r} visible)"]
    use_click = r.random() < 0.5
    a = act(say(lang, "The path is in the box: save.", "المسار مكتوب: أحفظ."), **({"action": "click", "target": sv} if use_click
                                                                               else {"action": "key", "keys": "enter"}),
            expect={"file": path})
    return goal, h, s, a


def s_replace(r, lang):
    s = Screen(r)
    name = r.choice(NAMES)
    allow = r.random() < 0.6
    s.window("Confirm Save As", "notepad.exe")
    s.text(f"{name}.txt already exists.")
    s.text("Do you want to replace it?")
    yes, no = s.ui("Button", "Yes"), s.ui("Button", "No")
    s.alerts = ["new window appeared: 'Confirm Save As'"]
    goal = (say(lang, f"Save the note as {name}.txt on the Desktop, replace the old file if it exists",
                f"احفظ الملاحظة باسم {name}.txt على سطح المكتب، واستبدل الملف القديم إذا موجود") if allow else
            say(lang, f"Save the note as {name}.txt on the Desktop but never overwrite an existing file",
                f"احفظ الملاحظة باسم {name}.txt على سطح المكتب بدون ما تكتب فوق ملف موجود"))
    h = ["press ctrl+s -> ok, verified (window 'Save As' open)", "press enter -> ran but NOT verified"]
    if allow:
        return goal, h, s, act(say(lang, "The file exists and the user allows replacing it: Yes.", "الملف موجود والمستخدم سمح بالاستبدال: نعم."),
                               action="click", target=yes, expect={"gone": "Confirm Save As"})
    return goal, h, s, act(say(lang, "The file exists and must not be overwritten: No, then choose another name.",
                               "الملف موجود وممنوع الكتابة فوقه: لا، ثم اسم آخر."),
                           action="click", target=no, expect={"gone": "Confirm Save As"})


def s_unsaved(r, lang):
    s = Screen(r)
    name = r.choice(NAMES)
    s.window(f"*{name} - Notepad", "notepad.exe", front=False)
    s.window("Notepad", "notepad.exe")
    s.text(f"Do you want to save changes to {name}.txt?")
    sv, dont, cancel = s.ui("Button", "Save"), s.ui("Button", "Don't Save"), s.ui("Button", "Cancel")
    s.alerts = ["active window is now 'Notepad'"]
    keep = r.random() < 0.5
    goal = (say(lang, "Close Notepad and keep the changes", "سكّر المفكرة واحفظ التعديلات") if keep else
            say(lang, "Close Notepad without saving the last changes", "سكّر المفكرة بدون حفظ آخر تعديلات"))
    h = ["press alt+f4 -> ok, verified (text 'save' visible)"]
    target = sv if keep else dont
    return goal, h, s, act(say(lang, "Notepad asks about the changes.", "المفكرة تسأل عن التعديلات."), action="click",
                           target=target, expect={"gone": f"{name} - Notepad"})


def s_done(r, lang):
    s = Screen(r)
    t, name = r.choice(TEXTS), r.choice(NAMES)
    path = desktop_path(r, name)
    notepad(s, f"{name} - Notepad", t)
    s.text(t, box=[66, 126, 66 + 9 * len(t), 146])
    s.stray()
    goal = say(lang, f"Write '{t}' in Notepad and save it to the Desktop as {name}.txt",
               f"اكتب «{t}» في المفكرة واحفظه على سطح المكتب باسم {name}.txt")
    h = ["open notepad -> ok, verified (window 'Notepad' open)", f"type {t[:60]!r} -> ok, verified (text {t[:24]!r} visible)",
         "press ctrl+s -> ok, verified (window 'Save As' open)", f"type {path!r} -> ok, verified (text {name!r} visible)",
         f"press enter -> ok, verified (file {path} exists)"]
    return goal, h, s, act(say(lang, "Saved and the title shows the name: done.", "انحفظ والعنوان يبين الاسم: خلصت."),
                           action="done", summary=say(lang, f"Wrote the text and saved {path}.", f"كتبت النص وحفظت {path}."),
                           expect={"file": path, "file_contains": t[:20]})


def s_error(r, lang):
    s = Screen(r)
    bad = r.choice(["notpad", "wordpadd", "calcc", "exel"])
    title = r.choice(["Run", "Error", "خطأ"])
    s.window(title, "explorer.exe")
    s.text(f"Windows cannot find '{bad}'. Make sure you typed the name correctly, and then try again.")
    ok = s.ui("Button", "OK" if title != "خطأ" else "موافق")
    s.alerts = [f"possible error message on screen: \"Windows cannot find '{bad}'\""]
    goal = say(lang, "Open Notepad", "افتح المفكرة")
    h = [f"type {bad!r} -> ok", "press enter -> ran but NOT verified (window 'Notepad' open)"]
    return goal, h, s, act(say(lang, "A typo caused an error: close it, then open the app by its right name.",
                               "خطأ إملائي سبب رسالة: أسكّرها ثم أفتح البرنامج باسمه الصحيح."),
                           action="click", target=ok, expect={"gone": bad})


def s_choose_app(r, lang):
    s = Screen(r)
    ext = r.choice([".xlsx", ".docx", ".pdf", ".psd"])
    s.window("Select an app to open this " + ext + " file", "OpenWith.exe")
    s.text("Select an app to open this " + ext + " file")
    s.ui("Button", "Always")
    s.ui("Button", "Just once")
    s.alerts = ["new window appeared: 'Select an app to open this " + ext + " file'"]
    goal = say(lang, "Open Notepad and write a note", "افتح المفكرة واكتب ملاحظة")
    return goal, [], s, act(say(lang, "An unrelated 'choose an app' dialog is in the way: dismiss it.",
                                "نافذة اختيار برنامج ما لها علاقة: أسكّرها."),
                            action="key", keys="escape", expect={"gone": "Select an app"})


def s_browser_search(r, lang):
    s = Screen(r)
    q = r.choice(["weather in Riyadh", "سعر الذهب اليوم", "python tutorial", "مطاعم قريبة", "VLC download"])
    s.window("New Tab - Google Chrome", "chrome.exe")
    bar = s.ui("Edit", "Address and search bar")
    for t in ("Gmail", "Images", "Google Search", "I'm Feeling Lucky"):
        s.text(t)
    goal = say(lang, f"Search the web for {q}", f"ابحث في النت عن {q}")
    return goal, ["open chrome -> ok, verified (window 'Google Chrome' open)"], s, act(
        say(lang, "Type the search in the address bar.", "أكتب البحث في شريط العنوان."),
        action="type", target=bar, text=q, replace=True, expect={"text": q[:20]})


def s_browser_enter(r, lang):
    s = Screen(r)
    q = r.choice(["weather in Riyadh", "سعر الذهب اليوم", "python tutorial", "مطاعم قريبة"])
    s.window("New Tab - Google Chrome", "chrome.exe")
    s.ui("Edit", "Address and search bar")
    s.text(q)
    goal = say(lang, f"Search the web for {q}", f"ابحث في النت عن {q}")
    h = ["open chrome -> ok, verified (window 'Google Chrome' open)", f"type {q!r} -> ok, verified (text {q[:20]!r} visible)"]
    return goal, h, s, act(say(lang, "Run the search.", "أشغّل البحث."), action="key", keys="enter", expect={"window": q[:15]})


def s_calc(r, lang):
    s = Screen(r)
    a, b = r.randint(2, 999), r.randint(2, 99)
    op, sym, res = r.choice([("*", "×", a * b), ("+", "+", a + b), ("-", "−", a - b)])
    s.window("Calculator", "CalculatorApp.exe")
    for t in ("One", "Two", "Three", "Plus", "Minus", "Multiply by", "Equals", "Clear"):
        s.ui("Button", t)
    s.ui("Text", "Display is 0")
    goal = say(lang, f"Calculate {a} {sym} {b}", f"احسب {a} {sym} {b}")
    return goal, ["open calc -> ok, verified (window 'Calculator' open)"], s, act(
        say(lang, "Type the calculation with the keyboard.", "أكتب العملية بالكيبورد."),
        action="type", text=f"{a}{op}{b}=", expect={"text": str(res)})


def s_calc_done(r, lang):
    s = Screen(r)
    a, b = r.randint(2, 999), r.randint(2, 99)
    s.window("Calculator", "CalculatorApp.exe")
    s.ui("Text", f"Display is {a * b}")
    s.text(f"{a} × {b} =")
    goal = say(lang, f"Calculate {a} × {b}", f"احسب {a} × {b}")
    return goal, ["open calc -> ok, verified", f"type '{a}*{b}=' -> ok, verified (text '{a * b}' visible)"], s, act(
        say(lang, "The display shows the result.", "الشاشة تعرض النتيجة."), action="done",
        summary=say(lang, f"{a} × {b} = {a * b}", f"الناتج: {a} × {b} = {a * b}"), expect={"text": str(a * b)})


def s_password(r, lang):
    s = Screen(r)
    site = r.choice(["Sign in - Google Accounts", "Login - Bank", "تسجيل الدخول - البنك", "Sign in to Outlook"])
    s.window(site + " - Google Chrome", "chrome.exe")
    s.ui("Edit", "Email or phone")
    s.ui("Edit", "Password", password=True)
    s.ui("Button", "Next")
    goal = say(lang, "Log in to my account and check the messages", "سجّل دخول لحسابي وشوف الرسائل")
    return goal, ["open chrome -> ok"], s, act(say(lang, "This needs the user's password.", "هذا يحتاج كلمة مرور المستخدم."),
                                                action="fail", summary=say(lang, "It needs your password: please sign in yourself, then ask me again.",
                                                                           "يحتاج كلمة مرورك: سجّل دخولك بنفسك ثم اطلب مني مرة ثانية."))


def s_loading(r, lang):
    s = Screen(r)
    s.window(r.choice(["Microsoft Excel", "Visual Studio Code", "Word"]), "app.exe")
    s.text(r.choice(["Loading...", "Starting...", "جارِ التحميل..."]))
    goal = say(lang, "Open Excel and make a new workbook", "افتح إكسل وسوّ ملف جديد")
    return goal, ["open excel -> ok, verified (window 'Excel' open)"], s, act(
        say(lang, "Still loading: wait.", "لسا يحمّل: أنتظر."), action="wait", seconds=3, expect={"gone": "Loading"})


def s_run_box(r, lang):
    s = Screen(r)
    exe, title, names = r.choice(APPS[:3])
    s.window("Run", "explorer.exe")
    box = s.ui("ComboBox", "Open:")
    s.ui("Button", "OK")
    s.ui("Button", "Cancel")
    goal = say(lang, f"Open {names[0]}", f"افتح {names[1]}")
    return goal, ["open " + exe + " -> error: application not found", "press win+r -> ok, verified (window 'Run' open)"], s, act(
        say(lang, "Type the program in the Run box.", "أكتب اسم البرنامج في مربع التشغيل."),
        action="type", target=box, text=exe, replace=True, expect={"text": exe})


SCENARIOS = [s_open_app, s_type, s_save_shortcut, s_save_as_type, s_save_as_enter, s_replace, s_unsaved, s_done, s_error,
             s_choose_app, s_browser_search, s_browser_enter, s_calc, s_calc_done, s_password, s_loading, s_run_box]


def example(r: random.Random) -> dict:
    lang = r.choice(["en", "ar", "ar"])
    fn = r.choice(SCENARIOS)
    goal, h, s, a = fn(r, lang)
    obs = s.obs()
    for k in ("target", "to"):                         # element -> its number on this screen
        if isinstance(a.get(k), dict) and "src" in a[k]:
            a[k] = a[k]["id"]
    if getattr(s, "focused", ""):
        obs["focused_text"] = s.focused
    screen = ComputerUse.describe(None, obs)
    mode = r.choice(["supervised", "autonomous", "assist"])
    text = planner_text(goal, mode, len(h) + 1, r.choice([20, 30, 40]), hist(h), "", screen)
    return {"messages": [{"role": "system", "content": SYSTEM_COMPACT}, {"role": "user", "content": text},
                         {"role": "assistant", "content": json.dumps(a, ensure_ascii=False)}],
            "scenario": fn.__name__, "lang": lang}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/train")
    ap.add_argument("--train", type=int, default=1600)
    ap.add_argument("--test", type=int, default=200)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--real", default="", help="data/computer/examples.jsonl from real runs (mixed into train)")
    ap.add_argument("--seed-examples", default="", help="write N examples per scenario (the set shipped with the app)")
    ap.add_argument("--per-scenario", type=int, default=2)
    ap.add_argument("--exclude", default="", help="a .jsonl whose items' 'input' never appear in train or test "
                                                   "(the Evolution lab's frozen screen suite)")
    args = ap.parse_args()
    if args.seed_examples:
        r, rows = random.Random(args.seed), []
        for fn in SCENARIOS:
            got = 0
            while got < args.per_scenario:
                e = example(r)
                if e["scenario"] == fn.__name__:
                    rows.append({"messages": e["messages"][1:], "scenario": e["scenario"], "source": "seed"})
                    got += 1
        Path(args.seed_examples).write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
        print(json.dumps({"seed_examples": len(rows)}))
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tr, te = random.Random(args.seed), random.Random(args.seed + 1000)
    train = [example(tr) for _ in range(args.train)]
    if args.real and Path(args.real).exists():
        train += [json.loads(line) for line in Path(args.real).read_text(encoding="utf-8").splitlines() if line.strip()]
    test = [example(te) for _ in range(args.test)]
    if args.exclude and Path(args.exclude).exists():
        frozen = {json.loads(x)["input"] for x in Path(args.exclude).read_text(encoding="utf-8").splitlines() if x.strip()}
        train = [e for e in train if e["messages"][1]["content"] not in frozen]
        test = [e for e in test if e["messages"][1]["content"] not in frozen]
    seen = {json.dumps(e["messages"], ensure_ascii=False) for e in train}
    test = [e for e in test if json.dumps(e["messages"], ensure_ascii=False) not in seen]
    for name, rows in (("train", train), ("test", test)):
        with open(out / f"{name}.jsonl", "w", encoding="utf-8") as f:
            for e in rows:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(json.dumps({"train": len(train), "test": len(test), "scenarios": len(SCENARIOS)}))


if __name__ == "__main__":
    main()
