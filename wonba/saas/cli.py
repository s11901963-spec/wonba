"""`wonba saas ...` commands: run the multi-user web platform, create the owner account."""
from __future__ import annotations

import getpass
import os
import sys
import time
from pathlib import Path


def add_parser(sub):
    s = sub.add_parser("saas", help="multi-user web platform: accounts, subscriptions, owner dashboard, devices")
    s.add_argument("action", choices=["serve", "init-owner"])
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8800)
    s.add_argument("--base-url", dest="base_url", default=None, help="public URL, e.g. https://app.example.com")
    s.add_argument("--data-dir", dest="saas_data_dir", default=None, help="platform data folder")
    s.set_defaults(fn=run)


def _data_dir(args) -> Path:
    if getattr(args, "saas_data_dir", None):
        return Path(args.saas_data_dir).expanduser()
    if getattr(args, "data_dir", None):
        return Path(args.data_dir).expanduser() / "saas"
    from ..config import default_data_dir
    return default_data_dir() / "saas"


def run(args) -> int:
    from .server import SaasApp, serve
    data = _data_dir(args)
    if args.action == "init-owner":
        email = input("Owner email / بريد المالك: ").strip()
        pw = getpass.getpass("Owner password / كلمة مرور المالك: ")
        if pw != getpass.getpass("Repeat / أعد كتابتها: "):
            print("✗ passwords differ / كلمتا المرور غير متطابقتين", file=sys.stderr)
            return 1
        app = SaasApp(data, args.base_url or f"http://{args.host}:{args.port}")
        try:
            res = app.auth.ensure_owner(email, pw)
        except Exception as e:  # noqa: BLE001
            print(f"✗ {e}", file=sys.stderr)
            return 1
        print(f"✓ owner ready: {res['email']} (password stored only as a scrypt hash in {data / 'saas.db'})")
        return 0
    app, srv = serve(data, args.host, args.port, args.base_url)
    host, port = srv.server_address[:2]
    print(f"WONBA platform → http://{host}:{port}/   (data: {data})", flush=True)
    if app.module_errors:
        for k, v in app.module_errors.items():
            print(f"  ! {k}: {v}", file=sys.stderr)
    if not app.store.one("SELECT id FROM users WHERE role='owner'"):
        print("  ! no owner yet: run `wonba saas init-owner` or set WONBA_OWNER_EMAIL / WONBA_OWNER_PASSWORD", file=sys.stderr)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.shutdown()
    return 0
