"""Shared test helpers. Tests use real subsystems; only the human approver is automated."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wonba.app import App  # noqa: E402


def make_app(approve=True, modules=None, offline=False):
    """Create an App in a fresh temp data dir + workspace. approve: True|False|callable(req)->(bool,scope)."""
    tmp = Path(tempfile.mkdtemp(prefix="wonba-test-"))
    app = App(data_dir=tmp / "data", workspace=tmp / "ws", offline=offline, modules=modules)
    if callable(approve):
        app.approvals.interactive = approve
    else:
        app.approvals.interactive = lambda req: (bool(approve), "once")
    app._tmp = tmp
    return app


def cleanup(app):
    try:
        app.close()
    finally:
        shutil.rmtree(getattr(app, "_tmp", ""), ignore_errors=True)


def has_display():
    return bool(os.environ.get("DISPLAY"))
