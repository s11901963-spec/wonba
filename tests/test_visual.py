"""The chat's visual renderer: same file in the website and the app, the planner picks fitting visuals,
bad or invented-looking data is refused, and nothing in an answer can run code."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE_JS = ROOT / "site" / "assets" / "visual.js"

# (request, a visual the planner must suggest or None for "no visual")
PROMPTS = [
    ("هلا", None), ("شكرا", None), ("hello", None), ("كم عمر الأرض؟", None), ("اكتب لي قصيدة قصيرة عن البحر", None),
    ("قارن بين React و Vue", "compare"), ("وش الفرق بين الآيفون والسامسونج", "compare"), ("Python vs JavaScript for beginners", "compare"),
    ("مزايا وعيوب السيارات الكهربائية", "compare"),
    ("كيف أثبت بايثون على ويندوز؟", "steps"), ("خطوات فتح حساب بنكي", "steps"), ("how to deploy a website step by step", "steps"),
    ("كيف يعمل الإنترنت؟", "mermaid"), ("اشرح لي آلية عمل المحرك", "mermaid"), ("how does DNS work", "mermaid"),
    ("ارسم مخطط معمارية تطبيق توصيل", "mermaid"), ("explain the TCP handshake process", "mermaid"), ("دورة حياة الخلية", "mermaid"),
    ("تاريخ الدولة السعودية", "timeline"), ("timeline of the space race", "timeline"), ("history of the internet", "timeline"),
    ("حلل هذه الأرقام: يناير 120، فبراير 150، مارس 90", "chart"), ("ارسم رسم بياني لمبيعاتي", "chart"), ("plot this data: 3, 5, 8", "chart"),
    ("ما نسبة نمو المبيعات", "chart"),
    ("حل المعادلة x^2 - 4 = 0", "math"), ("what is the derivative of sin x", "math"), ("اشتق الدالة x^3", "math"),
    ("ابني تطبيق مهام بـ React", "tree"), ("build an app for notes", "tree"),
    ("أهم مميزات الذكاء الاصطناعي", "cards"), ("tips for better sleep", "cards"),
    ("توزيع ميزانيتي: سكن 4000، أكل 1500، مواصلات 800، ادخار 2000. وش رأيك؟", "chart"),
]


def test_site_and_app_use_the_same_renderer():
    for name in ("visual.js", "visual.css"):
        assert (ROOT / "site" / "assets" / name).read_bytes() == (ROOT / "wonba" / "ui" / "static" / name).read_bytes(), name
    for f in ("mermaid.min.js", "katex/katex.min.js", "katex/katex.min.css"):
        assert (ROOT / "wonba" / "ui" / "static" / "vendor" / f).is_file(), f  # the app's page may load scripts only from itself


@pytest.fixture(scope="module")
def out():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    r = subprocess.run(["node", str(ROOT / "tests" / "visual_check.js"), str(SITE_JS)], input=json.dumps([p for p, _ in PROMPTS]),
                       capture_output=True, text=True, timeout=60, check=True)
    return json.loads(r.stdout)


def test_planner_picks_a_fitting_visual_or_none(out):
    assert len(PROMPTS) >= 30
    for (prompt, want), got in zip(PROMPTS, out["plan"]):
        if want is None:
            assert got == [], (prompt, got)
        else:
            assert want in got, (prompt, got)


def test_answers_cannot_run_code(out):
    h = out["xss"]
    assert "<script>" not in h and "<img src=x" not in h and 'href="javascript' not in h
    assert "http://insecure" not in h.split("<p")[1].split('src="')[-1] if 'src="' in h else True
    assert "&lt;script&gt;" in h
    assert "<b>x</b>" not in out["table"] and "&lt;b&gt;x&lt;/b&gt;" in out["table"]


def test_charts_only_from_valid_numbers(out):
    assert "wv-fail" in out["badChart"] and "<svg" not in out["badChart"]
    assert "wv-fail" in out["textChart"]          # a number written as text is not a number
    assert "<svg" in out["goodChart"] and "wv-src warn" not in out["goodChart"]
    assert "wv-src warn" in out["noSource"]        # no source: the reader is told to check
    assert "wv-fail" in out["badJson"]


def test_blocks(out):
    assert 'class="wv-diagram wv-lazy" data-kind="mermaid"' in out["mermaid"]
    assert "wv-lazy" not in out["streamMermaid"]     # half-written diagrams are not drawn
    assert "md-code" in out["open"] and 'data-lang="python"' in out["open"] and "print(" in out["open"]   # a plain code fence still being written keeps its language
    assert out["gallery"].count("<figure") == 2 and "wv-gallery many" in out["gallery"]
    assert "<details" in out["details"] and "<b>text</b>" in out["details"]
    assert "<ul>" in out["nested"] and 'type="checkbox" checked' in out["nested"]
    assert out["steps"].count('class="wv-num"') == 2


def test_models_are_shown_the_right_format(out):
    g = out["guide"]
    for name in ("mermaid", "chart", "compare", "steps", "timeline", "cards"):
        assert f"```{name}\n" in g, name                    # a real fenced example: the fence name alone on its line
    assert "with JSON" not in g and "never invent" in g


def test_sloppy_but_readable_blocks_are_still_drawn(out):
    assert "wv-steps" in out["withJson"] and "wv-fail" not in out["withJson"]     # "with JSON {" prefix and a trailing comma
    assert "wv-salvage" in out["salvaged"] and "نص أول" in out["salvaged"] and "نص ثان" in out["salvaged"]
    assert "wv-fail" in out["cutOff"] and "wv-compare" not in out["cutOff"]       # a reply cut off mid-block says so
    assert "wv-loading" in out["cutOffStreaming"] and "wv-fail" not in out["cutOffStreaming"]


def test_formulas(out):
    assert out["inlineMath"].count('data-kind="imath"') == 3 and 'data-display="1"' in out["inlineMath"]
    assert "x^2 - 5x + 6 = 0" in out["inlineMath"]
    assert "imath" not in out["prices"]                                          # prices are not formulas
    assert out["blockMath"].count('data-kind="math"') == 1 and "begin{aligned}" in out["blockMath"]


def test_chart_numbers_are_checked_against_what_the_user_gave(out):
    assert "✓" in out["provAll"] and "wv-src ok" in out["provAll"]
    assert "wv-src ok" in out["provArabicDigits"]                                # ٤٠٠٠ is 4000
    assert "بعض الأرقام" in out["provSome"]
    assert "من معرفة النموذج" in out["provNoNumbers"]                            # nothing in the conversation: say so
    assert "ok" not in out["provNone"].split("wv-src")[-1] and "لم أجد" not in out["provNone"]  # no context known: no claim either way
