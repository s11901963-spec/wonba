"""Real screenshots of the live WONBA site.

Opens the published site, asks the real server one question at the chosen level,
waits for the real answer and saves pictures (wide and phone) into shots/.
Exits with an error when no answer arrives, so a failed run is never shown as a success.
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = os.environ.get("SITE", "https://s11901963-spec.github.io/wonba/")
LEVEL = os.environ.get("LEVEL", "fast")
QUESTION = os.environ.get("Q", "اكتب لي كود HTML لزر أزرق بسيط")
PAGE = os.environ.get("PAGE", "app.html")
OUT = Path("shots")
OUT.mkdir(exist_ok=True)
stamp = time.strftime("%Y%m%d-%H%M%S")


def last_answer(pg):
    """Text of the newest message that is not the user's own."""
    return pg.evaluate("""() => {
        const ms = [...document.querySelectorAll('#msgs .m')].filter(m => !m.classList.contains('u'));
        return ms.length ? ms[ms.length - 1].innerText.trim() : '';
    }""")


errors = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1280, "height": 900}, locale="ar")
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(SITE + PAGE, wait_until="load", timeout=60000)
    pg.wait_for_timeout(2000)
    pg.screenshot(path=str(OUT / f"{stamp}-0-open.png"))
    try:
        pg.select_option("#mPick", "tier:" + LEVEL)
    except Exception as e:  # the picker may still be loading the levels
        print("level picker:", e)
    pg.fill("#inp", QUESTION)
    pg.click("#send")
    pg.wait_for_timeout(1500)
    deadline = time.time() + 180
    while time.time() < deadline and pg.is_disabled("#send"):
        pg.wait_for_timeout(1000)
    pg.wait_for_timeout(1500)
    answer = last_answer(pg)
    pg.screenshot(path=str(OUT / f"{stamp}-1-answer-{LEVEL}.png"))
    previews = pg.locator("#msgs .md-prev").count()
    if previews:  # an HTML answer: open its live preview inside the chat and picture it too
        pg.locator("#msgs .md-prev").last.click()
        pg.wait_for_timeout(2500)
        pg.locator("#msgs iframe.md-frame").last.scroll_into_view_if_needed()
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(OUT / f"{stamp}-1b-preview-{LEVEL}.png"))
    site_url = ""
    if pg.locator("#msgs .md-pub").count():  # turn the page in the answer into a website and visit it
        pg.locator("#msgs .md-pub").last.click()
        try:
            pg.wait_for_selector("#msgs .pub-row a", timeout=30000)
            site_url = pg.locator("#msgs .pub-row a").last.inner_text()
            pg.locator("#msgs .pub-row").last.scroll_into_view_if_needed()
            pg.screenshot(path=str(OUT / f"{stamp}-1c-published-{LEVEL}.png"))
            q = pg.context.new_page()
            q.goto(site_url, wait_until="load", timeout=60000)
            q.wait_for_timeout(1500)
            q.screenshot(path=str(OUT / f"{stamp}-1d-website.png"))
            q.close()
        except Exception as e:
            print("PUBLISH FAILED:", e)
    pg.set_viewport_size({"width": 390, "height": 844})
    pg.wait_for_timeout(800)
    pg.screenshot(path=str(OUT / f"{stamp}-2-phone-{LEVEL}.png"))
    codes = pg.locator("#msgs .md-code").count()
    # the conversation history: after a reload the chat is still there, and it is listed under 💬
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.reload(wait_until="load")
    pg.wait_for_timeout(2500)
    restored = pg.locator("#msgs .m.u").count()
    if pg.locator("#chatsBtn").count():
        pg.click("#chatsBtn")
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / f"{stamp}-3-history.png"))
    listed = pg.locator("#chList .ch").count()
    b.close()

print("QUESTION:", QUESTION)
print("ANSWER:", answer[:2500])
print("CODE BLOCKS:", codes, "| PREVIEWS:", previews)
print("WEBSITE:", site_url or "none")
print("HISTORY: restored", restored, "message(s) after reload,", listed, "chat(s) listed")
print("PAGE ERRORS:", errors or "none")
for f in sorted(OUT.glob(stamp + "*.png")):
    print("PICTURE:", f.name, f.stat().st_size, "bytes")
if len(answer) < 10 or answer.startswith("✗"):
    sys.exit("no real answer arrived")
