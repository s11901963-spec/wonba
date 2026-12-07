"""WONBA command line. Every command drives the real engine (same approvals, audit and undo as the UI)."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__


def _out(obj, as_json=False):
    if as_json or not isinstance(obj, str):
        print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))
    else:
        print(obj)


def _make_app(args, modules=None):
    from .app import App
    return App(data_dir=args.data_dir, workspace=args.workspace, offline=True if args.offline else None, modules=modules)


def _need(app, name):
    obj = getattr(app, name, None)
    if obj is None:
        _out({"ok": False, "error": f"module '{name}' not available: {app.module_errors.get(name, 'not loaded')}"})
        sys.exit(2)
    return obj


def _admin_guard(args, app=None):
    from .config import is_admin
    allowed = getattr(args, "allow_admin", False) or os.environ.get("WONBA_ALLOW_ADMIN") == "1" \
        or (app is not None and app.settings.get("allow_admin"))
    if is_admin() and not allowed:
        print("رفض التشغيل: WONBA لا يعمل بصلاحيات المدير افتراضياً (Administrator/root).\n"
              "Refused: WONBA does not run elevated by default. Use --allow-admin only if you really mean it.")
        sys.exit(3)


# --------------------------------------------------------------------------- live console output
class ConsolePrinter:
    """Prints real engine events: tool calls, terminal bytes, assistant messages."""

    def __init__(self, app, show_terminal=True):
        self.app, self.show_terminal = app, show_terminal
        self.lock = threading.Lock()
        app.events.subscribe(self)

    def __call__(self, ev):
        t = ev["type"]
        with self.lock:
            if t == "term_start" and self.show_terminal:
                print(f"\n\033[36m── [WONBA] {ev.get('shell', '')} @ {ev.get('cwd', '')} (pid {ev.get('pid')}, {ev.get('backend')})\n$ "
                      f"{ev.get('command') or '(interactive shell)'}\033[0m", flush=True)
            elif t == "term_output" and self.show_terminal:
                sys.stdout.write(ev.get("data", ""))
                sys.stdout.flush()
            elif t == "term_exit" and self.show_terminal:
                print(f"\n\033[36m── exit {ev.get('exit_code')} ({ev.get('status')}, {ev.get('duration', 0):.2f}s)\033[0m", flush=True)
            elif t == "tool_start":
                print(f"\033[33m▶ {ev['tool']}: {ev.get('summary', '')}\033[0m", flush=True)
            elif t == "tool_end":
                mark = "✓" if ev.get("ok") else "✗"
                print(f"\033[33m{mark} {ev['tool']} ({ev.get('status')}, {ev.get('duration')}s) {ev.get('error') or ''}\033[0m", flush=True)
            elif t == "assistant_message":
                print(("\n" if ev.get("final") else "") + str(ev.get("text", "")), flush=True)
            elif t == "task_step":
                print(f"  • {ev.get('title') or ev.get('step')}: {ev.get('status')} {ev.get('detail') or ''}", flush=True)
            elif t == "task_status":
                print(f"[task {ev.get('task_id')}] {ev.get('status')} verified={ev.get('verified')}", flush=True)
            elif t == "download_progress":
                tot = ev.get("total") or 0
                pct = f"{100 * ev.get('done', 0) / tot:5.1f}%" if tot else f"{ev.get('done', 0)} B"
                print(f"\r  ↓ {pct} {ev.get('url', '')[:60]}", end="", flush=True)
            elif t == "stopped" and ev.get("reason") != "shutdown":
                print(f"\n\033[31m⏹ STOPPED: {ev.get('reason')}\033[0m", flush=True)


def cli_approver(req):
    print(f"\n\033[1;33m⚠ موافقة مطلوبة / approval needed [{', '.join(req.categories)}]\033[0m\n  {req.tool}: {req.summary}")
    for r in req.reasons:
        print("   -", r)
    if not sys.stdin or not sys.stdin.isatty():
        print("  (no interactive terminal -> denied)")
        return False, "once"
    opts = "[y] نعم مرة  [t] نعم لبقية المهمة  [n] لا" if req.grantable else "[y] نعم  [n] لا"
    try:
        ans = input(f"  {opts} > ").strip().lower()
    except EOFError:
        ans = "n"
    return ans in ("y", "yes", "t", "نعم", "ن"), ("task" if ans == "t" and req.grantable else "once")


def _interactive(app):
    app.approvals.interactive = cli_approver
    ConsolePrinter(app)


# --------------------------------------------------------------------------- commands
def cmd_serve(args):
    from .ui.server import UIServer
    app = _make_app(args)
    _admin_guard(args, app)
    port = args.port
    if port is None and app.platform == "ios":
        port = 8777          # a-Shell reserves 8765 for its relay server and 8443 for WASM
    ui = UIServer(app, args.host, port).start()
    hot = None
    if app.platform == "windows":
        try:
            from .core.stop import WindowsHotkey
            hot = WindowsHotkey(app.stop, app.settings.get("hotkey", "ctrl+alt+shift+x"))
            hot.start()
            hot.registered.wait(2)
        except Exception:  # noqa: BLE001
            hot = None
    print(f"WONBA {__version__} — واجهة: {ui.url}")
    if hot is not None and not hot.error:
        print(f"إيقاف طارئ من أي مكان: {app.settings.get('hotkey')}")
    print("Ctrl+C للإغلاق.", flush=True)
    if not args.no_browser and app.settings.get("ui.open_browser", True):
        open_ui(ui.url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        ui.stop()
        if hot:
            hot.shutdown()
        app.close()
    return 0


def find_edge() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.is_file():
                return str(p)
    return shutil.which("msedge")


def open_ui(url: str) -> str:
    if os.name == "nt":
        edge = find_edge()
        if edge:
            subprocess.Popen([edge, f"--app={url}", "--new-window"])
            return "edge-app"
    webbrowser.open(url)
    return "browser"


def _etier(args) -> str:
    """Built-in model tier for a level: 'max' runs on the strong model with deep thinking."""
    return "strong" if args.tier == "max" else (args.tier or "")


def cmd_chat(args):
    app = _make_app(args)
    _admin_guard(args, app)
    agent = _need(app, "agent")
    _interactive(app)
    print("WONBA chat — اكتب مهمتك، أو /help للأوامر المباشرة، أو exit للخروج.")
    while True:
        try:
            line = input("\nأنت › ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line.lower() in ("exit", "quit", "خروج"):
            break
        if not line:
            continue
        try:
            res = agent.direct(line) if line.startswith("/") else agent.run(line, level=getattr(args, "level", ""))
            if line.startswith("/"):
                _out(res)
        except KeyboardInterrupt:
            app.stop.trigger("ctrl+c")
            app.stop.reset()
    app.close()
    return 0


def cmd_run(args):
    app = _make_app(args)
    _admin_guard(args, app)
    agent = _need(app, "agent")
    _interactive(app)
    try:
        res = agent.run(" ".join(args.goal), level=args.level)
    except KeyboardInterrupt:
        app.stop.trigger("ctrl+c")
        res = {"ok": False, "status": "stopped"}
    _out(res)
    app.close()
    return 0 if isinstance(res, dict) and res.get("ok", True) else 1


def cmd_do(args):
    app = _make_app(args)
    agent = _need(app, "agent")
    _interactive(app)
    line = " ".join(args.line)
    res = agent.direct(line if line.startswith("/") else "/" + line)
    _out(res)
    app.close()
    return 0 if not isinstance(res, dict) or res.get("ok", True) else 1


def cmd_doctor(args):
    from .ui.doctor import doctor
    app = _make_app(args)
    rep = doctor(app, check_llm=not args.no_llm)
    if args.json:
        _out(rep, True)
    else:
        for c in rep["checks"]:
            print(f"{'✓' if c['ok'] else '✗'} {c['name']:<24} {c['detail']}")
    app.close()
    return 0 if rep["ok"] else 1


def cmd_audit(args):
    app = _make_app(args, modules=[])
    if args.action == "verify":
        res = app.audit.verify()
        _out(res)
        code = 0 if res.get("ok") else 1
    else:
        for r in app.audit.tail(args.n):
            print(f"#{r['seq']} {r['ts']} {r['type']} {r.get('tool', '')} {r.get('summary') or r.get('command') or ''} {r.get('status', '')}")
        code = 0
    app.close()
    return code


def cmd_undo(args):
    app = _make_app(args, modules=[])
    if args.action == "list":
        for u in app.undo.list(args.n, None if args.all else "available"):
            print(f"{u['id']}  {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(u['ts']))}  [{u['status']}] {u['description']}")
        res = {"ok": True}
    elif args.action == "apply":
        res = app.undo.undo(args.id, force=args.force)
        _out(res)
    else:
        res = {"ok": True, "results": app.undo.undo_last(args.n)}
        _out(res)
    app.close()
    return 0 if res.get("ok") else 1


def cmd_term(args):
    app = _make_app(args)
    term = _need(app, "terminal")
    _interactive(app)
    try:
        res = term.run(args.command, shell=args.shell, cwd=args.cwd or str(app.workspace), timeout=args.timeout, title="cli")
    except PermissionError as e:
        res = {"ok": False, "status": "refused", "error": str(e), "exit_code": 126}
    except KeyboardInterrupt:
        app.stop.trigger("ctrl+c")
        res = {"ok": False, "status": "killed", "exit_code": 130}
    if args.json:
        _out({k: v for k, v in res.items() if k != "output"})
    app.close()
    code = res.get("exit_code")
    return code if isinstance(code, int) and 0 <= code < 256 else 1


def cmd_site(args):
    app = _make_app(args)
    _admin_guard(args, app)
    pm = _need(app, "projects")
    _interactive(app)
    res = pm.build_website(args.name, args.description, template=args.template)
    _out(res)
    app.close()
    return 0 if res.get("ok") else 1


def cmd_github(args):
    app = _make_app(args)
    gh = _need(app, "github")
    _interactive(app)
    if args.action == "search":
        res = gh.search(args.arg, limit=args.limit)
    else:
        res = gh.clone(args.arg, dest=args.dest)
    _out(res)
    app.close()
    return 0 if not isinstance(res, dict) or res.get("ok", True) else 1


def cmd_tools(args):
    app = _make_app(args)
    tc = _need(app, "toolchain")
    _interactive(app)
    res = tc.detect() if args.action == "detect" else tc.install(args.name, offline_installer=args.installer)
    _out(res)
    app.close()
    return 0 if not isinstance(res, dict) or res.get("ok", True) else 1


def cmd_twin(args):
    app = _make_app(args)
    tw = _need(app, "twin")
    a = args.action
    if a == "inventory":
        res = tw.inventory()
    elif a == "snapshot":
        res = tw.snapshot()
    elif a == "diff":
        res = tw.diff()
    elif a == "impact":
        res = tw.predict_impact(json.loads(args.action_json))
    else:
        res = (getattr(tw, "health", None) or tw.monitor)()
    _out(res)
    app.close()
    return 0


def cmd_memory(args):
    app = _make_app(args)
    mem = _need(app, "memory")
    if args.action == "add":
        res = mem.remember(args.text, kind=args.kind, tags=args.tags)
    else:
        res = mem.search(args.text, limit=args.limit)
    _out(res)
    app.close()
    return 0


def cmd_skills(args):
    app = _make_app(args)
    sk = _need(app, "skills")
    if args.action == "list":
        res = sk.list()
    elif args.action == "create":
        res = sk.create(args.name, args.description or "")
    elif args.action == "install":
        app.approvals.interactive = lambda req: (input(f"\n⚠ {req.summary} — موافقة؟ [y/N] ").strip().lower() in ("y", "yes", "نعم"), "once")
        res = sk.install_package(args.name)
    else:
        res = getattr(sk, args.action)(args.name)
    _out(res)
    app.close()
    return 0


def _embedded_cli(args) -> int:
    """`wonba models embedded install|status|start|stop|use` and `wonba models import <gguf>` (النموذج المدمج)."""
    sub = args.id if args.action == "embedded" else "import"
    if getattr(args, "platform", False):             # the web platform's own server folder
        from .llm.embedded import EmbeddedModels
        from .saas.cli import _data_dir
        args.saas_data_dir = getattr(args, "saas_dir", None)
        app, emb = None, EmbeddedModels(_data_dir(args))
        emb.guard = lambda cats, summary, details, task_id="": _cli_confirm(summary, args)
    else:
        app = _make_app(args, modules=[])
        if app.models is None:
            _out({"ok": False, "error": app.module_errors.get("models", "model manager unavailable")}); app.close(); return 1
        emb = app.models.embedded
        app.approvals.interactive = lambda req: (_cli_yes(req.summary, args), "once")
    res: dict
    if sub == "install":
        res = {"ok": True, "steps": []}
        if args.binary or emb.runtime_binary() is None:
            r = emb.install_runtime(args.binary, args.gpu)
            res["steps"].append({"runtime": r})
            res["ok"] = bool(r.get("ok"))
        if res["ok"] and not args.no_model:
            tier = _etier(args) or emb.status()["recommended_tier"]
            r = emb.install_model(tier)
            res["steps"].append({"model": r})
            res["ok"] = bool(r.get("ok"))
    elif sub == "import":
        res = emb.import_url(args.id, _etier(args)) if re.match(r"^(https?://|hf:|[\w.-]+/[\w.-]+)", args.id) and not os.path.exists(args.id) \
            else emb.import_model(args.id, _etier(args))
        if res.get("ok") and not emb.runtime_binary():
            res["note"] = "الملف جاهز؛ ما زال محرك llama.cpp غير مثبّت: wonba models embedded install --binary <llama-server> أو بدون --binary للتنزيل"
    elif sub == "status":
        res = emb.status()
    elif sub == "start":
        res = emb.start(_etier(args))
        if res.get("ok"):                            # keep it alive in the foreground until Ctrl-C
            _out(res)
            print("llama-server is running on 127.0.0.1 (Ctrl-C to stop)", file=sys.stderr)
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                pass
            res = {"ok": True, "stopped": True}
    elif sub == "stop":
        res = emb.stop(_etier(args))
    elif sub == "use":
        res = {"ok": False, "error": "use: wonba models default embedded"} if app is None else app.models.set_default("embedded")
    else:
        res = {"ok": False, "error": "embedded: install | status | start | stop | use"}
    _out(res)
    if app is not None:
        app.close()
    else:
        emb.close()
    return 0 if res.get("ok", True) else 1


def _cli_yes(summary: str, args) -> bool:
    if getattr(args, "yes", False):
        return True
    return input(f"\n⚠ {summary} — موافقة؟ [y/N] ").strip().lower() in ("y", "yes", "نعم")


def _cli_confirm(summary: str, args):
    if not _cli_yes(summary, args):
        raise PermissionError("denied")


def cmd_models(args):
    if args.action in ("embedded", "import"):
        return _embedded_cli(args)
    app = _make_app(args, modules=[])
    m = app.models
    if m is None:
        _out({"ok": False, "error": app.module_errors.get("models", "model manager unavailable")}); app.close(); return 1
    a = args.action
    if a == "list":
        res = m.list()
    elif a == "add":
        res = m.add(args.id, args.kind, args.base_url or "", args.model or "", args.key_env or "",
                    None if args.paid is None else args.paid == "yes", args.daily_limit, args.tier, args.key_from)
    elif a == "connect":
        import getpass
        env = __import__("os").environ
        orca = env.get("ORCAROUTER_API_KEY", "") or getpass.getpass(
            "OrcaRouter key (sk-orca-…, not echoed; Enter to skip): ").strip()
        google = env.get("GEMINI_API_KEY", "") or getpass.getpass(
            "Google AI Studio key (AQ.… or AIza…, not echoed; Enter to skip): ").strip()
        res = m.connect(orca, google)
        if res["ok"] and not args.no_test:
            res["test"] = {pid: m.ping(pid) for pid in res["linked"]}
    elif a == "remove":
        res = m.remove(args.id)
    elif a == "default":
        res = m.set_default(args.id)
    elif a == "route":
        res = m.set_route(args.role, args.id)
    elif a == "fallback":
        res = m.set_fallback([x for x in (args.id or "").split(",") if x])
    elif a == "key":
        import getpass
        res = m.set_key(args.id, getpass.getpass("API key (not echoed, stored locally only): "))
    elif a == "model":
        res = m.update(args.id, model=args.model)
    elif a == "setup":
        from .llm.providers import setup_local_models
        app.close()
        app = _make_app(args)                      # needs the terminal module
        app.approvals.interactive = lambda req: (input(f"\n⚠ {req.summary} — موافقة؟ [y/N] ").strip().lower() in ("y", "yes", "نعم"), "once")
        res = setup_local_models(app, on_progress=lambda d: print(d.get("status", ""), d.get("completed", ""), end="\r"))
    elif a == "ping":
        res = m.ping(args.id)
    else:
        res = m.test(args.id)
    _out(res)
    app.close()
    return 0 if not (isinstance(res, dict) and res.get("ok") is False) else 1


def cmd_config(args):
    app = _make_app(args, modules=[])
    if args.action == "get":
        val = app.settings.get(args.key) if args.key else app.settings.data
        if isinstance(val, dict) and "llm" in val:
            val = json.loads(json.dumps(val))
            val["llm"]["api_key"] = "***" if val["llm"].get("api_key") else ""
        elif args.key and "api_key" in args.key and val:
            val = "***"
        _out(val, True)
    else:
        try:
            value = json.loads(args.value)
        except (json.JSONDecodeError, TypeError):
            value = args.value
        app.settings.set(args.key, value)
        app.audit.record("config_changed", via="cli", key=args.key)
        _out({"ok": True, args.key: "***" if "api_key" in args.key else app.settings.get(args.key)})
    app.close()
    return 0


def cmd_offline(args):
    app = _make_app(args, modules=[])
    app.set_offline(args.state == "on")
    app.audit.record("offline_changed", via="cli", offline=app.offline)
    _out({"ok": True, "offline": app.offline})
    app.close()
    return 0


# --------------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wonba", description="WONBA — local AI engine that executes real work, with approval.")
    p.add_argument("--version", action="version", version=f"WONBA {__version__}")
    p.add_argument("--data-dir", default=None, help="state folder (default: per-user app data)")
    p.add_argument("--workspace", default=None, help="isolated work folder for projects")
    p.add_argument("--offline", action="store_true", help="block every network tool for this run")
    p.add_argument("--allow-admin", action="store_true", help="allow running elevated (not recommended)")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="start the local UI")
    s.add_argument("--host", default=None)
    s.add_argument("--port", type=int, default=None)
    s.add_argument("--no-browser", action="store_true")
    s.set_defaults(fn=cmd_serve)
    LV = ["", "max", "strong", "medium", "light", "fast"]
    s = sub.add_parser("chat", help="interactive chat in this console")
    s.add_argument("--level", default="", choices=LV, help="model level: max|strong|medium|light|fast")
    s.set_defaults(fn=cmd_chat)
    s = sub.add_parser("run", help="run one task with the local model")
    s.add_argument("goal", nargs="+")
    s.add_argument("--level", default="", choices=LV, help="model level: max|strong|medium|light|fast")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("do", help="direct command without a model, e.g. do /run dir")
    s.add_argument("line", nargs="+")
    s.set_defaults(fn=cmd_do)
    s = sub.add_parser("doctor", help="check the environment")
    s.add_argument("--json", action="store_true")
    s.add_argument("--no-llm", action="store_true")
    s.set_defaults(fn=cmd_doctor)
    s = sub.add_parser("audit", help="audit log")
    s.add_argument("action", choices=["verify", "tail"])
    s.add_argument("-n", type=int, default=30)
    s.set_defaults(fn=cmd_audit)
    s = sub.add_parser("undo", help="undo journal")
    s.add_argument("action", choices=["list", "apply", "last"])
    s.add_argument("id", nargs="?")
    s.add_argument("-n", type=int, default=20)
    s.add_argument("--all", action="store_true")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_undo)
    s = sub.add_parser("term", help="run a real command with live output")
    s.add_argument("command")
    s.add_argument("--shell", default="auto")
    s.add_argument("--cwd", default=None)
    s.add_argument("--timeout", type=float, default=None)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_term)
    s = sub.add_parser("site", help="build, run and test a website")
    s.add_argument("name")
    s.add_argument("description")
    s.add_argument("--template", default="vite-site")
    s.set_defaults(fn=cmd_site)
    s = sub.add_parser("github", help="GitHub search / clone")
    s.add_argument("action", choices=["search", "clone"])
    s.add_argument("arg")
    s.add_argument("--dest", default=None)
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(fn=cmd_github)
    s = sub.add_parser("tools", help="detect / install developer tools")
    s.add_argument("action", choices=["detect", "install"])
    s.add_argument("name", nargs="?")
    s.add_argument("--installer", default=None, help="local installer file (offline install)")
    s.set_defaults(fn=cmd_tools)
    s = sub.add_parser("twin", help="digital twin of this computer")
    s.add_argument("action", choices=["inventory", "snapshot", "diff", "impact", "health"])
    s.add_argument("action_json", nargs="?", default="{}")
    s.set_defaults(fn=cmd_twin)
    s = sub.add_parser("memory", help="long-term memory")
    s.add_argument("action", choices=["add", "search"])
    s.add_argument("text")
    s.add_argument("--kind", default="note")
    s.add_argument("--tags", default="")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(fn=cmd_memory)
    s = sub.add_parser("skills", help="skills manager")
    s.add_argument("action", choices=["list", "enable", "disable", "create", "install"])
    s.add_argument("name", nargs="?")
    s.add_argument("--description", default="")
    s.set_defaults(fn=cmd_skills)
    s = sub.add_parser("models", help="model providers: local (Ollama, llama.cpp, LM Studio, iPad) or cloud (OpenAI, DeepSeek, Gemini, custom)")
    s.add_argument("action", choices=["list", "add", "remove", "default", "route", "fallback", "key", "model", "test", "setup", "embedded", "import", "connect", "ping"])
    s.add_argument("id", nargs="?", default="", help="provider id; for `embedded`: install|status|start|stop|use; for `import`: path to a .gguf")
    s.add_argument("--tier", default="", choices=["", "max", "strong", "medium", "light", "fast"],
                   help="level of a provider (max|strong|medium|light|fast) or a built-in model tier")
    s.add_argument("--binary", default="", help="embedded install: use an existing llama-server binary instead of downloading")
    s.add_argument("--gpu", default="cpu", choices=["cpu", "vulkan"], help="embedded install: llama.cpp build to download")
    s.add_argument("--no-model", dest="no_model", action="store_true", help="embedded install: runtime only")
    s.add_argument("--platform", action="store_true", help="act on the web platform's models folder (wonba saas data dir)")
    s.add_argument("--saas-dir", dest="saas_dir", default=None)
    s.add_argument("--yes", action="store_true", help="approve the download prompts of this command")
    s.add_argument("--kind", default="custom", choices=sorted(__import__("wonba.llm.providers", fromlist=["PRESETS"]).PRESETS))
    s.add_argument("--base-url", dest="base_url", default="")
    s.add_argument("--model", default="")
    s.add_argument("--key-env", dest="key_env", default="", help="NAME of the environment variable holding the key")
    s.add_argument("--key-from", dest="key_from", default="", help="use the key already stored for this provider id")
    s.add_argument("--no-test", dest="no_test", action="store_true", help="connect: do not send a test message")
    s.add_argument("--paid", choices=["yes", "no"], default=None)
    s.add_argument("--daily-limit", dest="daily_limit", type=int, default=0, help="max tokens per day (0 = none)")
    s.add_argument("--role", default="chat", choices=["chat", "code", "vision", "plan"])
    s.set_defaults(fn=cmd_models)
    s = sub.add_parser("config", help="get / set settings (dotted keys)")
    s.add_argument("action", choices=["get", "set"])
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.set_defaults(fn=cmd_config)
    s = sub.add_parser("offline", help="offline mode on/off")
    s.add_argument("state", choices=["on", "off"])
    s.set_defaults(fn=cmd_offline)
    # optional command groups provided by other packages (SaaS platform, desktop device agent)
    import importlib
    for _mod in ("wonba.saas.cli", "wonba.device.cli"):
        try:
            importlib.import_module(_mod).add_parser(sub)
        except ModuleNotFoundError as e:
            if e.name != _mod:
                print(f"[wonba] {_mod}: {e}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"[wonba] {_mod}: {type(e).__name__}: {e}", file=sys.stderr)
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "fn", None):
        p.print_help()
        return 0
    if args.cmd in ("undo",) and args.action == "apply" and not args.id:
        p.error("undo apply needs an id")
    if args.cmd == "config" and args.action == "set" and (args.key is None or args.value is None):
        p.error("config set needs KEY VALUE")
    if args.cmd in ("skills",) and args.action != "list" and not args.name:
        p.error("skill name required")
    if args.cmd == "tools" and args.action == "install" and not args.name:
        p.error("tool name required")
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
