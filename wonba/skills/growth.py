"""Automatic growth of the skill tree.

For a task: 1 understand it, 2 the capabilities it needs (capabilities.match), 3 compare with ACTIVE skills, 4 the
missing ones, 5 search GitHub for each (discovery: SKILL.md files), 6 acquire and integrate the best candidate (the
approval card shows the real vetting and source; nothing is installed without the user's yes), 7 test it, 8 the tree
updates (it is built from the registry), 9 the original task runs (the orchestrator continues with the new skill's
instructions in its context).

Settings: skills_engine.auto_grow (true: do it during tasks; false: only plan), skills_engine.grow_quiet_days (a
capability whose proposal was declined is not proposed again for that many days).
"""
from __future__ import annotations

import time

from . import capabilities
from ..agent.intents import fold


def _skill_text(m: dict) -> str:
    return fold(" ".join([m["name"].replace("-", " "), m.get("title", ""), m.get("description", "")[:400]] + m.get("triggers", [])))


def covering(sk, cap: dict) -> list[str]:
    """Usable skills that cover a capability: made for it, or their own words contain one of its trigger words."""
    out = []
    for name, m in sk.manifests().items():
        if not sk.is_enabled(name) or not sk._usable(name):
            continue
        text = _skill_text(m)
        if m.get("capability") == cap["id"] or any(capabilities._hit(text, t) for t in cap["triggers"]):
            out.append(name)
    return out


def plan(sk, goal: str, search: bool = True, inspect_top: int = 1) -> dict:
    """What the task needs, what is covered, what is missing, and real candidates for the missing (never installs)."""
    caps = capabilities.match(goal)
    covered, missing = {}, []
    for c in caps:
        names = covering(sk, c)
        if names:
            covered[c["id"]] = names
        else:
            missing.append(c)
    proposals, errors = [], []
    if search and missing and not sk.app.offline:
        installed = sk._installed_brief()
        for c in missing:
            cands = sk.discovery.search(" ".join(c["search"]), installed, limit=6, extra_queries=c["search"][1:2])
            errors += sk.discovery.errors
            cands = [x for x in cands if not x.get("duplicate_of") and not x.get("archived")]
            prop = {"capability": c, "candidates": cands[:5], "inspected": []}
            for x in cands[:inspect_top]:
                r = sk.inspect_remote(x["repo"], x["path"], "")          # default branch: updates stay detectable
                prop["inspected"].append(r)
            proposals.append(prop)
    return {"ok": True, "goal": goal, "capabilities": caps, "covered": covered, "missing": [c["id"] for c in missing],
            "proposals": proposals, "errors": errors[:20], "searched": bool(search and missing and not sk.app.offline)}


def grow(sk, goal: str, task_id: str = "", max_new: int = 1) -> dict:
    """Plan, then acquire the best installable candidate of each missing capability (approval asked per skill)."""
    p = plan(sk, goal)
    acquired, declined, failed = [], [], []
    for prop in p["proposals"][:max_new]:
        cap = prop["capability"]
        pick = next((i for i in prop["inspected"] if i.get("ok") and i.get("installable") and not i.get("installed")), None)
        if pick is None:
            failed.append({"capability": cap["id"], "error": "no installable candidate was found"})
            continue
        run = sk.pipeline.acquire(pick["repo"], pick["path"], "", task_id=task_id, request=goal, capability=cap)
        if run.get("ok"):
            acquired.append(run)
        elif str(run.get("error", "")).startswith("not approved"):
            declined.append({"capability": cap["id"], "repo": pick["repo"], "path": pick["path"]})
            q = sk.app.db.kv_get("skills_growth_declined", {}) or {}
            q[cap["id"]] = time.time()
            sk.app.db.kv_set("skills_growth_declined", q)
        else:
            failed.append({"capability": cap["id"], "run": run})
    sk.app.audit.record("skill_growth", goal=goal[:300], missing=p["missing"], acquired=[r.get("name") for r in acquired],
                        declined=[d["capability"] for d in declined], task_id=task_id)
    return {"ok": True, "plan": p, "acquired": acquired, "declined": declined, "failed": failed}


def auto_grow(sk, goal: str, task_id: str = "") -> list[str]:
    """The hook the orchestrator reaches through SkillManager.ensure_for. Returns names of skills that became active."""
    app = sk.app
    if not app.settings.get("skills_engine.auto_grow", True) or app.offline:
        return []
    caps = capabilities.match(goal)
    quiet = float(app.settings.get("skills_engine.grow_quiet_days", 7)) * 86400
    declined = app.db.kv_get("skills_growth_declined", {}) or {}
    todo = [c for c in caps if not covering(sk, c) and time.time() - float(declined.get(c["id"], 0)) > quiet]
    if not todo:
        return []
    app.events.emit("assistant_message", task_id=task_id, final=False,
                    text="هذه المهمة تحتاج قدرة لا تغطيها مهارة مفعّلة (" + "، ".join(c["title"] for c in todo) +
                         "). أبحث في GitHub عن مهارة مناسبة وأطلب موافقتك قبل تثبيتها.")
    try:
        res = grow(sk, goal, task_id, max_new=1)
    except Exception as e:  # noqa: BLE001
        app.audit.record("skill_growth_error", goal=goal[:300], error=f"{type(e).__name__}: {e}")
        return []
    names = [r["name"] for r in res["acquired"]]
    if names:
        app.events.emit("assistant_message", task_id=task_id, final=False,
                        text="أضفت مهارة بعد اختبارها: " + "، ".join(names) + ". أكمل المهمة بها الآن.")
    elif res["failed"] or not res["plan"]["proposals"]:
        app.events.emit("assistant_message", task_id=task_id, final=False,
                        text="لم أجد مهارة مناسبة يمكن تثبيتها بأمان، فأكمل المهمة بما لدي.")
    return names
