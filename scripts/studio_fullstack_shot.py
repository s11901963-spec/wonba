"""The live WONBA Studio builds a full-stack app with the real models, in a real Chromium: one sentence, then the studio's
own end-to-end check of the app's server, the preview signed in, the server's view (routes, tables, log), and the ZIP run
on a real Node.js server with the same API check. Pictures and a report of what really happened go to the shots folder."""
import io, json, os, sys, tempfile, time, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wonba.dev import fullstack as fs  # noqa: E402

URL = os.environ.get("STUDIO_URL") or "https://s11901963-spec.github.io/wonba/build.html?solo=1"
OUT = Path(os.environ.get("OUT") or "shots")
ASK = os.environ.get("ASK") or ("متجر عطور إلكتروني كامل بخادم وقاعدة بيانات: حسابات للعملاء، منتجات من قاعدة البيانات مع بحث وفلتر بالفئة، "
                                "سلة وإتمام طلب يُحفظ في الخادم ويخصم المخزون، صفحة «طلباتي»، ولوحة مدير لإضافة المنتجات وتعديل الأسعار والمخزون "
                                "ومتابعة حالة الطلبات. الدفع الإلكتروني غير مربوط: الطلب يُحفظ بحالة «بانتظار الدفع».")
LEVEL = os.environ.get("LEVEL") or "strong"
EDIT = (os.environ.get("EDIT") or "أضف تقييمات للمنتجات: العميل المسجّل يعطي نجوم من 1 إلى 5 وتعليقاً، ومتوسط النجوم يظهر على كل منتج").strip()
EDIT = "" if EDIT == "-" else EDIT          # "-": no change after the build


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"url": URL, "level": LEVEL, "ask": ASK, "requests": []}
    t0 = time.time()
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="ar", accept_downloads=True)
        pg = ctx.new_page()

        def timeline():
            """the studio's own record since the last call: each model call (seconds, characters sent and received, the
            routes tried) and each check (seconds to start the server, to check the accounts, to run the pages)"""
            try:
                tl = pg.evaluate("() => WONBA_STUDIO.timeline || []")
            except Exception:  # noqa: BLE001
                return []
            out, seen_tl[0] = tl[seen_tl[0]:], len(tl)
            return out

        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
        starts = {}
        replies = []
        phase = ["build"]                      # which part of the run a request to the model belongs to
        phase_t0 = [time.time()]               # when that part started
        seen_tl = [0]                          # how much of the studio's timeline was already read
        pg.on("request", lambda r: starts.__setitem__(r, time.time()) if "/api/chat" in r.url else None)

        def done(r):
            if "/api/chat" not in r.url:
                return
            try:
                body = json.loads(r.request.post_data or "{}")
            except ValueError:
                body = {}
            msgs = body.get("messages") or [{}]
            last = msgs[-1].get("content", "")
            kind = "fix" if "PROBLEMS:" in last else "build" if "BUILD REQUEST" in last else "change" if "CHANGE REQUEST" in last else "other"
            try:
                ch = (r.json().get("choices") or [{}])[0]
                text, finish = (ch.get("message") or {}).get("content", ""), ch.get("finish_reason", "")
            except Exception:  # noqa: BLE001
                text, finish = "", ""
            started = starts.get(r.request, time.time())
            replies.append({"phase": phase[0], "kind": kind, "asked": last[-3000:], "reply": text})   # whole, to see why an edit did not apply
            # what was sent (the size of the request decides which routes can take it) and what came back
            report["requests"].append({"phase": phase[0], "kind": kind, "status": r.status, "s": round(time.time() - started, 1),
                                       "at": round(started - phase_t0[0], 1), "sent_chars": sum(len(str(m.get("content", ""))) for m in msgs),
                                       "system_chars": len(str(msgs[0].get("content", ""))) if msgs[0].get("role") == "system" else 0,
                                       "max_tokens": body.get("max_tokens"), "finish": finish,
                                       "route": r.headers.get("x-wonba-route", ""), "problems": last.split("PROBLEMS:", 1)[1][:2500] if "PROBLEMS:" in last else "",
                                       "reply_chars": len(text), "reply_head": text[:600]})
        pg.on("response", done)
        console = []
        pg.on("console", lambda m: console.append(f"{m.type}: {m.text[:300]}") if m.type in ("error", "warning") else None)
        pg.goto(URL, wait_until="domcontentloaded")
        try:
            pg.wait_for_selector("#starters button", timeout=60000)
        except Exception:
            pg.screenshot(path=str(OUT / "fs-0-not-loaded.png"))
            print("NOT LOADED", pg.url, "errors:", errors, "console:", console[:20], flush=True)
            raise
        try:                                   # the studio has opened (its checker and server engine loaded)
            pg.wait_for_function("() => document.body.dataset.ready === '1'", timeout=60000)
        except Exception:  # noqa: BLE001
            print("the studio gave no ready mark within 60 s; going on (a request made earlier waits for it)", flush=True)
        report["open_seconds"] = round(time.time() - t0, 1)
        tb = time.time()
        phase_t0[0] = tb
        pg.select_option("#level", LEVEL)
        pg.fill("#prompt", ASK)
        pg.press("#prompt", "Enter")
        pg.wait_for_function("() => document.querySelector('#go').disabled", timeout=10000)
        pg.wait_for_function("() => !document.querySelector('#go').disabled", timeout=1500000)
        pg.wait_for_timeout(3000)
        p = pg.evaluate("() => { const p = WONBA_STUDIO.project; return { files: Object.fromEntries(Object.entries(p.files)), versions: p.versions.length, name: p.name } }")
        files = p["files"]
        report["build_seconds"] = round(time.time() - tb, 1)
        report["studio_timeline"] = {"build": timeline()}
        report["files"] = {k: len(v) for k, v in files.items()}
        report["versions"] = p["versions"]
        report["fullstack"] = fs.is_fullstack(files)
        report["health"] = pg.inner_text("#health") if pg.is_visible("#health") else ""

        def issues():
            if not pg.is_visible("#health"):
                return []
            if not pg.is_visible("#issues"):
                pg.click("#health")
                pg.wait_for_timeout(300)
            out = pg.locator("#issues li").all_inner_texts() if pg.is_visible("#issues") else []
            if pg.is_visible("#issues"):
                pg.click("#health")
            return out
        report["issues"] = issues()
        report["server_pill"] = pg.inner_text("#srvPill") if pg.is_visible("#srvPill") else ""
        report["thread"] = pg.evaluate("() => [...document.querySelectorAll('#thread .msg')].map(n => n.className.replace('msg ', '') + ': ' + n.innerText.replace(/\\s+/g, ' ').slice(0, 400))")
        pg.screenshot(path=str(OUT / "fs-1-build.png"))
        print(json.dumps({k: report[k] for k in ("build_seconds", "files", "versions", "fullstack", "health", "server_pill")}, ensure_ascii=False), flush=True)
        if report["fullstack"]:
            # signed in inside the preview, through the app's own client helper
            try:
                pv = [f for f in pg.frames if f.parent_frame == pg.main_frame]
                target = None
                for f in pv:
                    try:
                        if f.evaluate("() => typeof auth === 'object' && !!document.body"):
                            target = f
                            break
                    except Exception:  # noqa: BLE001
                        pass
                if target:
                    who = target.evaluate("""async () => { try { return await auth.register({ email: 'owner-live@example.com', password: 'Live-check-123', name: 'Owner' }); }
                                              catch (e) { try { return await auth.login({ email: 'owner-live@example.com', password: 'Live-check-123' }); } catch (e2) { return 'ERR ' + e2.message; } } }""")
                    report["preview_account"] = who
                    pg.click("#reload")
                    pg.wait_for_timeout(4000)
                    pg.screenshot(path=str(OUT / "fs-2-preview-signed-in.png"))
            except Exception as e:  # noqa: BLE001
                report["preview_account_error"] = str(e)[:300]
            pg.click("#srvTab")
            pg.wait_for_timeout(2500)
            report["routes"] = pg.inner_text("#srvRoutes")
            report["tables"] = pg.inner_text("#srvTables")
            pg.screenshot(path=str(OUT / "fs-3-server.png"))
            # the ZIP on a real Node.js server
            pg.click("[data-view=prev]")
            with pg.expect_download(timeout=60000) as dl:
                pg.click("#zip")
            z = zipfile.ZipFile(io.BytesIO(Path(dl.value.path()).read_bytes()))
            exported = {n: z.read(n).decode("utf-8") for n in z.namelist()}
            report["zip_files"] = sorted(exported)
            d = Path(tempfile.mkdtemp(prefix="wonba-live-"))
            for n, c in exported.items():
                (d / n).parent.mkdir(parents=True, exist_ok=True)
                (d / n).write_text(c, encoding="utf-8")
            try:
                app = fs.start(d)
                try:
                    report["node_check"] = fs.api_check(app.url, exported)
                    np = ctx.new_page()
                    np.goto(app.url, wait_until="load", timeout=30000)
                    np.wait_for_timeout(2500)
                    np.screenshot(path=str(OUT / "fs-4-on-node.png"))
                    report["node_title"] = np.title()
                    np.close()
                    report["node_log_tail"] = app.log[-15:]
                finally:
                    app.stop()
            except Exception as e:  # noqa: BLE001
                report["node_error"] = str(e)[:1500]
            (OUT / "fs-app.json").write_text(json.dumps(files, ensure_ascii=False, indent=1), encoding="utf-8")
            # a change by words to the running app: a new table, new routes, new parts of the pages
            if EDIT:
                t1 = time.time()
                phase[0] = "edit"
                phase_t0[0] = t1
                timeline()                     # the checks run between the build and the change are not the change's
                pg.click("[data-view=prev]")
                pg.fill("#prompt", EDIT)
                pg.press("#prompt", "Enter")
                pg.wait_for_function("() => document.querySelector('#go').disabled", timeout=10000)
                pg.wait_for_function("() => !document.querySelector('#go').disabled", timeout=1500000)
                pg.wait_for_timeout(3000)
                p2 = pg.evaluate("() => { const p = WONBA_STUDIO.project; return { files: Object.fromEntries(Object.entries(p.files)), versions: p.versions.length } }")
                changed = sorted(k for k, v in p2["files"].items() if files.get(k) != v)
                report["studio_timeline"]["edit"] = timeline()
                report["edit"] = {"ask": EDIT, "seconds": round(time.time() - t1, 1), "versions": p2["versions"], "changed": changed,
                                  "health": pg.inner_text("#health") if pg.is_visible("#health") else "", "issues": issues(),
                                  "server_pill": pg.inner_text("#srvPill") if pg.is_visible("#srvPill") else "",
                                  "thread_tail": pg.evaluate("() => [...document.querySelectorAll('#thread .msg')].slice(-4).map(n => n.className.replace('msg ', '') + ': ' + n.innerText.replace(/\\s+/g, ' ').slice(0, 400))")}
                pg.screenshot(path=str(OUT / "fs-5-after-edit.png"))
                pg.click("#srvTab")
                pg.wait_for_timeout(2500)
                report["edit"]["routes"] = pg.inner_text("#srvRoutes")
                report["edit"]["tables"] = pg.inner_text("#srvTables")
                pg.screenshot(path=str(OUT / "fs-6-server-after-edit.png"))
                (OUT / "fs-app-after-edit.json").write_text(json.dumps(p2["files"], ensure_ascii=False, indent=1), encoding="utf-8")
                print(json.dumps(report["edit"], ensure_ascii=False)[:3000], flush=True)
        report["page_errors"] = errors
        report["minutes"] = round((time.time() - t0) / 60, 1)
        # where the time went: waiting for the model (each request, with the routes the server tried) and the rest
        # (the studio's own check, applying the files, the preview)
        for name, total in (("build", report.get("build_seconds")), ("edit", (report.get("edit") or {}).get("seconds"))):
            qs = [q for q in report["requests"] if q["phase"] == name]
            if total is None or not qs:
                continue
            model = round(sum(q["s"] for q in qs), 1)
            slow = [part for q in qs for part in q["route"].split() if part.count(":") == 2 and float(part.split(":")[2].rstrip("s") or 0) >= 20 and part.split(":")[1] != "200"]
            checks = [x for x in report.get("studio_timeline", {}).get(name, []) if x.get("k") == "check"]
            report.setdefault("timing", {})[name] = {"total_s": total, "model_s": model, "studio_s": round(total - model, 1), "requests": len(qs),
                                                     "kinds": [q["kind"] for q in qs], "sent_chars": [q.get("sent_chars") for q in qs],
                                                     "checks": len(checks), "checks_s": round(sum(x.get("s", 0) for x in checks), 1),
                                                     "slow_failed_routes": slow}
        b.close()
    (OUT / "fs-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "fs-replies.json").write_text(json.dumps(replies, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("requests", "thread")}, ensure_ascii=False)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
