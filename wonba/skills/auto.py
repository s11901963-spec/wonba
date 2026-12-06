"""Automatic skill acquisition.

1) Deterministic: when a request belongs to a known domain and no enabled skill covers it, the matching skill
   (instructions only - no code) is created and enabled at once. Works offline, without a model.
2) Agent-driven: the `skill_create` tool lets the model save a new reusable skill whenever it needs one.
   Instruction-only skills are created directly; a skill that brings Python code (tools.py) is installed only
   after the user's 'install' approval, then its tools are loaded immediately.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from ..agent.intents import fold

# name: (triggers, title, description, instructions)
DOMAINS = {
    "word-documents": (["word", "docx", "مستند وورد", "ملف وورد", "وورد"], "Word documents",
        "Create and edit .docx files with python-docx.",
        "- Check python-docx: run_command `python -c \"import docx\"`; if missing ask to install it into a project venv.\n"
        "- Write a Python script in the workspace that builds the document (headings, paragraphs, tables), run it.\n"
        "- Verify: reopen the file with python-docx and count paragraphs/tables; report the real path."),
    "pdf-documents": (["pdf", "بي دي اف"], "PDF documents",
        "Create or read PDF files.",
        "- Create with reportlab (or HTML -> print via the browser); read with pypdf.\n"
        "- Verify by reopening the PDF and checking page count and extracted text."),
    "sqlite-database": (["database", "sqlite", "قاعدة بيانات", "قواعد البيانات", "sql"], "SQLite databases",
        "Design, create and query SQLite databases.",
        "- Write schema.sql in the project, create the DB with Python's sqlite3, insert sample rows only if asked.\n"
        "- Verify with a SELECT count(*) per table and show the real output."),
    "python-project": (["python project", "مشروع بايثون", "سكربت بايثون", "برنامج بايثون", "python script"], "Python projects",
        "Create, run and test Python programs.",
        "- project_create template python-cli (or write files), create .venv, install requirements (approval).\n"
        "- Run the program and its unit tests; fix failures and rerun until they pass."),
    "react-vite-app": (["react", "vite", "next.js", "nextjs", "تطبيق ويب", "web app"], "React / Vite web apps",
        "Build modern web apps with Vite (+React when asked).",
        "- npm create vite (approval: downloads code) or write files; npm install; npm run build must exit 0.\n"
        "- Start the dev server with project_start, test pages in the browser with project_test, fix and retest."),
    "data-analysis": (["تحليل بيانات", "حلل البيانات", "data analysis", "csv", "إحصائيات", "رسم بياني", "chart"], "Data analysis",
        "Analyse CSV/Excel data and produce charts and summaries.",
        "- Load data with Python (csv/openpyxl, pandas if installed); compute real numbers, never estimate.\n"
        "- Save charts as PNG (matplotlib if installed) and report the files and the key figures."),
    "browser-automation": (["المتصفح", "browser", "playwright", "تعبئة نموذج", "scrape", "صفحة ويب"], "Browser automation",
        "Drive a real browser with Playwright.",
        "- Use playwright with the installed Edge/Chrome channel; show each action; save screenshots.\n"
        "- Stop and ask the user for CAPTCHA, MFA, payments or legal steps; never bypass protections."),
    "api-integration": (["api", "rest", "webhook", "ربط نظام", "تكامل"], "API integration",
        "Call and integrate HTTP APIs safely.",
        "- Keys come from environment variables only; never write keys into files.\n"
        "- Sending data to a remote API needs the user's approval; log the request and the real response status."),
    "windows-desktop-app": (["تطبيق سطح المكتب", "تطبيق ويندوز", "desktop app", "windows app", "wpf", "winforms"], "Windows desktop apps",
        "Build desktop apps (Python + tkinter/PySide, or .NET when installed).",
        "- Check toolchain with tool_check (python, dotnet); scaffold, build, launch the app and verify its window with window_list."),
    "mobile-app": (["تطبيق جوال", "تطبيق هاتف", "mobile app", "android", "ios app", "flutter", "react native"], "Mobile apps",
        "Create mobile app projects (Expo/React Native or Flutter when installed).",
        "- Check node/flutter with tool_check; scaffold (approval for downloads); run the web preview or tests; "
        "say plainly that device builds need Android Studio / Xcode."),
    "presentations": (["عرض تقديمي", "بوربوينت", "powerpoint", "pptx", "شرائح", "slides"], "Presentations",
        "Create .pptx decks with python-pptx.",
        "- Build slides with python-pptx, save, reopen to count slides and verify titles."),
}


def match_domain(goal: str) -> list[str]:
    g = fold(goal)
    return [name for name, (trig, *_r) in DOMAINS.items() if any(fold(t) in g for t in trig)]


def ensure_for(sk, goal: str, task_id: str = "") -> list[str]:
    """Create + enable missing domain skills for this goal. Returns the names created."""
    created, existing = [], sk.discover()
    covered = set(sk.triggered(goal))
    for name in match_domain(goal):
        if name in covered:
            continue
        if name in existing:
            if not sk.is_enabled(name, existing[name]["meta"]):
                sk.enable(name)
                created.append(name)
            continue
        trig, title, desc, instr = DOMAINS[name]
        res = sk.create(name, desc, instr, triggers=trig, title=title)
        if res.get("ok"):
            created.append(name)
            sk.app.audit.record("skill_auto_created", skill=name, goal=goal[:300], task_id=task_id)
            sk.app.events.emit("skill_auto_created", name=name, task_id=task_id)
    return created


def create_from_agent(sk, args: dict, task_id: str = "") -> dict:
    """Backs the `skill_create` tool."""
    name = (args.get("name") or "").strip().lower()
    triggers = [t for t in (args.get("triggers") or []) if isinstance(t, str)]
    code = args.get("tools_py") or ""
    if not code:
        res = sk.create(name, args.get("description", ""), args.get("instructions", ""), triggers=triggers)
        if res.get("ok"):
            sk.app.audit.record("skill_auto_created", skill=name, by="agent", task_id=task_id)
        return res
    if "def register(" not in code:
        return {"ok": False, "error": "tools_py must define register(registry, app)"}
    try:
        compile(code, f"{name}/tools.py", "exec")
    except SyntaxError as e:
        return {"ok": False, "error": f"tools.py does not compile: {e}"}
    import json
    stage = Path(tempfile.mkdtemp(prefix="wonba-skill-")) / name
    stage.mkdir()
    (stage / "skill.json").write_text(json.dumps({"name": name, "title": name, "description": args.get("description", ""),
                                                  "version": "0.1", "triggers": triggers, "enabled_by_default": True},
                                                 ensure_ascii=False, indent=2), encoding="utf-8")
    (stage / "SKILL.md").write_text(f"# {name}\n\n{args.get('description', '')}\n\n## Instructions\n{args.get('instructions', '')}\n",
                                    encoding="utf-8")
    (stage / "tools.py").write_text(code, encoding="utf-8")
    res = sk.install_from_path(str(stage), task_id)          # asks the user ('install' approval)
    if res.get("ok"):
        sk.register_tools(sk.app.tools)                       # load the new tools now
    return res


# ---------------------------------------------------------------------------------------------------------------
# Autonomous Skills Engine: task-based discovery + tools (search / discover / inspect / install / update / ...)
# Installing is never automatic: every remote install or update goes through the approval system.
# ---------------------------------------------------------------------------------------------------------------
import re  # noqa: E402

from .discovery import jaccard, keywords  # noqa: E402,F401

# (triggers, search keywords): a task matching a trigger is searched with these keywords
TASK_DOMAINS = [
    (["website", "web site", "webpage", "web page", "landing page", "frontend", "front end", "web design", "موقع", "صفحة ويب", "واجهة"],
     ["frontend", "web", "design", "testing"]),
    (["windows app", "desktop app", "wpf", "winui", "electron", "تطبيق ويندوز", "تطبيق سطح المكتب"],
     ["desktop", "wpf", "winui", "electron"]),
    (["excel", "xlsx", "spreadsheet", "إكسل", "اكسل", "جدول بيانات"], ["spreadsheet", "xlsx", "data", "analysis"]),
    (["word", "docx", "وورد"], ["docx", "word"]),
    (["powerpoint", "pptx", "presentation", "slides", "بوربوينت", "عرض تقديمي", "شرائح"], ["pptx", "presentation"]),
    (["android", "kotlin", "تطبيق اندرويد", "تطبيق أندرويد"], ["android", "kotlin"]),
    (["pdf", "بي دي اف"], ["pdf"]),
]


def _domain_hit(g: str, trig: str) -> bool:
    t = fold(trig)
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", g) is not None if t.isascii() else t in g


def match_task_domains(task: str) -> list[list[str]]:
    g = fold(task)
    return [kws for trig, kws in TASK_DOMAINS if any(_domain_hit(g, t) for t in trig)]


def discover_for_task(sk, task: str, limit: int = 10) -> dict:
    """Ranked skill suggestions for a task. Never installs anything."""
    if sk.app.offline:
        return {"ok": False, "error": "offline mode: remote skill sources are disabled"}
    domains = match_task_domains(task)[:3]
    installed = sk._installed_brief()
    merged: dict = {}
    allkw = list(dict.fromkeys(k for d in domains for k in d)) + keywords(task)
    errors: list = []
    for kws in (domains or [None]):
        res = sk.discovery.search(" ".join(kws) if kws else task, installed, limit=limit * 2)
        errors += sk.discovery.errors
        for c in res:
            merged.setdefault((c["repo"].lower(), c["path"]), c)
    for c in merged.values():
        c["score"] = sk.discovery.score(c, allkw[:8])
    ranked = sorted(merged.values(), key=lambda c: -c["score"])[:limit]
    for c in ranked:
        c["install_with"] = {"tool": "skill_install_remote", "args": {"repo": c["repo"], "path": c["path"]},
                             "note": "needs your approval; inspect first with skill_inspect"}
    return {"ok": True, "task": task, "domains": [" ".join(d) for d in domains], "suggestions": ranked,
            "errors": errors, "auto_installed": False,
            "note": "suggestions only: nothing was installed. Installing always needs approval."}


def register_engine_tools(sk, reg):
    from ..agent.tools import Tool
    obj = lambda props, req=(): {"type": "object", "properties": props, "required": list(req)}  # noqa: E731
    S = {"type": "string"}
    repo_p = {"repo": {"type": "string", "description": "owner/name on GitHub"},
              "path": {"type": "string", "description": "folder of the skill inside the repo ('' = root)"},
              "ref": {"type": "string", "description": "branch/tag (default: repo default branch); installs pin the exact commit"}}
    tid = lambda ctx: ctx.task_id  # noqa: E731

    reg.register(Tool("skill_search", "Search GitHub (and the configured JSON index) for Agent Skills (SKILL.md). "
                      "Returns ranked candidates with license, stars and whether they duplicate an installed skill.",
                      obj({"query": S, "limit": {"type": "integer"}}, ["query"]),
                      lambda a, ctx: sk.search(a["query"], int(a.get("limit") or 10)), categories=("network",), group="skills",
                      network=True, summary=lambda a: f"search skills: {a.get('query')}"))
    reg.register(Tool("skill_discover", "Suggest skills for a task (website, Windows app, Excel, Word, PowerPoint, Android, PDF...). "
                      "Never installs anything.", obj({"task": S, "limit": {"type": "integer"}}, ["task"]),
                      lambda a, ctx: discover_for_task(sk, a["task"], int(a.get("limit") or 10)), categories=("network",),
                      group="skills", network=True, summary=lambda a: f"discover skills for: {str(a.get('task'))[:80]}"))
    reg.register(Tool("skill_inspect", "Fetch a remote skill and vet it (license, size, binaries, dangerous code) WITHOUT installing it.",
                      obj(repo_p, ["repo"]), lambda a, ctx: sk.inspect_remote(a["repo"], a.get("path", ""), a.get("ref", "")),
                      categories=("network",), group="skills", network=True,
                      summary=lambda a: f"inspect skill {a.get('repo')}:{a.get('path', '')}"))
    reg.register(Tool("skill_install_remote", "Install a skill from GitHub after vetting. High-risk skills are refused; medium risk shows its "
                      "findings in the approval. The exact commit is pinned and the previous version is kept on update.",
                      obj({**repo_p, "name": {"type": "string", "description": "optional local name"}}, ["repo"]),
                      lambda a, ctx: sk.install_remote(a["repo"], a.get("path", ""), a.get("ref", ""), a.get("name", ""), tid(ctx),
                                                       approved=sk._cached(a["repo"], a.get("path", ""), a.get("ref", "")) is not None),
                      assess=lambda a, ctx: sk.assess_remote(a), group="skills", network=True, categories=("install", "download"),
                      summary=lambda a: f"install skill from {a.get('repo')}:{a.get('path', '')}"))
    reg.register(Tool("skill_update", "Update a remotely installed skill if upstream has a new commit: re-vet, install, keep the old version.",
                      obj({"name": S, "force": {"type": "boolean"}}, ["name"]),
                      lambda a, ctx: sk.update_remote(a["name"], tid(ctx), approved=_update_cached(sk, a["name"]), force=bool(a.get("force"))),
                      assess=lambda a, ctx: sk.assess_remote(a, update=True), group="skills", network=True,
                      categories=("install", "download"), summary=lambda a: f"update skill {a.get('name')}"))
    reg.register(Tool("skill_rollback", "Restore the previous kept version of a remotely installed skill.",
                      obj({"name": S, "commit_sha": S}, ["name"]), lambda a, ctx: sk.rollback(a["name"], a.get("commit_sha", ""), tid(ctx)),
                      categories=("write",), group="skills", summary=lambda a: f"roll back skill {a.get('name')}"))
    reg.register(Tool("skill_remove", "Remove an installed (non built-in) skill. It is moved to quarantine and can be undone.",
                      obj({"name": S}, ["name"]), lambda a, ctx: sk.remove(a["name"], tid(ctx)), categories=("delete",), group="skills",
                      summary=lambda a: f"remove skill {a.get('name')}"))
    reg.register(Tool("skill_enable", "Enable an installed skill.", obj({"name": S}, ["name"]), lambda a, ctx: sk.enable(a["name"]),
                      categories=("write",), group="skills", summary=lambda a: f"enable skill {a.get('name')}"))
    reg.register(Tool("skill_disable", "Disable an installed skill.", obj({"name": S}, ["name"]), lambda a, ctx: sk.disable(a["name"]),
                      categories=("write",), group="skills", summary=lambda a: f"disable skill {a.get('name')}"))
    reg.register(Tool("skill_registry", "List remotely installed skills with source, commit, license, risk and kept versions.",
                      obj({}), lambda a, ctx: sk.registry_list(), group="skills"))


def _update_cached(sk, name: str) -> bool:
    row = sk.registry.get(name)
    return bool(row and sk._cached(row["repo"], row["path"], row["ref"]) is not None)
