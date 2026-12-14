"""Skill dependency manager: what a skill needs (other skills, Python modules, programs) and in which order.

resolve(manager, name) -> {ok, order, missing_skills, inactive_skills, missing_python, missing_tools, version_conflicts, cycle}
Nothing is installed here: missing parts are reported so the caller can ask (installs always need approval).
"""
from __future__ import annotations

import importlib.util
import re
import shutil

_DEP = re.compile(r"^([a-z0-9][a-z0-9-]*)\s*(?:(>=|==)\s*([\w.]+))?$")


def _ver(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"[.\-]", str(v or "0")))


def _ok_version(have: str, op: str, want: str) -> bool:
    if not op:
        return True
    try:
        return _ver(have) == _ver(want) if op == "==" else _ver(have) >= _ver(want)
    except TypeError:            # mixed text/number versions (commit ids): only exact equality is meaningful
        return str(have) == str(want) if op == "==" else True


def resolve(sk, name: str) -> dict:
    mans = sk.manifests()
    out = {"ok": True, "name": name, "order": [], "missing_skills": [], "inactive_skills": [], "missing_python": [],
           "missing_tools": [], "version_conflicts": [], "cycle": []}
    if name not in mans:
        return {**out, "ok": False, "missing_skills": [name]}
    state, stack = {}, []

    def visit(n: str):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            out["cycle"] = stack[stack.index(n):] + [n]
            return
        state[n] = 1
        stack.append(n)
        man = mans[n]
        for d in man["dependencies"]["skills"]:
            m = _DEP.match(d.strip())
            if not m:
                continue
            dn, op, want = m.group(1), m.group(2) or "", m.group(3) or ""
            if dn not in mans:
                out["missing_skills"].append(dn)
                continue
            if not _ok_version(mans[dn]["version"], op, want):
                out["version_conflicts"].append(f"{n} needs {dn} {op} {want}, installed {mans[dn]['version']}")
            if not sk.is_enabled(dn):
                out["inactive_skills"].append(dn)
            visit(dn)
        for mod in man["dependencies"]["python"]:
            if importlib.util.find_spec(mod) is None and mod not in out["missing_python"]:
                out["missing_python"].append(mod)
        for prog in man["dependencies"]["tools"]:
            if shutil.which(prog) is None and prog not in out["missing_tools"]:
                out["missing_tools"].append(prog)
        stack.pop()
        state[n] = 2
        out["order"].append(n)

    visit(name)
    out["ok"] = not (out["missing_skills"] or out["missing_python"] or out["missing_tools"] or out["version_conflicts"]
                     or out["cycle"] or out["inactive_skills"])
    return out
