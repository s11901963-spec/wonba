"""`wonba device pair|run|status|unpair` - hooked into wonba/cli.py via add_parser(sub)."""
from __future__ import annotations

import json
import platform
import signal
import threading


def add_parser(sub):
    p = sub.add_parser("device", help="ربط هذا الكمبيوتر بحسابك على منصة WONBA وتنفيذ المهام المرسلة من الموقع")
    p.add_argument("action", choices=["pair", "run", "status", "unpair"])
    p.add_argument("--server", default="", help="رابط المنصة، مثل https://wonba.example.com")
    p.add_argument("--code", default="", help="رمز الربط من صفحة الأجهزة")
    p.add_argument("--name", default=platform.node(), help="اسم هذا الجهاز")
    p.add_argument("--local-approve", action="store_true", help="اسمح بالموافقة من هذه الطرفية أيضاً")
    p.add_argument("--insecure", action="store_true", help="اسمح بـ http غير المشفر لخادم بعيد (غير مستحسن)")
    p.set_defaults(fn=cmd_device)
    return p


def _app(args, modules=None):
    from ..app import App
    return App(data_dir=getattr(args, "data_dir", None), workspace=getattr(args, "workspace", None),
               offline=True if getattr(args, "offline", False) else None, modules=modules)


def _out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_device(args) -> int:
    from .agent import DeviceAgent, Http, load_identity, pair, unpair
    if args.action == "pair":
        if not args.server or not args.code:
            _out({"ok": False, "error": "--server and --code are required"})
            return 2
        app = _app(args, modules=[])
        try:
            _out({"ok": True, **pair(args.server, args.code, args.name, app.data_dir, args.insecure)})
            return 0
        except Exception as e:  # noqa: BLE001
            _out({"ok": False, "error": str(e)})
            return 1
        finally:
            app.close()
    if args.action == "status":
        app = _app(args, modules=[])
        ident = load_identity(app.data_dir)
        app.close()
        if not ident:
            _out({"ok": False, "paired": False})
            return 1
        info = {"ok": True, "paired": True, "server": ident["server"], "device_id": ident["device_id"], "name": ident["name"]}
        try:
            info["server_view"] = Http(ident["server"], ident["token"]).call("GET", "/api/device/me", timeout=15)["device"]
        except Exception as e:  # noqa: BLE001
            info["server_view"] = f"unreachable or revoked: {e}"
        _out(info)
        return 0
    if args.action == "unpair":
        app = _app(args, modules=[])
        try:
            res = unpair(app.data_dir)
        finally:
            app.close()
        _out(res)
        return 0 if res.get("ok") else 1
    # run
    app = _app(args)
    ident = load_identity(app.data_dir)
    if not ident:
        _out({"ok": False, "error": "not paired: run `wonba device pair --server URL --code CODE` first"})
        app.close()
        return 1
    stop = threading.Event()
    try:
        signal.signal(signal.SIGINT, lambda *a: stop.set())
    except Exception:
        pass
    agent = DeviceAgent(app, ident["server"], ident["token"], local_approve=args.local_approve,
                        log=lambda m: print("[WONBA device]", m, flush=True))
    reason = agent.run_forever(stop)
    app.close()
    print("[WONBA device] exited:", reason)
    return 0 if reason == "stopped" else 3
