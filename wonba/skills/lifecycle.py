"""Skill lifecycle: identify -> search -> inspect -> evaluate -> acquire -> integrate -> test -> register -> monitor.

A downloaded file is not a skill. A skill becomes ACTIVE only after its checks pass, and each check is stored with its
result (evidence.py):
  format      spec.validate(): manifest, SKILL.md, referenced files, permissions, schemas, handler
  context     a task that should use the skill brings its instructions into the agent's context
              (SkillManager.instructions_for, the same call the orchestrator makes)
  functional  a small task runs through the agent (a private Orchestrator with the normal prompt builder and tool loop)
              with the user's configured model when one answers, otherwise with the STAND-IN model below. The record
              says which. The stand-in proves the path (the instructions reached the model, the task finished) and does
              not judge the quality of an answer.
  command     a test command declared by the skill, run through the terminal module (its own approval).
Skills that fail stay installed but FAILED and switched off, with the evidence.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid

from . import adapt, spec, vetting
from .discovery import SourceError, _age_days

STANDIN = "stand-in"
REAL = "real"


class StandInModel:
    """TEST DOUBLE in place of a language model, used when no model answers. Not a model: it writes no content.
    It replies with what it observed: whether the skill's instructions were in the system message it received."""

    available = True

    def __init__(self, skill: str):
        self.skill, self.seen = skill, []

    def health(self, refresh=False):
        return {"ok": True, "model": STANDIN}

    def chat(self, messages, tools=None, stream=False, on_delta=None, stop_event=None, **kw):
        from ..llm.client import ChatResult
        self.seen.append([dict(m) for m in messages])
        sysm = next((str(m.get("content") or "") for m in messages if m.get("role") == "system"), "")
        has = f"## Skill: {self.skill}" in sysm
        text = (f"[stand-in model, not a language model] The instructions of skill '{self.skill}' were "
                f"{'present' if has else 'NOT present'} in the context of this task ({len(sysm)} characters of system text).")
        if on_delta:
            on_delta(text)
        return ChatResult(text)


class _Recorder:
    """Wraps the user's real model client to keep the messages it was sent (for the context proof)."""

    def __init__(self, inner):
        self.inner, self.seen = inner, []

    def __getattr__(self, k):
        return getattr(self.inner, k)

    def chat(self, messages, **kw):
        self.seen.append([dict(m) for m in messages])
        return self.inner.chat(messages, **kw)


class _QuietApp:
    """The app as the check runner sees it: everything real, except a private event bus, so a check does not print
    into the user's open conversation (its task record, tool calls and audit entries stay real)."""

    def __init__(self, app):
        from ..core.events import EventBus
        object.__setattr__(self, "_app", app)
        object.__setattr__(self, "events", EventBus(maxlen=500))

    def __getattr__(self, k):
        return getattr(self._app, k)


def _runner(app, llm):
    from ..agent.orchestrator import Orchestrator

    class CheckRunner(Orchestrator):
        def __init__(self, app_, llm_):            # no attach(): the user's model client keeps its owner
            self.app, self._llm, self.current = app_, llm_, None
            self._worker, self._wlock = None, threading.Lock()

        def _llm_for(self, task):
            return self._llm

        def _llm_ready(self):
            return True

        def _cloud_instead(self, llm, err, task):  # a check never moves to another model
            return None

    return CheckRunner(app, llm)


def requirements_of(files: dict) -> list[dict]:
    """Installation requirements a skill mentions (never installed here): requirements.txt, package.json and
    pip/npm install lines inside its markdown. [{kind: python|node, name, file}]"""
    out, seen = [], set()

    def add(kind, name, f):
        name = re.sub(r"[<>=!~\[;].*$", "", name.strip())
        if name and not name.startswith("-") and (kind, name.lower()) not in seen and re.fullmatch(r"[@\w./-]{1,80}", name):
            seen.add((kind, name.lower()))
            out.append({"kind": kind, "name": name, "file": f})
    for rel, data in files.items():
        base = rel.rsplit("/", 1)[-1].lower()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if base == "requirements.txt":
            for line in text.splitlines():
                if line.strip() and not line.strip().startswith("#"):
                    add("python", line, rel)
        elif base == "package.json":
            try:
                pj = json.loads(text)
                for k in list((pj.get("dependencies") or {}))[:40]:
                    add("node", k, rel)
            except ValueError:
                pass
        elif base.endswith(".md"):
            for m in re.finditer(r"\b(pip3?|npm|pnpm|yarn)\s+(?:install|add|i)\s+([^\n`|&;]+)", text):
                kind = "python" if m.group(1).startswith("pip") else "node"
                for word in m.group(2).split()[:8]:
                    add(kind, word, rel)
    return out[:60]


def evaluate(ent: dict) -> dict:
    """Quality and fitness of an inspected skill: real numbers from the source, a verdict and its reasons."""
    info, v = ent.get("info") or {}, ent["vetting"]
    age = _age_days(info.get("updated_at", ""))
    reasons, verdict = [], "good"
    if v["risk"] == "high":
        verdict = "refused"
        reasons.append("security vetting found high risk")
    if info.get("archived"):
        verdict = "poor" if verdict == "good" else verdict
        reasons.append("the repository is archived (no longer maintained)")
    if age is not None and age > 730:
        reasons.append(f"last change {int(age)} days ago")
    if not vetting.license_allowed(v["license"]):
        verdict = "needs review" if verdict == "good" else verdict
        reasons.append("license not identified or not on the allow-list")
    if v["has_code"]:
        reasons.append("it brings scripts: they never run by themselves; any command asks first")
    return {"stars": int(info.get("stars") or 0), "last_push": info.get("updated_at", ""), "age_days": None if age is None else int(age),
            "archived": bool(info.get("archived")), "fork": bool(info.get("fork")), "repo_size_kb": int(info.get("size_kb") or 0),
            "license": v["license"], "license_source": v.get("license_source", ""), "license_file": v.get("license_file", ""),
            "files": v["files"], "bytes": v["bytes"], "has_scripts": v["has_code"], "risk": v["risk"],
            "requirements": requirements_of(ent.get("files") or {}), "transport": ent.get("transport", "rest"),
            "verdict": verdict, "reasons": reasons}


class SkillPipeline:
    def __init__(self, sk):
        self.sk, self.app = sk, sk.app
        self._local = threading.local()

    @property
    def checking(self) -> str:
        """Name of the skill under verification in this thread ('' when none)."""
        return getattr(self._local, "name", "")

    # ---- the whole pipeline for one source skill
    def acquire(self, repo: str, path: str = "", ref: str = "", name: str = "", task_id: str = "", request: str = "",
                capability: dict | None = None, approved: bool = False) -> dict:
        """Inspect, evaluate, acquire (approval), integrate, test, register. Returns a run record with every step."""
        run = {"request": request, "capability": (capability or {}).get("id", ""), "source": {"repo": repo, "path": path, "ref": ref},
               "steps": [], "ok": False, "started": time.time()}
        ev_db = self.sk.evidence
        run_id = run["run_id"] = ev_db.start_run(repo, path, task_id, name=name)       # stage: discovered

        def step(name_, ok, **detail):
            run["steps"].append({"step": name_, "ok": bool(ok), "at": time.time(), **detail})
            self.app.events.emit("skill_pipeline", step=name_, ok=bool(ok), repo=repo, path=path, task_id=task_id)

        def fail(stage: str, error: str):
            ev_db.set_run_stage(run_id, "failed", error=error, detail={"stage_reached": stage})
            run["error"] = error

        if capability:
            step("identify", True, capability=capability["id"], title=capability["title"], request=request[:300])
        try:
            ent = self.sk._inspect(repo, path, ref, fresh=not approved)
        except SourceError as e:
            step("inspect", False, error=str(e))
            fail("discovered", str(e))
            return run
        v = ent["vetting"]
        step("inspect", True, commit=ent["commit_sha"], files=sorted(ent["files"])[:80], url=ent["url"],
             transport=ent.get("transport", "rest"), frontmatter={k: str(x)[:300] for k, x in v["frontmatter"].items()})
        ev_db.set_run_stage(run_id, "under_review", name=ent["name"], detail={"commit": ent["commit_sha"], "files": v["files"]})
        ev = evaluate(ent)
        step("evaluate", ev["verdict"] != "refused", **ev, findings=[f for f in v["findings"] if f["severity"] != "info"][:20])
        if ev["verdict"] == "refused":
            fail("under_review", "refused: vetting found HIGH risk (security vetting stays under the status machine)")
            return run
        if capability:
            ent["capability"] = capability
        if request:
            ent["request"] = request
        ent["_run_id"] = run_id
        try:
            res = self.sk.install_remote(repo, path, ref, name, task_id, approved=approved, _ent=ent)
        except PermissionError as e:
            step("acquire", False, error=f"approval: {e}")
            fail("under_review", f"not approved: {e}")
            run["error"] = f"not approved: {e}"
            return run
        if not res.get("ok"):
            step("acquire", False, error=res.get("error"))
            fail(ev_db.run(run_id)["stage"], res.get("error") or "install failed")
            run["error"] = res.get("error")
            run["result"] = res
            return run
        step("acquire", True, name=res["name"], path=res["path"], commit=res["commit_sha"])
        step("integrate", True, adaptation=res.get("adaptation"), triggers=res.get("triggers"), notice="NOTICE.md")
        ver = res.get("verification") or {}
        step("test", bool(ver.get("ok")), checks=ver.get("checks"))
        step("register", True, status=res.get("status"), registry=bool(self.sk.registry.get(res["name"])))
        ev_db.checked(res["name"], res["commit_sha"])
        step("monitor", True, baseline_commit=res["commit_sha"], note="the monitor compares this commit with upstream")
        run.update(ok=res.get("status") == "active", name=res["name"], status=res.get("status"), result=res)
        return run

    # ---- checks
    def _model(self, name: str, llm=None):
        mode = str(self.app.settings.get("skills_engine.functional_model", "auto"))
        if llm is not None:
            return _Recorder(llm), REAL
        cand = getattr(self.app, "llm", None)
        if mode != "standin" and cand is not None:
            try:
                if bool(cand.available):
                    return _Recorder(cand), REAL
            except Exception:  # noqa: BLE001
                pass
        if mode == "real":
            return None, REAL
        return StandInModel(name), STANDIN

    def context_check(self, name: str, task: str = "") -> dict:
        man = self.sk.manifest(name) or {}
        task = task or next((t.get("task") for t in man.get("tests", []) if t.get("kind") == "context" and t.get("task")), "") \
            or (man.get("triggers") or [name])[0]
        prev, self._local.name = self.checking, name
        try:
            text = self.sk.instructions_for(task)
        finally:
            self._local.name = prev
        ok = f"## Skill: {name}" in text
        detail = {"task": task, "in_context": ok, "context_chars": len(text)}
        self.sk.evidence.record(name, "context", ok, detail, commit_sha=self._commit(name))
        return {"check": "context", "ok": ok, **detail}

    def functional_check(self, name: str, task: str = "", llm=None, expect: list | None = None) -> dict:
        man = self.sk.manifest(name) or {}
        ft = next((t for t in man.get("tests", []) if t.get("kind") == "functional"), {})
        task = task or ft.get("task") or (f"Use the skill '{man.get('title') or name}' for a short example: in three short "
                                          f"points, show how you would apply it to a small task of your choice.")
        expect = list(expect if expect is not None else ft.get("expect", []))
        model, kind = self._model(name, llm)
        if model is None:
            detail = {"task": task, "model": kind, "error": "no model answers and the setting asks for a real model"}
            self.sk.evidence.record(name, "functional", False, detail, model=kind, commit_sha=self._commit(name))
            return {"check": "functional", "ok": False, **detail}
        prev, self._local.name = self.checking, name
        try:
            res = _runner(_QuietApp(self.app), model).run(task, task_id="skillcheck-" + uuid.uuid4().hex[:8])
        except Exception as e:  # noqa: BLE001
            res = {"status": "failed", "message": f"{type(e).__name__}: {e}", "task_id": ""}
        finally:
            self._local.name = prev
        sys_texts = [str(m.get("content") or "") for msgs in model.seen for m in msgs if m.get("role") == "system"]
        in_ctx = any(f"## Skill: {name}" in s for s in sys_texts)
        answer = str(res.get("message") or "")
        missing = [w for w in expect if w.lower() not in answer.lower()] if kind == REAL else []
        ok = res.get("status") in ("completed", "unverified") and in_ctx and bool(answer.strip()) and not missing
        detail = {"task": task, "task_id": res.get("task_id", ""), "task_status": res.get("status"), "in_context": in_ctx,
                  "model": kind, "answer_excerpt": answer[:700], "expect": expect, "missing": missing,
                  "note": ("stand-in model: proves the skill reached the model through the agent and the task finished; "
                           "it does not judge answer quality") if kind == STANDIN else "answered by the configured model"}
        self.sk.evidence.record(name, "functional", ok, detail, model=kind, commit_sha=self._commit(name), task_id=res.get("task_id", ""))
        return {"check": "functional", "ok": ok, **detail}

    def format_check(self, name: str) -> dict:
        s = self.sk.discover().get(name)
        if not s:
            return {"check": "format", "ok": False, "problems": ["not installed"]}
        remote = bool(self.sk.registry.get(name))
        r = spec.validate(s["path"], require_frontmatter=remote, strict_refs=remote)
        dep = self.sk.dependencies(name)
        detail = {"problems": r["problems"], "warnings": r["warnings"], "dependencies": {k: dep[k] for k in (
            "missing_skills", "missing_python", "missing_tools", "version_conflicts", "cycle")}}
        ok = r["ok"] and not dep["cycle"] and not dep["missing_skills"]
        self.sk.evidence.record(name, "format", ok, detail, commit_sha=self._commit(name))
        return {"check": "format", "ok": ok, **detail}

    def verify(self, name: str, llm=None, functional: bool = True, task: str = "") -> dict:
        """All checks for one installed skill; sets its status (active or failed) and its switch accordingly."""
        checks = [self.format_check(name)]
        if checks[0]["ok"]:
            checks.append(self.context_check(name))
            if functional and checks[-1]["ok"]:
                checks.append(self.functional_check(name, task=task, llm=llm))
        ok = all(c["ok"] for c in checks) and (not functional or len(checks) == 3)
        failed = next((c for c in checks if not c["ok"]), None)
        reason = "" if ok else f"{failed['check']} check failed" if failed else "not all checks ran"
        self.sk.evidence.set_status(name, "active" if ok else "failed", reason, verified_at=time.time())
        if ok:
            self.sk._set(name, True)
        elif self.sk.registry.get(name):         # downloaded skills that fail are switched off
            self.sk._set(name, False)
        self.app.audit.record("skill_verified", skill=name, ok=ok, reason=reason)
        return {"ok": ok, "name": name, "status": "active" if ok else "failed", "reason": reason, "checks": checks}

    def _commit(self, name: str) -> str:
        row = self.sk.registry.get(name)
        return (row or {}).get("commit_sha") or ""

    # ---- integration of downloaded files (called by SkillManager._write_install)
    @staticmethod
    def integrate(ent: dict, name: str) -> tuple[dict, dict, dict]:
        """(files to write, adaptation report, manifest) for a downloaded skill."""
        v, fm = ent["vetting"], ent["vetting"]["frontmatter"]
        files, report = adapt.neutralize_files(ent["files"])
        desc, _ = adapt.neutralize(fm.get("description", ""))
        title, _ = adapt.neutralize(fm.get("name") or name)
        cap = ent.get("capability") or {}
        triggers = spec.derive_triggers(name, desc, cap.get("triggers"))
        src = {"kind": "github", "repo": ent["repo"], "path": ent["path"], "commit": ent["commit_sha"], "license": v["license"],
               "url": ent["url"]}
        files["NOTICE.md"] = adapt.notice(src, v["license"], v.get("license_file", ""), report).encode("utf-8")
        tests = [{"kind": "format"}, {"kind": "context", "task": triggers[min(2, len(triggers) - 1)]}]
        tests.append({"kind": "functional", "task": ent.get("request") or ""} if ent.get("request") else {"kind": "functional"})
        if fm.get("test"):
            tests.append({"kind": "command", "run": fm["test"]})
        manifest = {
            "format": spec.FORMAT, "id": f"github/{ent['repo']}/{ent['path']}".rstrip("/"), "name": name, "title": title,
            "description": desc, "version": fm.get("version") or ent["commit_sha"][:7], "source": src,
            "dependencies": {"skills": [], "python": [], "tools": []}, "requirements": requirements_of(ent["files"]),
            "permissions": ["instructions"] + (["run_commands"] if v["has_code"] else []),
            "input_schema": spec.DEFAULT_INPUT, "output_schema": spec.DEFAULT_OUTPUT,
            "handler": {"kind": "instructions", "entry": "SKILL.md"}, "tests": tests, "status": "installed",
            "triggers": triggers, "enabled_by_default": True, "adapted": report,
            # pre-format-2 keys kept for older readers
            "repo": ent["repo"], "path": ent["path"], "commit_sha": ent["commit_sha"], "license": v["license"],
        }
        if cap:
            manifest["capability"] = cap["id"]
            manifest["category"] = cap["category"]
        return files, report, manifest
