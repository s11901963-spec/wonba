"""Builds the frozen benchmark suites (wonba/evolution/suites/*.jsonl) from fixed seeds. Run once per suite version;
the files are committed so every evaluation, today or in a year, uses exactly the same items (their hash is
recorded in every run). Each item has a split: 'dev' (may be used to tune prompts) or 'test' (decisions only).

  python -m wonba.evolution.build_suites
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "suites"


def split(i: int) -> str:
    return "dev" if i % 2 == 0 else "test"


def screen(n=24, seed=777):
    sys.path.insert(0, str(HERE.parents[1] / "scripts" / "train"))
    from make_dataset import example
    r = random.Random(seed)
    out = []
    for i in range(n):
        e = example(r)
        out.append({"id": f"screen-{i + 1:02d}", "split": split(i), "tag": e["scenario"], "lang": e["lang"],
                    "input": e["messages"][1]["content"], "expect": json.loads(e["messages"][2]["content"])})
    return out


TOOLS = ["fs_read", "fs_write", "fs_list", "fs_search", "excel_build", "doc_create_word", "doc_create_pptx", "computer_task",
         "browser_open", "project_create", "design_check", "publish_page", "memory_save", "memory_search", "tool_install"]
TOOL_CASES = [
    ("اقرأ لي محتوى الملف notes.txt", ["fs_read"], "files"),
    ("Show me what is inside report.md", ["fs_read"], "files"),
    ("اكتب ملف todo.txt فيه: اتصل بالبنك", ["fs_write"], "files"),
    ("وش الملفات اللي في مجلد المشاريع؟", ["fs_list"], "files"),
    ("Find every file that mentions 'invoice' in my workspace", ["fs_search"], "files"),
    ("سوّ لي جدول Excel لمصاريف الشهر مع المجموع", ["excel_build"], "office"),
    ("Make a spreadsheet of my 5 employees and their salaries", ["excel_build"], "office"),
    ("اكتب خطاب رسمي في ملف Word لطلب إجازة", ["doc_create_word"], "office"),
    ("Create a 5-slide PowerPoint about our marketing plan", ["doc_create_pptx"], "office"),
    ("افتح المفكرة واكتب فيها قائمة مشتريات واحفظها على سطح المكتب", ["computer_task"], "screen"),
    ("In Paint, draw a red circle and save the picture", ["computer_task"], "screen"),
    ("افتح موقع wikipedia.org", ["browser_open"], "web"),
    ("Open https://example.com in the browser", ["browser_open"], "web"),
    ("ابنِ لي مشروع موقع React جديد اسمه shop", ["project_create"], "code"),
    ("Start a new Python project called invoices", ["project_create"], "code"),
    ("افحص جودة التصميم designs/poster", ["design_check"], "design"),
    ("Check designs/cafe for overflowing text and low contrast", ["design_check"], "design"),
    ("انشر صفحة designs/cafe برابط على الموقع", ["publish_page"], "design"),
    ("Publish my page site/index.html online so I can share it", ["publish_page"], "design"),
    ("تذكّر إن رقم عميلنا الكبير هو 4521", ["memory_save"], "memory"),
    ("Remember that my favourite colour for designs is navy blue", ["memory_save"], "memory"),
    ("وش قلت لك عن رقم العميل الكبير؟", ["memory_search"], "memory"),
    ("ثبّت Node.js على جهازي", ["tool_install"], "system"),
    ("Install git so you can clone repositories", ["tool_install"], "system"),
]


def tools():
    return [{"id": f"tools-{i + 1:02d}", "split": split(i), "tag": tag, "lang": "ar" if any("؀" <= c <= "ۿ" for c in q) else "en",
             "input": q, "expect": {"tools": exp}} for i, (q, exp, tag) in enumerate(TOOL_CASES)]


def reasoning(n=20, seed=31):
    r = random.Random(seed)
    out = []
    for i in range(n):
        k = i % 7
        if k == 0:
            a, b, c = r.randint(3, 9), r.randint(6, 24), r.randint(2, 15)
            q = (f"عند أحمد {a} صناديق في كل صندوق {b} قلماً، أعطى صديقه {c} أقلام. كم قلماً بقي معه؟", a * b - c)
        elif k == 1:
            p, n_, d = r.choice([20, 40, 50, 80, 120]), r.randint(2, 6), r.choice([10, 20, 25, 50])
            q = (f"A shirt costs {p} riyals. Sara buys {n_} shirts with a {d}% discount on the total. How many riyals does she pay?",
                 p * n_ * (100 - d) // 100)
        elif k == 2:
            s, t = r.choice([60, 80, 90, 100, 120]), r.choice([2, 3, 4, 5])
            q = (f"سيارة تسير بسرعة {s} كم في الساعة لمدة {t} ساعات ثم تتوقف ساعة ثم تكمل ساعتين بنفس السرعة. كم كيلومتراً قطعت؟", s * (t + 2))
        elif k == 3:
            y = r.randint(5, 20)
            m = r.choice([2, 3, 4])
            q = (f"A father is {m} times as old as his son. Together they are {y * (m + 1)} years old. How old is the son?", y)
        elif k == 4:
            a, d = r.randint(2, 9), r.randint(3, 11)
            seq = [a + d * j for j in range(5)]
            q = (f"ما الرقم التالي في المتسلسلة: {', '.join(map(str, seq))} ؟", a + d * 5)
        elif k == 5:
            base, inc = r.choice([500, 1000, 2000]), r.choice([10, 20, 30])
            q = (f"A salary of {base} increased by {inc}% and then decreased by 10% of the new value. What is the final salary? "
                 "(give the whole number)", base * (100 + inc) * 9 // 1000)
        else:
            n_ = r.randint(10, 40)
            q = (f"في فصل {n_ * 2} طالباً، نصفهم يلعب كرة القدم، وثلث من يلعب كرة القدم يلعب السلة أيضاً. كم طالباً يلعب الاثنتين؟"
                 if n_ % 3 == 0 else f"في فصل {n_ * 2} طالباً، نصفهم يحب الرياضيات، و {n_ // 2} منهم يحب العلوم أيضاً. كم طالباً يحب الرياضيات فقط؟",
                 n_ // 3 if n_ % 3 == 0 else n_ - n_ // 2)
        out.append({"id": f"reason-{i + 1:02d}", "split": split(i), "tag": ["count", "percent", "speed", "algebra", "sequence",
                                                                             "percent", "sets"][k],
                    "lang": "ar" if any("؀" <= c <= "ۿ" for c in q[0]) else "en", "input": q[0], "expect": {"number": q[1]}})
    return out


CODING = [
    ("reverse_words", "reverse_words(s) returns the words of s in reverse order, separated by single spaces.",
     ["assert reverse_words('a b c') == 'c b a'", "assert reverse_words('  hello   world ') == 'world hello'", "assert reverse_words('') == ''"]),
    ("is_palindrome", "is_palindrome(s) is True when s reads the same backwards, ignoring case and anything that is not a letter or digit.",
     ["assert is_palindrome('A man, a plan, a canal: Panama')", "assert not is_palindrome('hello')", "assert is_palindrome('')"]),
    ("fizzbuzz", "fizzbuzz(n) returns a list for 1..n: 'Fizz' for multiples of 3, 'Buzz' for 5, 'FizzBuzz' for both, else the number as a string.",
     ["assert fizzbuzz(5) == ['1','2','Fizz','4','Buzz']", "assert fizzbuzz(15)[-1] == 'FizzBuzz'", "assert fizzbuzz(0) == []"]),
    ("second_largest", "second_largest(nums) returns the second largest DISTINCT value, or None if there is none.",
     ["assert second_largest([3,1,4,4,2]) == 3", "assert second_largest([5,5]) is None", "assert second_largest([]) is None"]),
    ("flatten", "flatten(x) flattens arbitrarily nested lists into one flat list.",
     ["assert flatten([1,[2,[3,[4]]],5]) == [1,2,3,4,5]", "assert flatten([]) == []", "assert flatten([[[]]]) == []"]),
    ("word_freq", "word_freq(text) returns a dict of lowercase word -> count; words are runs of letters (any language) or digits.",
     ["assert word_freq('Hi hi, there!') == {'hi': 2, 'there': 1}", "assert word_freq('') == {}", "assert word_freq('مرحبا مرحبا') == {'مرحبا': 2}"]),
    ("merge_intervals", "merge_intervals(iv) merges overlapping [start, end] intervals and returns them sorted.",
     ["assert merge_intervals([[1,3],[2,6],[8,10],[15,18]]) == [[1,6],[8,10],[15,18]]", "assert merge_intervals([[1,4],[4,5]]) == [[1,5]]",
      "assert merge_intervals([]) == []"]),
    ("roman_to_int", "roman_to_int(s) converts a Roman numeral to an integer.",
     ["assert roman_to_int('III') == 3", "assert roman_to_int('MCMXCIV') == 1994", "assert roman_to_int('IX') == 9"]),
    ("is_prime", "is_prime(n) is True for prime numbers (n can be any integer).",
     ["assert is_prime(2) and is_prime(97)", "assert not is_prime(1) and not is_prime(0) and not is_prime(-7)", "assert not is_prime(91)"]),
    ("binary_search", "binary_search(nums, target) returns the index of target in the sorted list nums, or -1.",
     ["assert binary_search([1,3,5,7,9], 7) == 3", "assert binary_search([1,3,5], 4) == -1", "assert binary_search([], 1) == -1"]),
    ("count_vowels", "count_vowels(s) counts the English vowels a, e, i, o, u in s, ignoring case.",
     ["assert count_vowels('Hello World') == 3", "assert count_vowels('xyz') == 0", "assert count_vowels('AEIOUaeiou') == 10"]),
    ("chunk", "chunk(items, size) splits a list into consecutive lists of at most size items.",
     ["assert chunk([1,2,3,4,5], 2) == [[1,2],[3,4],[5]]", "assert chunk([], 3) == []", "assert chunk([1,2], 5) == [[1,2]]"]),
]


def coding():
    return [{"id": f"code-{i + 1:02d}", "split": split(i), "tag": name, "lang": "en",
             "input": f"Write a Python function: {desc} Use only the standard library and no input/output. "
                      f"Reply with only the code in one ```python block.",
             "expect": {"function": name, "tests": tests}} for i, (name, desc, tests) in enumerate(CODING)]


PLANS = [
    ("أبغى موقع لمتجر عطور فيه صفحة منتجات وسلة وطلب عبر واتساب", [["منتج", "products"], ["سلة", "cart"], ["واتساب", "whatsapp"], ["اختبار", "test", "تحقق"]]),
    ("Build a to-do web app with login and a dashboard, and test it", [["login", "تسجيل"], ["dashboard", "لوحة"], ["test", "اختبار"]]),
    ("سوّ لي ملف Excel للمخزون وتقرير Word يلخصه", [["excel", "اكسل", "إكسل"], ["word", "وورد", "تقرير"]]),
    ("Design a poster for a café opening and publish it online", [["poster", "بوستر", "design", "تصميم"], ["publish", "نشر"]]),
    ("جهّز عرض PowerPoint من 5 شرائح عن خطة تسويق وراجع إملاءه", [["powerpoint", "شرائح", "عرض"], ["مراجع", "review", "إملاء"]]),
    ("Clone a GitHub repo, install dependencies, run its tests and fix the failing one", [["clone", "استنسخ"], ["install", "تثبيت"], ["test", "اختبار"], ["fix", "إصلاح", "صلح"]]),
    ("أبغى نظام فواتير بسيط: إدخال فاتورة، حفظها، وتصدير PDF", [["فاتور", "invoice"], ["حفظ", "save", "قاعدة"], ["pdf"]]),
    ("Make a landing page for my dentist clinic with a booking form and check it on mobile", [["landing", "صفحة"], ["booking", "حجز", "form"], ["mobile", "جوال"]]),
    ("اجمع أسعار 3 جوالات من الإنترنت وحطها في جدول مقارنة", [["بحث", "search", "إنترنت"], ["جدول", "table", "excel"]]),
    ("Organise my Downloads folder into subfolders by file type", [["list", "قائمة", "scan", "فحص"], ["folder", "مجلد"], ["move", "نقل"]]),
]


def planning():
    return [{"id": f"plan-{i + 1:02d}", "split": split(i), "tag": "plan", "lang": "ar" if any("؀" <= c <= "ۿ" for c in g) else "en",
             "input": g, "expect": {"cover": cover}} for i, (g, cover) in enumerate(PLANS)]


FACTS = [
    "رقم العميل الكبير شركة النخبة هو 4521", "Our office Wi-Fi network name is WONBA-5G", "موعد اجتماع الفريق الأسبوعي كل أحد الساعة 10 صباحاً",
    "The client Ahmed prefers invoices in PDF, not Word", "لون الهوية الأساسي لشركتنا كحلي #1F2A44", "Backups of the shop database run every night at 2am",
    "مورد العطور الرئيسي اسمه مؤسسة الريحان في جدة", "The staging server address is staging.shop.example", "نسبة ضريبة القيمة المضافة عندنا 15%",
    "Sara is responsible for social media posts", "كلمة السر لا تُحفظ هنا أبداً: اسأل المالك", "The project 'invoices' uses Python 3.12 and FastAPI",
    "مستودع المتجر على GitHub اسمه shop-frontend", "Monthly sales target for Q1 is 120,000 riyals", "المستودع الاحتياطي في الرياض حي الملقا",
    "The favourite font for Arabic designs is Tajawal", "اسم مدير المبيعات خالد ورقمه الداخلي 204", "Deploys happen only on Sundays after QA approval",
    "عطر العود الملكي هو الأكثر مبيعاً هذا الشهر", "The logo files are in Drive/Brand/2026", "إجازة نهاية السنة من 25 ديسمبر إلى 2 يناير",
    "Customer support email is help@shop.example", "تقرير الأداء يرسل للمالك كل خميس", "The mobile app is built with Flutter",
    "كود الخصم الحالي RAMADAN25 ينتهي آخر الشهر", "Shipping to Dubai takes 3 working days", "قاعدة البيانات الرئيسية PostgreSQL 16",
    "The poster size we print is A3", "حساب الإعلانات في سناب شات باسم shop_ads", "Our accountant's name is Mona",
]
QUERIES = [
    ("وش رقم العميل الكبير؟", 0), ("What's the office Wi-Fi called?", 1), ("متى اجتماع الفريق؟", 2), ("Which format does Ahmed want for invoices?", 3),
    ("وش لون هويتنا؟", 4), ("When do database backups run?", 5), ("مين مورد العطور؟", 6), ("staging server address", 7), ("كم نسبة الضريبة؟", 8),
    ("Who handles social media?", 9), ("What framework does the invoices project use?", 11), ("وش اسم مستودع المتجر؟", 12),
    ("Q1 sales target", 13), ("وين المستودع الاحتياطي؟", 14), ("Which font for Arabic designs?", 15), ("رقم مدير المبيعات", 16),
    ("When can we deploy?", 17), ("أكثر عطر مبيعاً", 18), ("support email", 21), ("كود الخصم الحالي", 24),
]


def memory():
    return [{"id": f"mem-{i + 1:02d}", "split": split(i), "tag": "recall", "lang": "ar" if any("؀" <= c <= "ۿ" for c in q) else "en",
             "input": q, "expect": {"fact": FACTS[f]}} for i, (q, f) in enumerate(QUERIES)]


SUITES = {"screen": screen, "tools": tools, "reasoning": reasoning, "coding": coding, "planning": planning, "memory": memory}


def main():
    OUT.mkdir(exist_ok=True)
    for name, fn in SUITES.items():
        items = fn()
        (OUT / f"{name}.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items), encoding="utf-8")
        print(name, len(items))
    (OUT / "memory_facts.json").write_text(json.dumps(FACTS, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    main()
