"""Blender skill: run bpy scripts with `blender --background --python` through the live terminal."""
import glob
import os
import shutil
import time
from pathlib import Path

from wonba.agent.tools import Tool
from wonba.core.risk import Assessment


def find_blender() -> str:
    exe = shutil.which("blender")
    if exe:
        return exe
    pats = [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Blender Foundation", "Blender*", "blender.exe"),
            "/Applications/Blender.app/Contents/MacOS/Blender", "/snap/bin/blender"]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return ""


def register(reg, app):
    def run(a, ctx):
        exe = find_blender()
        if not exe:
            return {"ok": False, "error": "Blender is not installed (tool_install blender, or install it from blender.org)"}
        if getattr(app, "terminal", None) is None:
            return {"ok": False, "error": "terminal engine unavailable"}
        d = Path(app.workspace) / "blender"
        d.mkdir(parents=True, exist_ok=True)
        script = d / f"script_{time.strftime('%Y%m%d_%H%M%S')}.py"
        script.write_text(a["script"], encoding="utf-8")
        res = app.terminal.run(f'"{exe}" --background --factory-startup --python "{script}"', cwd=str(d),
                               timeout=int(a.get("timeout", 900)), task_id=ctx.task_id, title="Blender", preapproved=True)
        out = a.get("output")
        if out:
            res["output_exists"] = Path(out if os.path.isabs(out) else d / out).exists()
        res["script"] = str(script)
        return res

    reg.register(Tool("blender_run_script", "Run a Blender Python (bpy) script headless; returns real terminal output.",
                      {"type": "object", "properties": {"script": {"type": "string"}, "output": {"type": "string"},
                                                        "timeout": {"type": "integer"}}, "required": ["script"]},
                      run, assess=lambda a, c: Assessment({"execute"}, ["runs a Blender script"]), group="skills",
                      summary=lambda a: "run Blender script"))


def selftest(app):
    exe = find_blender()
    return {"ok": bool(exe), "detail": exe or "Blender is not installed on this computer (install it from blender.org)"}
