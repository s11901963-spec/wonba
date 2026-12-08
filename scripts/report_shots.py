"""Pictures of the live WONBA site for reports: every main page on a computer and on a phone, and one real answer in the
assistant. Saved to the folder given in OUT."""
import os, sys, time
from pathlib import Path

BASE = os.environ.get("BASE") or "https://s11901963-spec.github.io/wonba/"
OUT = Path(os.environ.get("OUT") or "out")
PAGES = ["index.html", "app.html", "build.html", "evolution.html", "download.html"]
ASK = os.environ.get("ASK") or "اكتب لي خطة مذاكرة أسبوعية مختصرة لطالب ثانوي في جدول"


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        for name, vp, scale in (("desk", {"width": 1440, "height": 900}, 1), ("phone", {"width": 390, "height": 844}, 2)):
            ctx = b.new_context(viewport=vp, device_scale_factor=scale, locale="ar", is_mobile=name == "phone", has_touch=name == "phone")
            pg = ctx.new_page()
            for p in PAGES:
                try:
                    pg.goto(BASE + p, wait_until="networkidle", timeout=45000)
                except Exception:  # noqa: BLE001 - a page that keeps a connection open is pictured as it is
                    pass
                pg.wait_for_timeout(2500)
                pg.screenshot(path=str(OUT / f"{name}-{p.replace('.html', '')}.png"))
                print("shot", name, p, flush=True)
            if name == "desk":
                try:
                    pg.goto(BASE + "app.html", wait_until="domcontentloaded", timeout=45000)
                    pg.wait_for_selector("#inp", timeout=20000)
                    pg.fill("#inp", ASK)
                    pg.keyboard.press("Enter")
                    t = time.time()
                    pg.wait_for_function("() => !document.querySelector('#send').disabled && document.querySelectorAll('#msgs .m').length >= 2", timeout=150000)
                    pg.wait_for_timeout(1500)
                    print("answer in", round(time.time() - t, 1), "s", flush=True)
                except Exception as e:  # noqa: BLE001
                    print("answer:", str(e)[:200], flush=True)
                pg.screenshot(path=str(OUT / "desk-answer.png"))
            ctx.close()
        b.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
