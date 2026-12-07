"""Real prompts against the live server, drawn by the chat's own visual renderer (site/assets/visual.js).
For each request: the planner's suggestion, what the answer actually drew, broken blocks, charts without a source,
and a picture. Writes shots/visual/*.png and shots/visual/report.json (nothing here is invented: every answer is the server's)."""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "shots" / "visual"
UA = "WONBA-visual-check/1.0 (+https://s11901963-spec.github.io/wonba/)"
PROMPTS = [
    # explanations and science
    "كيف يعمل الإنترنت؟ اشرحه بشكل مبسط", "how does DNS resolution work?", "اشرح دورة الماء في الطبيعة", "كيف تعمل اللقاحات في الجسم؟",
    "explain photosynthesis simply",
    # comparisons
    "قارن بين React و Vue للمبتدئين", "وش الفرق بين الآيفون 16 والسامسونج S25؟", "Python vs JavaScript: which should I learn first?",
    "مزايا وعيوب السيارات الكهربائية", "SQL vs NoSQL databases",
    # how-to
    "كيف أثبت بايثون على ويندوز؟", "خطوات فتح سجل تجاري في السعودية", "how to deploy a static website on GitHub Pages step by step",
    # history
    "تاريخ الحاسوب باختصار", "timeline of the space race", "مراحل توحيد المملكة العربية السعودية",
    # data the user gives (charts must use only these numbers)
    "حلل مبيعاتي وارسمها: يناير 120، فبراير 150، مارس 90، أبريل 180 (بالألف ريال)",
    "plot my weekly running distance: Mon 5km, Tue 0, Wed 7, Thu 3, Fri 10",
    "توزيع ميزانيتي: سكن 4000، أكل 1500، مواصلات 800، ادخار 2000. وش رأيك؟",
    "ما نسبة سكان العالم في كل قارة؟",
    # math and code
    "حل المعادلة x^2 - 5x + 6 = 0 خطوة بخطوة", "what is the derivative of x^3 * sin(x)?",
    "ابني لي هيكل تطبيق مهام بـ React مع شرح المعمارية", "اكتب دالة بايثون ترتب قائمة بالفقاعات",
    "explain the architecture of a REST API with authentication",
    # tips and business
    "أهم نصائح النوم الصحي", "key features of a good landing page", "خطة تسويق لمقهى جديد",
    # should stay plain
    "هلا", "شكرا لك", "كم عمر الأرض؟", "اكتب لي بيت شعر عن البحر",
]


def ask(api, token, level, system, text):
    body = json.dumps({"model": f"wonba-{level}", "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
                       "temperature": 0.3, "max_tokens": 4000}).encode()
    h = {"Content-Type": "application/json", "User-Agent": UA,
         "x-wonba-purpose": "test"}   # tests never spend the visitors' free backup
    if token:
        h["Authorization"] = f"Bearer {token}"
    for attempt in range(3):
        try:
            j = json.loads(urllib.request.urlopen(urllib.request.Request(api + "/api/chat", data=body, headers=h), timeout=240).read())
            return (j.get("choices") or [{}])[0].get("message", {}).get("content") or "", bool(j.get("backup"))
        except urllib.error.HTTPError as e:
            msg = e.read()[:200].decode("utf-8", "replace")
            if e.code in (429, 502, 503, 504) and attempt < 2 and "اليومي" not in msg:
                time.sleep(10 * (attempt + 1)); continue
            return f"HTTP {e.code}: {msg}", False
        except Exception as e:  # noqa: BLE001
            if attempt < 2:
                time.sleep(8); continue
            return f"ERROR {e}", False
    return "", False


def main():
    api = os.environ["WONBA_API"].rstrip("/")
    token = os.environ.get("WONBA_TOKEN", "")
    level = os.environ.get("LEVEL", "strong")
    limit = int(os.environ.get("LIMIT", "0") or 0)
    prompts = PROMPTS[:limit] if limit else PROMPTS
    OUT.mkdir(parents=True, exist_ok=True)
    page_html = OUT / "_page.html"
    page_html.write_text(f"""<!doctype html><html lang="ar" dir="rtl" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<link rel="stylesheet" href="{(ROOT / 'site/assets/app-theme.css').as_uri()}"><link rel="stylesheet" href="{(ROOT / 'site/assets/visual.css').as_uri()}">
<style>body{{font-family:system-ui,'Segoe UI',Tahoma,sans-serif;color:var(--ink);padding:16px;max-width:820px;margin:auto}}
.q{{background:#2a2350;border-radius:12px;padding:10px 14px;margin:0 0 12px auto;width:fit-content;max-width:80%}}.a{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px}}</style>
<script src="{(ROOT / 'site/assets/visual.js').as_uri()}"></script></head><body><div id="m"></div></body></html>""", encoding="utf-8")
    rows = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME") or None, args=["--allow-file-access-from-files", "--no-sandbox"])
        pg = b.new_page(viewport={"width": 860, "height": 900})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(page_html.as_uri())
        for i, text in enumerate(prompts, 1):
            guide, hint, kinds = pg.evaluate("t => [WV.GUIDE, WV.plan(t).hint, WV.plan(t).kinds]", text)
            system = ("You are WONBA, a smart, friendly assistant. Answer the user's message directly, in the user's language and dialect. "
                      "Be natural and to the point. Never invent facts, numbers, links or contacts; if you are not sure, say so.\n" + guide + ("\n" + hint if hint else ""))
            t0 = time.time()
            answer, backup = ask(api, token, level, system, text)
            secs = round(time.time() - t0, 1)
            n_err = len(errs)
            pg.evaluate("([q, a]) => { WV.note(q, true); const m = document.getElementById('m'); m.innerHTML = ''; const d = document.createElement('div'); d.className = 'q'; d.textContent = q; m.append(d);"
                        " const e = document.createElement('div'); e.className = 'a'; e.innerHTML = WV.render(a); m.append(e); }", [text, answer])
            pg.wait_for_timeout(2500 if "```mermaid" in answer or "```math" in answer else 400)
            drawn = pg.evaluate("""() => { const a = document.querySelector('.a'); const c = s => a.querySelectorAll(s).length;
              return { diagram: c('.wv-diagram svg'), chart: c('.wv-chart'), compare: c('.wv-compare'), steps: c('.wv-steps'), timeline: c('.wv-timeline'),
                       cards: c('.wv-cards'), tree: c('.wv-tree'), math: c('.katex'), imath: c('.wv-imath .katex'), table: c('.wv-table'), failed: c('.wv-fail'), chart_without_source: c('.wv-src.warn') }; }""")
            shot = f"{i:02d}.png"
            pg.locator("#m").screenshot(path=str(OUT / shot))
            rows.append({"n": i, "prompt": text, "planned": kinds, "drawn": {k: v for k, v in drawn.items() if v}, "seconds": secs,
                         "backup": backup, "error": answer.startswith(("HTTP ", "ERROR ")) or not answer, "page_errors": errs[n_err:], "shot": shot,
                         "answer": answer[:4000]})
            print(f"{i:02d} {secs:>5}s planned={kinds} drawn={rows[-1]['drawn']} {'ERR ' + answer[:80] if rows[-1]['error'] else ''}", flush=True)
            time.sleep(float(os.environ.get("PACE", "2")))
        b.close()
    ok = [r for r in rows if not r["error"]]
    summary = {"level": level, "prompts": len(rows), "answered": len(ok), "backup_answers": sum(r["backup"] for r in rows),
               "with_visual": sum(1 for r in ok if any(k in r["drawn"] for k in ("diagram", "chart", "compare", "steps", "timeline", "cards", "tree", "math"))),
               "planned_and_drawn": sum(1 for r in ok if r["planned"] and r["drawn"]),
               "plain_when_not_planned": sum(1 for r in ok if not r["planned"] and not any(k != "table" for k in r["drawn"])),
               "not_planned": sum(1 for r in ok if not r["planned"]),
               "broken_blocks": sum(r["drawn"].get("failed", 0) for r in ok), "charts_without_source": sum(r["drawn"].get("chart_without_source", 0) for r in ok),
               "formulas": sum(r["drawn"].get("math", 0) for r in ok),
               "page_errors": sum(len(r["page_errors"]) for r in rows)}
    (OUT / "report.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    page_html.unlink()
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
