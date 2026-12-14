"""Skills: pluggable folders (skill.json + SKILL.md [+ tools.py]) that add instructions and tools.

Locations: built-in `wonba/skills/builtin/<name>/`, user `<data_dir>/skills/<name>/`.
tools.py must define `register(registry, app)`. Installing a skill from outside needs an 'install' approval.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

import tempfile
import time

from ..core.risk import Assessment
from ..agent.intents import fold
from . import adapt, spec, vetting
from .discovery import Discovery, SourceError
from .evidence import SkillEvidence
from .lifecycle import SkillPipeline, evaluate
from .registry import SkillRegistry, manifest_sha256

BUILTIN = Path(__file__).resolve().parent / "builtin"
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
TEMPLATE_MD = "# {title}\n\n{description}\n\n## Instructions\n{instructions}\n"


class SkillManager:
    def __init__(self, app):
        self.app = app
        self.user_dir = Path(app.data_dir) / "skills"
        self.errors: dict[str, str] = {}
        self._skill_tools: dict[str, list] = {}       # tools each skill's tools.py added (to unload on disable)
        self._mods: dict[str, object] = {}
        self.registry = SkillRegistry(app)
        self.discovery = Discovery(app)
        self.evidence = SkillEvidence(app)          # test runs, live status, incidents (evidence.py)
        self.pipeline = SkillPipeline(self)         # acquire -> integrate -> test -> register (lifecycle.py)
        self._monitor = None
        self._stage: dict = {}                      # (repo, path, ref) -> inspected remote skill (kept in memory, short TTL)
        app.undo.register("skill_remove", self._undo_remove)
        self._migrate()

    def _migrate(self):
        """Existing user skills get the format-2 manifest fields once (old keys are kept, built-ins are read-only)."""
        if not self.user_dir.is_dir() or self.app.db.kv_get("skills_format") == spec.FORMAT:
            return
        n = 0
        for d in sorted(self.user_dir.iterdir()):
            if (d / "skill.json").is_file():
                try:
                    n += spec.migrate(d)
                except OSError as e:
                    self.errors[d.name] = f"migration: {e}"
        self.app.db.kv_set("skills_format", spec.FORMAT)
        if n:
            self.app.audit.record("skills_migrated", count=n, format=spec.FORMAT)

    # ---- standard format, dependencies, status
    def manifests(self) -> dict:
        """{name: format-2 manifest} of every installed skill (built-in ones normalized in memory)."""
        return {n: spec.normalize(s["meta"], s["path"], s["builtin"]) for n, s in self.discover().items()}

    def manifest(self, name: str) -> dict | None:
        s = self.discover().get(name)
        return spec.normalize(s["meta"], s["path"], s["builtin"]) if s else None

    def dependencies(self, name: str) -> dict:
        from .deps import resolve
        return resolve(self, name)

    def status_of(self, name: str) -> str:
        """installed | active | failed | update_available | disabled (from stored checks; no row = not checked yet)."""
        st = self.evidence.status(name)
        meta = (self.discover().get(name) or {}).get("meta", {})
        if not self.is_enabled(name, meta) and not (st and st["status"] == "failed"):
            return "disabled"
        return st["status"] if st else "installed"

    def _usable(self, name: str) -> bool:
        """May the agent use this skill now? A failed skill never; a downloaded skill only once it was verified."""
        if self.pipeline.checking == name:
            return True
        st = self.evidence.status(name)
        if st is None:
            return True                               # built-in, user-made and older installs: as before
        return st["status"] in ("active", "update_available")

    @property
    def monitor(self):
        if self._monitor is None:
            from .monitor import SkillMonitor
            self._monitor = SkillMonitor(self)
        return self._monitor

    def start_monitoring(self):
        return self.monitor.start_schedule()

    def tree(self, goals: list | None = None) -> dict:
        from .tree import build_tree
        return build_tree(self, goals)

    def plan_growth(self, goal: str, search: bool = True) -> dict:
        from .growth import plan
        return plan(self, goal, search=search)

    def grow(self, goal: str, task_id: str = "", max_new: int = 1) -> dict:
        from .growth import grow
        return grow(self, goal, task_id, max_new=max_new)

    # ---- discovery & state
    def discover(self) -> dict:
        found = {}
        for root, builtin in ((BUILTIN, True), (self.user_dir, False)):
            if not root.is_dir():
                continue
            for d in sorted(root.iterdir()):
                meta_p = d / "skill.json"
                if not meta_p.is_file():
                    continue
                try:
                    meta = json.loads(meta_p.read_text(encoding="utf-8"))
                except Exception as e:  # noqa: BLE001
                    self.errors[d.name] = f"bad skill.json: {e}"
                    continue
                name = meta.get("name") or d.name
                found[name] = {"name": name, "path": str(d), "builtin": builtin, "meta": meta}
        return found

    def _state(self) -> dict:
        return self.app.db.kv_get("skills_state", {}) or {}

    def is_enabled(self, name: str, meta: dict | None = None) -> bool:
        st = self._state()
        if name in st:
            return bool(st[name])
        meta = meta or (self.discover().get(name) or {}).get("meta", {})
        return bool(meta.get("enabled_by_default", True))

    def list(self) -> list[dict]:
        out = []
        for name, s in self.discover().items():
            m = s["meta"]
            reqs = m.get("requires", [])
            missing = [r for r in reqs if importlib.util.find_spec(r) is None]
            out.append({"name": name, "title": m.get("title", name), "description": m.get("description", ""),
                        "version": m.get("version", "0.1"), "builtin": s["builtin"], "enabled": self.is_enabled(name, m),
                        "triggers": m.get("triggers", []), "has_tools": (Path(s["path"]) / "tools.py").is_file(),
                        "missing_requirements": missing, "path": s["path"], "error": self.errors.get(name, ""),
                        "status": self.status_of(name)})
        return out

    def _set(self, name: str, flag: bool) -> dict:
        if name not in self.discover():
            return {"ok": False, "error": f"unknown skill '{name}'"}
        st = self._state()
        st[name] = bool(flag)
        self.app.db.kv_set("skills_state", st)
        self.registry.set_enabled(name, flag)
        self.app.audit.record("skill_state", skill=name, enabled=flag)
        self.app.events.emit("skills_changed", name=name, enabled=flag)
        out = {"ok": True, "name": name, "enabled": flag}
        reg = getattr(self.app, "tools", None)
        if reg is not None:                       # tools follow the switch at once (no restart)
            if flag:
                out["tools"] = self._load_tools(reg, name)
                if self.errors.get(name):
                    out["error"] = self.errors[name]
            else:
                for t in self._skill_tools.pop(name, []):
                    reg._tools.pop(t, None)
                self._mods.pop(name, None)
        return out

    def _load_tools(self, reg, name: str) -> list:
        """Load one skill's tools.py into the tool registry; remembers which tools it added."""
        if name in self._skill_tools:
            return self._skill_tools[name]
        s = self.discover().get(name)
        p = Path(s["path"]) / "tools.py" if s else None
        if not p or not p.is_file():
            return []
        before = set(reg.names())
        try:
            spec = importlib.util.spec_from_file_location(f"wonba_skill_{name.replace('-', '_')}", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.register(reg, self.app)
            self._mods[name] = mod
            self.errors.pop(name, None)
        except Exception as e:  # noqa: BLE001
            self.errors[name] = f"{type(e).__name__}: {e}"
        added = sorted(set(reg.names()) - before)
        self._skill_tools[name] = added
        return added

    def selftest(self, name: str) -> dict:
        """Does this skill really work here? Its files, requirements, tools, whether a matching request reaches
        the model with it, and the skill's own check when it has one (excel writes and reads back a real file)."""
        s = self.discover().get(name)
        if s is None:
            return {"ok": False, "error": f"unknown skill '{name}'"}
        checks = []
        md = self.read_instructions(name).strip()
        checks.append({"check": "SKILL.md instructions", "ok": len(md) > 20, "detail": f"{len(md)} chars"})
        enabled = self.is_enabled(name, s["meta"])
        checks.append({"check": "enabled", "ok": enabled, "detail": "" if enabled else "turn it on first"})
        missing = [r for r in s["meta"].get("requires", []) if importlib.util.find_spec(r) is None]
        checks.append({"check": "requirements", "ok": not missing, "detail": ", ".join(missing) or "all present"})
        trig = s["meta"].get("triggers", [])
        reach = [t for t in trig if name in self.triggered(t)] if enabled else []
        checks.append({"check": "a matching request brings it to the model", "ok": bool(reach) if enabled else False,
                       "detail": f"e.g. «{reach[0]}»" if reach else ("no triggers: add words that should call it" if not trig else "")})
        if (Path(s["path"]) / "tools.py").is_file():
            tools = self._skill_tools.get(name, [])
            checks.append({"check": "its tools are loaded", "ok": bool(tools) and not self.errors.get(name),
                           "detail": ", ".join(tools) or self.errors.get(name, "not loaded")})
            mod = self._mods.get(name)
            if mod is not None and hasattr(mod, "selftest"):
                try:
                    r = mod.selftest(self.app)
                    checks.append({"check": "real test", "ok": bool(r.get("ok")), "detail": r.get("detail", "")})
                except Exception as e:  # noqa: BLE001
                    checks.append({"check": "real test", "ok": False, "detail": f"{type(e).__name__}: {e}"})
        ok = all(c["ok"] for c in checks)
        self.app.audit.record("skill_selftest", skill=name, ok=ok)
        self.evidence.record(name, "selftest", ok, {"checks": checks})
        return {"ok": ok, "name": name, "checks": checks}

    def save(self, name: str, description: str | None = None, instructions: str | None = None,
             triggers: list | None = None) -> dict:
        """Edit a skill the user made or installed (built-in skills are read-only)."""
        s = self.discover().get(name)
        if s is None:
            return {"ok": False, "error": f"unknown skill '{name}'"}
        if s["builtin"]:
            return {"ok": False, "error": "built-in skills cannot be edited; make your own copy with a new name"}
        d = Path(s["path"])
        meta = dict(s["meta"])
        if description is not None:
            meta["description"] = description
        if triggers is not None:
            meta["triggers"] = [str(t).strip() for t in triggers if str(t).strip()][:40]
        (d / "skill.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        if instructions is not None:
            (d / "SKILL.md").write_text(instructions, encoding="utf-8")
        self.app.audit.record("skill_saved", skill=name)
        self.app.events.emit("skills_changed", name=name, saved=True)
        return {"ok": True, "name": name}

    def enable(self, name: str) -> dict:
        return self._set(name, True)

    def disable(self, name: str) -> dict:
        return self._set(name, False)

    def read_instructions(self, name: str) -> str:
        s = self.discover().get(name)
        p = Path(s["path"]) / "SKILL.md" if s else None
        return p.read_text(encoding="utf-8") if p and p.is_file() else ""

    # ---- create / install
    def create(self, name: str, description: str, instructions: str = "", triggers: list | None = None,
               title: str = "") -> dict:
        if not NAME_RX.match(name or ""):
            return {"ok": False, "error": "name must be lowercase letters, digits and '-'"}
        if name in self.discover():
            return {"ok": False, "error": "a skill with this name already exists"}
        d = self.user_dir / name
        d.mkdir(parents=True)
        meta = {"name": name, "title": title or name, "description": description, "version": "0.1",
                "triggers": triggers or [], "enabled_by_default": True}
        (d / "skill.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        (d / "SKILL.md").write_text(TEMPLATE_MD.format(title=title or name, description=description,
                                                       instructions=instructions or "- (write the steps here)"),
                                    encoding="utf-8")
        self.app.audit.record("skill_created", skill=name)
        self.app.events.emit("skills_changed", name=name, created=True)
        return {"ok": True, "name": name, "path": str(d)}

    def install_package(self, path: str, task_id: str = "") -> dict:
        """Install an Agent Skill: a SKILL.md file, a folder with SKILL.md, or a .zip/.skill package."""
        import tempfile
        import zipfile
        src = Path(path)
        if src.is_file() and src.suffix.lower() in (".zip", ".skill"):
            tmp = Path(tempfile.mkdtemp(prefix="wonba-skillpkg-"))
            with zipfile.ZipFile(src) as z:
                for info in z.infolist():
                    target = (tmp / info.filename).resolve()
                    if not str(target).startswith(str(tmp.resolve())) or info.file_size > 20 * 1024 * 1024:
                        return {"ok": False, "error": f"unsafe entry in package: {info.filename}"}
                z.extractall(tmp)
            mds = sorted(tmp.rglob("SKILL.md"), key=lambda p_: len(p_.parts))
            if not mds:
                return {"ok": False, "error": "package has no SKILL.md"}
            src = mds[0].parent
        elif src.is_file() and src.name.lower().endswith(".md"):
            tmp = Path(tempfile.mkdtemp(prefix="wonba-skillmd-"))
            shutil.copy2(src, tmp / "SKILL.md")
            src = tmp
        if not (src / "skill.json").is_file():
            md = (src / "SKILL.md").read_text(encoding="utf-8") if (src / "SKILL.md").is_file() else ""
            m = re.match(r"^\ufeff?---\s*\n(.*?)\n---\s*\n", md, re.S)
            meta = dict(re.findall(r"^([A-Za-z_][\w-]*):\s*(.+)$", m.group(1), re.M)) if m else {}
            name = re.sub(r"[^a-z0-9-]+", "-", (meta.get("name") or src.name).strip().strip("'\"").lower()).strip("-")[:40]
            if not md or not name:
                return {"ok": False, "error": "SKILL.md missing or has no name"}
            (src / "skill.json").write_text(json.dumps({"name": name, "title": name, "description": meta.get("description", "").strip("'\""),
                                                         "version": meta.get("version", "0.1"), "triggers": [name, name.replace("-", " ")],
                                                         "enabled_by_default": True, "source": "SKILL.md"}, ensure_ascii=False, indent=2), encoding="utf-8")
            if src.name != name:
                renamed = src.parent / name
                if not renamed.exists():
                    src = Path(shutil.move(str(src), str(renamed)))
        return self.install_from_path(str(src), task_id)

    def install_from_path(self, path: str, task_id: str = "") -> dict:
        src = Path(path)
        meta_p = src / "skill.json"
        if not meta_p.is_file():
            return {"ok": False, "error": "folder has no skill.json"}
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        name = meta.get("name") or src.name
        if not NAME_RX.match(name):
            return {"ok": False, "error": "invalid skill name"}
        has_code = (src / "tools.py").is_file()
        self.app.guard("skill_install", Assessment({"install"}, [f"installs skill '{name}'" +
                                                                 (" with Python code (runs with WONBA's rights)" if has_code else "")]),
                       f"install skill {name}", {"path": str(src)}, task_id)
        dst = self.user_dir / name
        if dst.exists():
            return {"ok": False, "error": "already installed"}
        shutil.copytree(src, dst)
        self.app.audit.record("skill_installed", skill=name, code=has_code)
        return {"ok": True, "name": name, "path": str(dst)}

    # ---- autonomous skills engine: remote search / vet / install / update / rollback / remove
    STAGE_TTL = 300

    def _offline_error(self) -> dict | None:
        if self.app.offline:
            return {"ok": False, "error": "offline mode: remote skill sources are disabled"}
        return None

    def _installed_brief(self) -> list[dict]:
        return [{"name": s["name"], "description": s["description"]} for s in self.list()]

    def search(self, query: str, limit: int = 10) -> dict:
        if (e := self._offline_error()):
            return e
        cands = self.discovery.search(query, self._installed_brief(), limit)
        return {"ok": True, "query": query, "candidates": cands, "errors": list(self.discovery.errors)}

    def _cached(self, repo: str, path: str, ref: str) -> dict | None:
        ent = self._stage.get((repo, path.strip("/"), ref))
        if ent and time.time() - ent["at"] < self.STAGE_TTL:
            return ent
        return None

    def _inspect(self, repo: str, path: str, ref: str = "", fresh: bool = False) -> dict:
        """Fetch (exact commit) and vet a remote skill without installing it. Raises SourceError."""
        key = (repo, path.strip("/"), ref)
        if not fresh and (ent := self._cached(*key)):
            return ent
        f = self.discovery.fetch_skill(repo, path, ref)
        max_files = int(self.app.settings.get("skills_engine.max_files", vetting.DEFAULT_MAX_FILES))
        max_bytes = int(self.app.settings.get("skills_engine.max_bytes", vetting.DEFAULT_MAX_BYTES))
        if f["oversize"]:
            v = {"risk": "high", "license": "", "has_code": False, "files": f["entries"], "bytes": f["entry_bytes"], "frontmatter": {},
                 "test": "", "findings": [{"severity": "high", "rule": "size-limit", "file": "", "line": 0,
                                           "message": f"{f['entries']} files / {f['entry_bytes']} bytes exceeds limits "
                                                      f"({max_files} files, {max_bytes} bytes); nothing was downloaded"}]}
        else:
            v = vetting.vet(f["files"], f["info"].get("license", ""), max_files, max_bytes)
        fm = v["frontmatter"]
        ent = {**f, "vetting": v, "at": time.time(),
               "name": self._slug(adapt.neutral_name(fm.get("name") or (f["path"].split("/")[-1] if f["path"] else repo.split("/")[-1])))}
        self._stage[key] = ent
        return ent

    @staticmethod
    def _slug(name: str) -> str:
        return re.sub(r"[^a-z0-9-]+", "-", (name or "").strip().lower()).strip("-")[:40]

    def inspect_remote(self, repo: str, path: str = "", ref: str = "") -> dict:
        if (e := self._offline_error()):
            return e
        try:
            ent = self._inspect(repo, path, ref, fresh=True)
        except SourceError as ex:
            return {"ok": False, "error": str(ex)}
        v = ent["vetting"]
        return {"ok": True, "name": ent["name"], "repo": repo, "path": ent["path"], "ref": ent["ref"], "commit_sha": ent["commit_sha"],
                "url": ent["url"], "vetting": {k: v[k] for k in ("risk", "findings", "license", "has_code", "files", "bytes", "test")},
                "summary": vetting.summarize(v), "installable": v["risk"] != "high",
                "file_list": sorted(ent["files"])[:80], "installed": bool(self.registry.get(ent["name"]))}

    def _approval_for(self, ent: dict, verb: str, name: str) -> Assessment:
        v = ent["vetting"]
        a = Assessment({"install", "download"}, [f"{verb} skill '{name}' from {ent['repo']}@{ent['commit_sha'][:10]}"])
        for line in vetting.summarize(v):
            a.add("install", line)
        ev = evaluate(ent)
        a.add("install", f"source: {ev['stars']} stars | last change: {ev['last_push'][:10] or 'unknown'}"
                         f"{' | ARCHIVED' if ev['archived'] else ''} | license file: {ev['license_file'] or 'none'}")
        a.add("install", "it becomes active only after its checks pass (format, context, a small task through the agent)")
        a.targets.append(ent["url"])
        return a

    def assess_remote(self, args: dict, update: bool = False) -> Assessment:
        """Used by ToolExecutor before approval: fetch + vet so the approval card shows the real findings."""
        try:
            if update:
                row = self.registry.get(args.get("name", ""))
                if not row:
                    return Assessment({"read"}, ["not a registry-managed skill"])
                if row["pinned"] and not args.get("force"):
                    return Assessment({"read"}, ["skill is pinned"])
                up = self.discovery.commit_sha(row["repo"], row["ref"])
                if up == row["commit_sha"]:
                    return Assessment({"network"}, ["already up to date"])
                ent = self._inspect(row["repo"], row["path"], row["ref"], fresh=True)
                name = row["name"]
            else:
                ent = self._inspect(args["repo"], args.get("path", ""), args.get("ref", ""), fresh=True)
                name = args.get("name") or ent["name"]
        except SourceError as e:
            return Assessment({"install", "download"}, [f"could not fetch the skill yet: {e}"])
        a = self._approval_for(ent, "update" if update else "install", name)
        if ent["vetting"]["risk"] == "high":
            a.add("security_tamper", "vetting: HIGH risk - installation is refused")
        return a

    def install_remote(self, repo: str, path: str = "", ref: str = "", name: str = "", task_id: str = "",
                       approved: bool = False, _ent: dict | None = None) -> dict:
        if (e := self._offline_error()):
            return e
        try:
            ent = _ent or self._inspect(repo, path, ref, fresh=not approved)
        except SourceError as ex:
            return {"ok": False, "error": str(ex)}
        v = ent["vetting"]
        name = self._slug(name) or ent["name"]
        if v["risk"] == "high":
            self.app.audit.record("skill_install_refused", repo=repo, path=path, risk="high", findings=v["findings"][:10])
            return {"ok": False, "error": "refused: vetting found HIGH risk", "vetting": {k: v[k] for k in ("risk", "findings")}}
        if not NAME_RX.match(name):
            return {"ok": False, "error": f"invalid skill name '{name}'"}
        if self.registry.get(name):
            return {"ok": False, "error": f"'{name}' is already installed; use skill_update"}
        if name in self.discover():
            return {"ok": False, "error": f"a skill named '{name}' already exists"}
        if not approved:
            self.app.guard("skill_install_remote", self._approval_for(ent, "install", name),
                           f"install skill {name} from {repo}", {"repo": repo, "path": path}, task_id)
        run_id = ent.get("_run_id")
        if run_id:
            # approval is granted; the files were already fetched (into ent["files"]) to vet them,
            # so "downloaded" follows immediately -- this is real, not a placeholder.
            self.evidence.set_run_stage(run_id, "approved")
            self.evidence.set_run_stage(run_id, "downloaded", detail={"files": len(ent.get("files", {}))})
        return self._write_install(ent, name, task_id, update=False)

    def check_update(self, name: str) -> dict:
        row = self.registry.get(name)
        if not row:
            return {"ok": False, "error": f"'{name}' is not a registry-managed skill"}
        if (e := self._offline_error()):
            return e
        try:
            up = self.discovery.commit_sha(row["repo"], row["ref"])
        except SourceError as ex:
            return {"ok": False, "error": str(ex)}
        return {"ok": True, "name": name, "current": row["commit_sha"], "upstream": up, "update_available": up != row["commit_sha"]}

    def update_remote(self, name: str, task_id: str = "", approved: bool = False, force: bool = False) -> dict:
        row = self.registry.get(name)
        if not row:
            return {"ok": False, "error": f"'{name}' is not a registry-managed skill"}
        if row["pinned"] and not force:
            return {"ok": False, "error": "skill is pinned; pass force=true to update it anyway"}
        chk = self.check_update(name)
        if not chk["ok"]:
            return chk
        if not chk["update_available"]:
            return {"ok": True, "updated": False, "name": name, "commit_sha": row["commit_sha"], "message": "already up to date"}
        try:
            ent = self._inspect(row["repo"], row["path"], row["ref"], fresh=not approved)
        except SourceError as ex:
            return {"ok": False, "error": str(ex)}
        v = ent["vetting"]
        if v["risk"] == "high":
            self.app.audit.record("skill_update_refused", skill=name, risk="high", findings=v["findings"][:10])
            return {"ok": False, "error": "refused: the new version has HIGH risk; the installed version is kept",
                    "vetting": {k: v[k] for k in ("risk", "findings")}}
        if not approved:
            self.app.guard("skill_update", self._approval_for(ent, "update", name), f"update skill {name}",
                           {"repo": row["repo"], "from": row["commit_sha"], "to": ent["commit_sha"]}, task_id)
        return self._write_install(ent, name, task_id, update=True)

    def structural_test(self, folder: Path) -> dict:
        problems = []
        md = folder / "SKILL.md"
        if not md.is_file():
            return {"ok": False, "problems": ["SKILL.md missing"]}
        text = md.read_text(encoding="utf-8", errors="replace")
        fm = vetting.parse_frontmatter(text)
        if not fm.get("name") or not fm.get("description"):
            problems.append("SKILL.md frontmatter needs name and description")
        refs = set(re.findall(r"\]\(([^)\s#]+)\)", text))
        refs |= set(re.findall(r"`((?:scripts|references|assets|templates|examples|resources)/[\w./-]+\.\w+)`", text))
        for r in sorted(refs):
            if re.match(r"^([a-z][a-z0-9+.-]*:|/|~|#)", r, re.I):
                continue
            tgt = (folder / r).resolve()
            if not str(tgt).startswith(str(folder.resolve())) or not tgt.exists():
                problems.append(f"referenced file missing: {r}")
        return {"ok": not problems, "problems": problems, "referenced": sorted(refs)}

    def _write_install(self, ent: dict, name: str, task_id: str, update: bool) -> dict:
        """Integrate (neutral text, NOTICE, format-2 manifest), validate, install, register, then verify: the skill is
        ACTIVE only when its checks pass (lifecycle.SkillPipeline.verify)."""
        v = ent["vetting"]
        run_id = ent.get("_run_id")
        files, report, meta = self.pipeline.integrate(ent, name)
        if run_id:
            self.evidence.set_run_stage(run_id, "integrating", detail={"adapted": report["total"]})
        if report["remaining"]:
            self.app.audit.record("skill_install_failed", skill=name, problems=["brand mentions left"], files=report["remaining"])
            return {"ok": False, "error": "integration failed: mentions of another assistant's name are left in "
                                          + ", ".join(report["remaining"])}
        version = meta["version"]
        stage = Path(tempfile.mkdtemp(prefix="wonba-skillrem-")) / name
        stage.mkdir(parents=True)
        for rel, data in files.items():
            tgt = (stage / rel).resolve()
            if not str(tgt).startswith(str(stage.resolve())):
                shutil.rmtree(stage.parent, ignore_errors=True)
                return {"ok": False, "error": f"unsafe path {rel}"}
            tgt.parent.mkdir(parents=True, exist_ok=True)
            tgt.write_bytes(data)
        (stage / "skill.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        st = self.structural_test(stage)
        fmt = spec.validate(stage, require_frontmatter=True)
        if not st["ok"] or not fmt["ok"]:
            problems = list(dict.fromkeys(st["problems"] + fmt["problems"]))
            shutil.rmtree(stage.parent, ignore_errors=True)
            self.app.audit.record("skill_install_failed", skill=name, problems=problems)
            self.evidence.record(name, "format", False, {"problems": problems, "stage": "before install"}, commit_sha=ent["commit_sha"])
            return {"ok": False, "error": "structural test failed: " + "; ".join(problems), "structural_test": {**st, "problems": problems}}
        dst = self.user_dir / name
        archived = ""
        if update and dst.exists():
            archived = str(self.registry.archive_active(name, dst))
        self.user_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(stage), str(dst))
        shutil.rmtree(stage.parent, ignore_errors=True)
        files = {rel: data for rel, data in ent["files"].items()}
        self.registry.record_install({"name": name, "source": "github", "repo": ent["repo"], "path": ent["path"], "url": ent["url"],
                                      "ref": ent["ref"], "commit_sha": ent["commit_sha"], "version": version,
                                      "sha256": manifest_sha256(files), "license": v["license"], "risk": v["risk"],
                                      "files": len(files)}, dst)
        if update:
            self.registry.prune(name)
        else:
            stt = self._state()
            if name in stt:
                stt.pop(name)
                self.app.db.kv_set("skills_state", stt)
            self.registry.set_enabled(name, True)
        self.evidence.set_status(name, "installed", "checks running", commit=ent["commit_sha"])
        self.app.audit.record("skill_updated" if update else "skill_installed_remote", skill=name, repo=ent["repo"],
                              commit=ent["commit_sha"], risk=v["risk"], task_id=task_id, adapted=report["total"])
        if run_id:
            self.evidence.set_run_stage(run_id, "testing")
        ver = self.pipeline.verify(name, task=ent.get("request", ""))
        if run_id:
            final_stage = "active" if ver.get("status") == "active" else "failed"
            self.evidence.set_run_stage(run_id, final_stage, error=ver.get("reason", ""))
        self.app.events.emit("skills_changed", name=name, created=not update)
        out = {"ok": True, "name": name, "path": str(dst), "commit_sha": ent["commit_sha"], "version": version,
               "risk": v["risk"], "license": v["license"], "files": len(files), "structural_test": st,
               "updated": update, "previous_version_kept": archived, "adaptation": report, "triggers": meta["triggers"],
               "verification": ver, "status": ver["status"]}
        fm = v["frontmatter"]
        if fm.get("test"):
            out["declared_test"] = self._run_declared_test(name, fm["test"], dst, task_id)
            dt = out["declared_test"]
            self.evidence.record(name, "command", dt.get("exit_code") == 0, dt, commit_sha=ent["commit_sha"], task_id=task_id)
            if dt.get("status") not in ("denied",) and dt.get("exit_code") not in (0, None) or dt.get("note", "").startswith("declared test failed"):
                self.evidence.set_status(name, "failed", "declared test failed")
                out["status"] = "failed"
        self._stage.pop((ent["repo"], ent["path"], ""), None)
        return out

    def _run_declared_test(self, name: str, command: str, folder: Path, task_id: str) -> dict:
        term = getattr(self.app, "terminal", None)
        if term is None:
            return {"status": "skipped", "reason": "terminal module not available"}
        r = term.run(command, cwd=str(folder), task_id=task_id, title=f"skill test: {name}")
        res = {"status": r.get("status"), "exit_code": r.get("exit_code"), "command": command,
               "output": str(r.get("output", ""))[-800:]}
        if not r.get("ok") and r.get("status") != "denied":
            res["note"] = "declared test failed: the skill was disabled"
            self.disable(name)
        elif r.get("status") == "denied":
            res["note"] = "test not run: approval was refused"
        return res

    def rollback(self, name: str, commit_sha: str = "", task_id: str = "") -> dict:
        row = self.registry.get(name)
        if not row:
            return {"ok": False, "error": f"'{name}' is not a registry-managed skill"}
        olds = [h for h in self.registry.history(name) if not h["active"] and h["kept"]]
        if commit_sha:
            olds = [h for h in olds if (h["commit_sha"] or "").startswith(commit_sha)]
        if not olds:
            return {"ok": False, "error": "no previous version is kept for rollback"}
        target = olds[0]
        dst = self.user_dir / name
        if dst.exists():
            self.registry.archive_active(name, dst)
        shutil.move(target["folder"], str(dst))
        self.registry.activate(target["id"], str(dst))
        self.app.audit.record("skill_rollback", skill=name, to=target["commit_sha"], task_id=task_id)
        ver = self.pipeline.verify(name)
        self.app.events.emit("skills_changed", name=name, rollback=True)
        return {"ok": True, "name": name, "commit_sha": target["commit_sha"], "version": target["version"], "path": str(dst),
                "status": ver["status"], "verification": ver}

    def remove(self, name: str, task_id: str = "") -> dict:
        s = self.discover().get(name)
        if not s:
            return {"ok": False, "error": f"unknown skill '{name}'"}
        if s["builtin"]:
            return {"ok": False, "error": "built-in skills cannot be removed (disable them instead)"}
        src = Path(s["path"])
        qdir = self.app.undo.trash / f"skill-{name}-{int(time.time() * 1000)}"
        qdir.mkdir(parents=True)
        shutil.move(str(src), str(qdir / name))
        row = self.registry.delete(name)
        self.evidence.forget(name)
        stt = self._state()
        if name in stt:
            stt.pop(name)
            self.app.db.kv_set("skills_state", stt)
        uid = self.app.undo.record("skill_remove", f"removed skill {name} (quarantined)",
                                   {"name": name, "path": str(src), "quarantine": str(qdir / name), "registry_row": row}, task_id)
        self.app.audit.record("skill_removed", skill=name, undo_id=uid, task_id=task_id)
        self.app.events.emit("skills_changed", name=name, removed=True)
        return {"ok": True, "name": name, "undo_id": uid, "quarantine": str(qdir / name)}

    def _undo_remove(self, d: dict, force: bool) -> str:
        dst = Path(d["path"])
        if dst.exists() and not force:
            raise RuntimeError(f"{dst} exists again; refusing to overwrite")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(d["quarantine"], str(dst))
        if d.get("registry_row"):
            self.registry.restore_row(d["registry_row"])
        return f"restored skill {d['name']}"

    def registry_list(self) -> dict:
        rows = self.registry.list()
        for r in rows:
            r["enabled"] = bool(r["enabled"]) and self.is_enabled(r["name"])
        return {"ok": True, "skills": rows, "count": len(rows)}

    # ---- use by the orchestrator
    def triggered(self, goal: str) -> list[str]:
        g = fold(goal)
        out = []
        for name, s in self.discover().items():
            if self.is_enabled(name, s["meta"]) and any(fold(t) in g for t in s["meta"].get("triggers", [])) and self._usable(name):
                out.append(name)
        return out

    def instructions_for(self, goal: str, max_chars: int = 2500) -> str:
        parts = []
        for name in self.triggered(goal):
            txt = self.read_instructions(name).strip()
            if txt:
                parts.append(f"## Skill: {name}\n{txt[:max_chars]}")
        return "\n\n".join(parts)

    def ensure_for(self, goal: str, task_id: str = "") -> list:
        """Called by the orchestrator before each task: WONBA's own domain skills, then automatic growth from GitHub
        for a capability no active skill covers (growth.py: discovery, approval, acquire, test, register)."""
        from .auto import ensure_for
        made = ensure_for(self, goal, task_id)
        if not self.pipeline.checking:
            from .growth import auto_grow
            made += auto_grow(self, goal, task_id)
        return made

    def register_tools(self, reg):
        if reg.get("skill_create") is None:
            from ..agent.tools import Tool
            from .auto import create_from_agent
            reg.register(Tool("skill_create",
                "Save a new reusable skill when you need know-how or a capability WONBA lacks. Instructions-only skills "
                "are added at once; tools_py (Python defining register(registry, app)) needs the user's install approval.",
                {"type": "object", "properties": {"name": {"type": "string", "description": "lowercase-with-dashes"},
                 "description": {"type": "string"}, "instructions": {"type": "string"},
                 "triggers": {"type": "array", "items": {"type": "string"}}, "tools_py": {"type": "string"}},
                 "required": ["name", "description", "instructions"]},
                lambda a, ctx: create_from_agent(self, a, ctx.task_id), categories=("write",), group="skills",
                summary=lambda a: f"create skill {a.get('name')}" + (" (with code)" if a.get("tools_py") else "")))
            reg.register(Tool("skill_list", "List installed skills and whether they are enabled.",
                {"type": "object", "properties": {}}, lambda a, ctx: {"skills": self.list()}, group="skills"))
        if reg.get("skill_search") is None:
            from .auto import register_engine_tools
            register_engine_tools(self, reg)
        for name, s in self.discover().items():
            if (Path(s["path"]) / "tools.py").is_file() and self.is_enabled(name, s["meta"]):
                self._load_tools(reg, name)
