"""The dynamic skill tree: categories -> skills -> subskills, built only from what is installed.

Every entry comes from the skill folders, the registry (source, commit, license, versions), stored checks
(evidence.py) and the monitor. Nothing is invented: a category exists only when a skill is in it, counts are counts of
real skills by status, and there are no percentages. The tree follows the user's goals: categories that matter to
the goals (profile when the profile engine exists, else the current task) come first, and capabilities the goals
need that no active skill covers are listed apart under "gaps" (they are not skills).
"""
from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

from . import capabilities, spec
from .growth import covering


def _tests(sk, name: str) -> dict:
    out = {}
    for kind, r in sk.evidence.latest(name).items():
        d = r.get("detail") or {}
        out[kind] = {"ok": r["ok"], "at": r["at"], "model": r.get("model") or "", "task_id": r.get("task_id") or "",
                     "note": d.get("note") or "", "task": str(d.get("task") or "")[:200],
                     "problems": d.get("problems") or d.get("missing") or []}
    return out


def build_tree(sk, goals: list | None = None) -> dict:
    disc = sk.discover()
    statuses = sk.evidence.statuses()
    regs = {r["name"]: r for r in sk.registry.list()}
    goal_items, goal_source = list(goals or []), "task" if goals else ""
    if not goal_items:
        goal_items, goal_source = capabilities.profile_goals()
    wanted = capabilities.for_goals(goal_items)
    wanted_cats = [c["category"] for c in wanted]
    nodes, children = {}, {}
    for name, s in disc.items():
        m = spec.normalize(s["meta"], s["path"], s["builtin"])
        enabled = sk.is_enabled(name, s["meta"])
        st = statuses.get(name)
        status = (st["status"] if st else "installed") if enabled or (st and st["status"] == "failed") else "disabled"
        reg = regs.get(name)
        deps = m["dependencies"]
        try:
            mtime = Path(s["path"], "skill.json").stat().st_mtime
        except OSError:
            mtime = None
        src = dict(m["source"])
        if reg:
            src.update(kind="github", repo=reg["repo"], path=reg["path"], commit=reg["commit_sha"], license=reg["license"] or src["license"],
                       url=reg["url"] or src["url"])
        node = {
            "name": name, "id": m["id"], "title": m["title"], "description": m["description"][:400], "version": m["version"],
            "category": capabilities.category_of(m), "status": status, "enabled": enabled, "builtin": s["builtin"],
            "status_reason": (st or {}).get("reason", ""), "source": src, "risk": (reg or {}).get("risk", ""),
            "dependencies": deps, "permissions": m["permissions"], "handler": m["handler"]["kind"],
            "last_update": (reg or {}).get("updated_at") or mtime, "last_check": (st or {}).get("last_check"),
            "upstream_commit": (st or {}).get("upstream_sha") or "", "tests": _tests(sk, name),
            "versions_kept": len([v for v in (reg or {}).get("versions", []) if v.get("kept")]),
            "compatibility": {"missing_python": [d for d in deps["python"] if importlib.util.find_spec(d) is None],
                              "missing_tools": [d for d in deps["tools"] if shutil.which(d) is None],
                              "missing_skills": [d.split(">")[0].split("=")[0].strip() for d in deps["skills"]
                                                 if d.split(">")[0].split("=")[0].strip() not in disc]},
            "adapted": bool((m.get("adapted") or {}).get("adapted")), "capability": m.get("capability", ""),
            "subskills": spec.subskills(Path(s["path"])), "parent": m.get("parent", ""),
        }
        nodes[name] = node
        if node["parent"]:
            children.setdefault(node["parent"], []).append(name)
    for parent, kids in children.items():          # skills that declare a parent sit under it
        if parent in nodes:
            nodes[parent]["subskills"] = [{"name": k, "title": nodes[k]["title"], "kind": "skill", "status": nodes[k]["status"]}
                                          for k in sorted(kids)] + nodes[parent]["subskills"]
    top = [n for n in nodes.values() if not (n["parent"] and n["parent"] in nodes)]
    cats = {}
    for n in top:
        cats.setdefault(n["category"], []).append(n)
    order = list(dict.fromkeys(wanted_cats + list(capabilities.CATEGORIES)))
    rank = {"active": 0, "update_available": 1, "installed": 2, "failed": 3, "disabled": 4}
    categories = [{"id": c, "title": capabilities.CATEGORIES.get(c, c), "relevant": c in wanted_cats,
                   "skills": sorted(cats[c], key=lambda n: (rank.get(n["status"], 5), n["title"].lower()))}
                  for c in order if c in cats]
    gaps = [{"capability": c["id"], "title": c["title"], "category": c["category"],
             "category_title": capabilities.CATEGORIES.get(c["category"], "")} for c in wanted if not covering(sk, c)]
    counts = {"skills": len(nodes)}
    for n in nodes.values():
        counts[n["status"]] = counts.get(n["status"], 0) + 1
    counts["from_github"] = sum(1 for n in nodes.values() if n["source"].get("kind") == "github" and not n["builtin"])
    return {"ok": True, "categories": categories, "gaps": gaps, "counts": counts,
            "goals": {"source": goal_source, "items": [str(g)[:120] for g in goal_items][:8]},
            "incidents_open": len(sk.evidence.incidents(200, status="open"))}
