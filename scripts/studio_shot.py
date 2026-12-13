"""The live WONBA Studio with the real models, in a real Chromium: a first build from a sentence, a change by words, a change
to an element chosen in the preview, then publishing the whole site and opening its public address. Pictures of every
step and a report of what really happened (requests, times, the studio's own check) go to the shots folder."""
import json, os, re, sys, time
from pathlib import Path

URL = os.environ.get("STUDIO_URL") or "https://s11901963-spec.github.io/wonba/build.html?solo=1"
OUT = Path(os.environ.get("OUT") or "shots")
ASK = os.environ.get("ASK") or "موقع لمقهى اسمه «سنا»: قائمة مشروبات بالأسعار مع فلتر حسب النوع، سلة تحسب المجموع، وزر واتساب للطلب"
EDIT = os.environ.get("EDIT") or "خلّ الأزرار خضراء وأضف قسم آراء العملاء (عينة واضحة أنها تجريبية)"
PICK = os.environ.get("PICK") or "كبّر هذا العنوان وخلّه بخط عريض ولون بنفسجي"
LEVEL = os.environ.get("LEVEL") or "strong"


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"url": URL, "level": LEVEL, "steps": [], "requests": []}
    t_all = time.time()
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="ar")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
        starts = {}
        pg.on("request", lambda r: starts.__setitem__(r, time.time()) if "/api/chat" in r.url else None)

        def done(r):
            if "/api/chat" in r.url:
                try:
                    body = json.loads(r.request.post_data or "{}")
                    last = body.get("messages", [{}])[-1].get("content", "")
                    kind = "fix" if "PROBLEMS:" in last else "pick" if "THE USER SELECTED" in last else "change" if "CHANGE REQUEST" in last else "build" if "BUILD REQUEST" in last else "other"
                except ValueError:
                    kind = "?"
                try:
                    head = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content", "")[:1500]
                except Exception:  # noqa: BLE001
                    head = ""
                report["requests"].append({"kind": kind, "status": r.status, "s": round(time.time() - starts.get(r.request, time.time()), 1),
                                           "in_chars": len(r.request.post_data or ""), "route": r.headers.get("x-wonba-route", ""), "reply_head": head})
        pg.on("response", done)
        pg.goto(URL, wait_until="domcontentloaded")
        pg.wait_for_selector("#starters button", timeout=30000)
        pg.select_option("#level", LEVEL)

        def turn(name, text, pick_title=False):
            t = time.time()
            if pick_title:
                pg.click("#pickBtn")
                pg.wait_for_timeout(500)
                fr = pg.frame_locator("#preview")
                fr.locator("h1, h2").first.click(timeout=10000)
                pg.wait_for_selector("#pickChip:not([hidden])", timeout=10000)
            n0 = pg.evaluate("() => WONBA_STUDIO.project.versions.length")
            pg.fill("#prompt", text)
            pg.press("#prompt", "Enter")
            pg.wait_for_function("() => document.querySelector('#go').disabled", timeout=10000)
            pg.wait_for_function("() => !document.querySelector('#go').disabled", timeout=600000)
            pg.wait_for_timeout(1500)
            p = pg.evaluate("() => WONBA_STUDIO.project")
            msgs = pg.evaluate("() => [...document.querySelectorAll('#thread .msg')].map(n => n.className.replace('msg ', '') + ': ' + n.innerText.replace(/\\s+/g, ' ').slice(0, 300))")
            step = {"step": name, "seconds": round(time.time() - t, 1), "versions": len(p["versions"]), "new_versions": len(p["versions"]) - n0,
                    "files": sorted(p["files"]), "health": pg.inner_text("#health") if pg.is_visible("#health") else "", "thread_tail": msgs[-4:]}
            report["steps"].append(step)
            print(json.dumps(step, ensure_ascii=False), flush=True)
            pg.screenshot(path=str(OUT / f"studio-{name}.png"))
            pg.set_viewport_size({"width": 1440, "height": 900})
            return step

        turn("1-build", ASK)
        turn("2-edit", EDIT)
        turn("3-pick", PICK, pick_title=True)
        # the phone view of the result
        pg.click("#devs button[data-w='390']")
        pg.wait_for_timeout(1500)
        pg.screenshot(path=str(OUT / "studio-4-phone.png"))
        # publishing the whole site, then its public address
        pg.click("#pubBtn")
        pg.click("#pubWonba")
        try:
            pg.wait_for_selector("#pubOut a", timeout=60000)
            url = pg.get_attribute("#pubOut a", "href")
            report["published"] = url
            pp = ctx.new_page()
            pp.goto(url, wait_until="load", timeout=60000)
            pp.wait_for_timeout(2500)
            pp.screenshot(path=str(OUT / "studio-5-published.png"))
            report["published_title"] = pp.title()
            links = pp.evaluate("() => [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')).filter(h => /\\.html/.test(h)).slice(0, 5)")
            report["published_links"] = links
            pp.close()
        except Exception as e:  # noqa: BLE001
            report["published_error"] = str(e)[:300] + " | " + pg.inner_text("#pubOut")
        report["page_errors"] = errors
        report["minutes"] = round((time.time() - t_all) / 60, 1)
        b.close()
    (OUT / "studio-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "steps"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
