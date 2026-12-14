"""The standard skill format (format 2) and its validation.

A skill is a folder: skill.json (manifest) + SKILL.md (instructions) [+ references/, examples/, scripts/, LICENSE, NOTICE.md]
[+ tools.py for WONBA-made skills only]. Format 2 manifest:

  format          2
  id              stable id: "builtin/<name>", "local/<name>", "github/<owner>/<repo>/<path>"
  name, title, description, version
  source          {kind: builtin|local|github|package, repo, path, commit, license, url}
  dependencies    {skills: [name or "name>=1.2"], python: [module], tools: [program on PATH]}
  permissions     what using the skill lets the agent do, e.g. ["instructions"], ["instructions", "run_commands"],
                  ["python_tools"] (tools.py runs inside WONBA), ["network"]
  input_schema    JSON schema of what the skill takes (default: {task: string})
  output_schema   JSON schema of what it gives back (default: {answer: string})
  handler         {kind: "instructions", entry: "SKILL.md"} or {kind: "tools", entry: "tools.py:register"}
  tests           [{kind: format}, {kind: context, task}, {kind: functional, task, expect?}, {kind: command, run}]
  status          installed | active | failed | update_available | disabled (the live value is kept in the database)
  triggers        words that bring the skill to the agent for a task
  category, capability, parent (optional)

Older skill.json files (name/title/description/version/triggers/requires/source/license) keep loading: normalize()
derives the missing fields in memory, migrate() writes them for skills in the user's folder (built-ins are read-only).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import vetting

FORMAT = 2
STATUSES = ("installed", "active", "failed", "update_available", "disabled")
PERMISSIONS = ("instructions", "run_commands", "python_tools", "network", "files", "browser", "desktop")
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
DEFAULT_INPUT = {"type": "object", "properties": {"task": {"type": "string", "description": "what the user asked for"}},
                 "required": ["task"]}
DEFAULT_OUTPUT = {"type": "object", "properties": {"answer": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}}}}
_LICENSE_FILE = re.compile(r"^(license|licence|copying|notice)(\.[a-z0-9]+)?$", re.I)
_SUB_DIRS = ("references", "examples", "reference", "docs", "templates")


def is_license_file(rel: str) -> bool:
    return bool(_LICENSE_FILE.match(Path(rel).name)) and "/" not in rel.strip("/")


def _source(meta: dict, builtin: bool) -> dict:
    src = meta.get("source")
    if isinstance(src, dict):
        out = {k: str(src.get(k) or "") for k in ("kind", "repo", "path", "commit", "license", "url")}
        out["kind"] = out["kind"] or ("builtin" if builtin else "local")
        return out
    url = str(src or "")
    out = {"kind": "builtin" if builtin else "local", "repo": "", "path": "", "commit": "", "license": str(meta.get("license") or ""),
           "url": url if url.startswith("http") else ""}
    if meta.get("repo"):                                   # remote installs before format 2
        out.update(kind="github", repo=str(meta["repo"]), path=str(meta.get("path") or ""), commit=str(meta.get("commit_sha") or ""))
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)(?:/tree/([0-9a-f]{7,40})/(.*))?", url)
    if m:
        out["repo"] = out["repo"] or m.group(1)
        out["commit"] = out["commit"] or (m.group(2) or "")
        out["path"] = out["path"] or (m.group(3) or "").strip("/")
    if src == "SKILL.md":
        out["kind"] = "package"
    return out


def _permissions(folder: Path | None, meta: dict) -> list:
    declared = meta.get("permissions")
    if isinstance(declared, list) and declared:
        return [str(p) for p in declared]
    perms = ["instructions"]
    if folder is not None:
        if (folder / "tools.py").is_file():
            perms.append("python_tools")
        if any(p.suffix.lower() in vetting.CODE_EXT for p in folder.rglob("*") if p.is_file() and p.name != "tools.py"):
            perms.append("run_commands")
    return perms


def subskills(folder: Path | None) -> list[dict]:
    """A skill's own parts loaded on demand: its reference and example documents (real files, never invented)."""
    out = []
    if folder is None or not folder.is_dir():
        return out
    for sub in _SUB_DIRS:
        d = folder / sub
        if d.is_dir():
            for f in sorted(d.rglob("*.md"))[:30]:
                title = f.stem.replace("-", " ").replace("_", " ")
                try:
                    first = f.read_text(encoding="utf-8", errors="replace").lstrip().splitlines()[0]
                    if first.startswith("#"):
                        title = first.lstrip("#").strip()[:80] or title
                except (OSError, IndexError):
                    pass
                out.append({"name": f.stem, "title": title, "kind": sub, "path": str(f.relative_to(folder))})
    return out


def normalize(meta: dict, folder: Path | str | None = None, builtin: bool = False) -> dict:
    """The full format-2 manifest for a skill.json (any age). Pure: nothing is written."""
    folder = Path(folder) if folder else None
    name = str(meta.get("name") or (folder.name if folder else ""))
    src = _source(meta, builtin)
    if src["kind"] == "github" and src["repo"]:
        sid = f"github/{src['repo']}/{src['path']}".rstrip("/")
    else:
        sid = f"{'builtin' if builtin else 'local'}/{name}"
    deps = meta.get("dependencies") if isinstance(meta.get("dependencies"), dict) else {}
    deps = {"skills": [str(x) for x in deps.get("skills", [])], "python": [str(x) for x in deps.get("python", meta.get("requires", []))],
            "tools": [str(x) for x in deps.get("tools", [])]}
    has_tools = bool(folder and (folder / "tools.py").is_file())
    handler = meta.get("handler") if isinstance(meta.get("handler"), dict) else (
        {"kind": "tools", "entry": "tools.py:register"} if has_tools else {"kind": "instructions", "entry": "SKILL.md"})
    tests = meta.get("tests") if isinstance(meta.get("tests"), list) else []
    if not tests:
        trig = [t for t in meta.get("triggers", []) if isinstance(t, str) and t.strip()]
        tests = [{"kind": "format"}]
        if trig:
            tests.append({"kind": "context", "task": trig[0]})
        if meta.get("test"):
            tests.append({"kind": "command", "run": str(meta["test"])})
    out = {
        "format": FORMAT, "id": str(meta.get("id") or sid), "name": name, "title": str(meta.get("title") or name),
        "description": str(meta.get("description") or ""), "version": str(meta.get("version") or "0.1"),
        "source": src, "dependencies": deps, "permissions": _permissions(folder, meta),
        "input_schema": meta.get("input_schema") if isinstance(meta.get("input_schema"), dict) else DEFAULT_INPUT,
        "output_schema": meta.get("output_schema") if isinstance(meta.get("output_schema"), dict) else DEFAULT_OUTPUT,
        "handler": handler, "tests": tests,
        "status": str(meta.get("status") or "installed") if str(meta.get("status") or "installed") in STATUSES else "installed",
        "triggers": [str(t) for t in meta.get("triggers", []) if str(t).strip()],
        "enabled_by_default": bool(meta.get("enabled_by_default", True)),
    }
    for k in ("category", "capability", "parent", "adapted", "requires", "license"):
        if meta.get(k):
            out[k] = meta[k]
    return out


def validate(folder: Path | str, meta: dict | None = None, require_frontmatter: bool = False, strict_refs: bool = True) -> dict:
    """Format check of an installed or staged skill folder. Returns {ok, problems, warnings, manifest}.
    strict_refs=False reports files that SKILL.md links to but that are missing as warnings (built-in skills)."""
    folder = Path(folder)
    problems, warnings = [], []
    if meta is None:
        mp = folder / "skill.json"
        if not mp.is_file():
            return {"ok": False, "problems": ["skill.json missing"], "warnings": [], "manifest": {}}
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except ValueError as e:
            return {"ok": False, "problems": [f"skill.json is not valid JSON: {e}"], "warnings": [], "manifest": {}}
    man = normalize(meta, folder)
    if not NAME_RX.match(man["name"]):
        problems.append(f"invalid name '{man['name']}' (lowercase letters, digits and '-')")
    md = folder / "SKILL.md"
    if not md.is_file():
        problems.append("SKILL.md missing")
    else:
        text = md.read_text(encoding="utf-8", errors="replace")
        body = re.sub(r"^﻿?---.*?\n---[ \t]*\n", "", text, count=1, flags=re.S).strip()
        if len(body) < 20:
            problems.append("SKILL.md has no instructions")
        fm = vetting.parse_frontmatter(text)
        if require_frontmatter and (not fm.get("name") or not fm.get("description")):
            problems.append("SKILL.md frontmatter needs name and description")
        refs = set(re.findall(r"\]\(([^)\s#]+)\)", text))
        refs |= set(re.findall(r"`((?:scripts|references|assets|templates|examples|resources)/[\w./-]+\.\w+)`", text))
        for r in sorted(refs):
            if re.match(r"^([a-z][a-z0-9+.-]*:|/|~|#)", r, re.I):
                continue
            tgt = (folder / r).resolve()
            if not str(tgt).startswith(str(folder.resolve())) or not tgt.exists():
                (problems if strict_refs else warnings).append(f"referenced file missing: {r}")
    if not man["description"]:
        warnings.append("no description")
    if not man["triggers"]:
        warnings.append("no trigger words: a task can only reach it by its name")
    for p in man["permissions"]:
        if p not in PERMISSIONS:
            problems.append(f"unknown permission '{p}'")
    for key in ("input_schema", "output_schema"):
        if man[key].get("type") != "object":
            problems.append(f"{key} must be a JSON schema of type object")
    h = man["handler"]
    entry = str(h.get("entry") or "").split(":")[0]
    if h.get("kind") not in ("instructions", "tools") or not entry or not (folder / entry).is_file():
        problems.append(f"handler entry '{h.get('entry')}' not found")
    for d in man["dependencies"]["skills"]:
        if not re.match(r"^[a-z0-9][a-z0-9-]*(\s*(>=|==)\s*[\w.]+)?$", d):
            problems.append(f"bad skill dependency '{d}'")
    return {"ok": not problems, "problems": problems, "warnings": warnings, "manifest": man}


def migrate(folder: Path | str) -> bool:
    """Write the format-2 fields into a user skill's skill.json (old keys are kept). Returns True if it changed."""
    folder = Path(folder)
    mp = folder / "skill.json"
    try:
        meta = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if meta.get("format") == FORMAT:
        return False
    man = normalize(meta, folder)
    new = {**meta, **{k: v for k, v in man.items() if k not in ("status",)}}
    mp.write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def derive_triggers(name: str, description: str, extra: list | None = None) -> list[str]:
    """Trigger words for a downloaded skill: its name, the phrases its description lists in parentheses, and the
    words of the capability it was acquired for (extra, Arabic and English)."""
    out = [name, name.replace("-", " ")]
    m = re.search(r"\(([^)]{8,300})\)", description or "")
    if m:
        for part in re.split(r",|;| or ", m.group(1)):
            p = part.strip().strip(".").strip()
            if p and p.lower() not in ("etc", "etc.") and 3 <= len(p) <= 40:
                out.append(p.lower())
    out += [str(x) for x in (extra or []) if str(x).strip()]
    seen, uniq = set(), []
    for t in out:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    return uniq[:40]
