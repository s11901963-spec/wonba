"""Skill monitoring (System 5, skill part): repository availability, version updates, a security re-check of the
installed files, dependency compatibility and stored failures. Each problem is an incident with its evidence, its cause
and the action taken (evidence.py: skill_incidents).

Policy: nothing is updated or replaced by the monitor. A new upstream commit only marks the skill "update available"
(updating asks the user and re-runs every check). A skill whose installed files now fail the security vetting or the
format check is switched off (a safe, reversible repair) and the incident says how to restore it; a kept previous
version can be restored with rollback, which verifies it again. Failed checks are re-run once before an incident opens.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from . import spec, vetting
from .discovery import SourceError


class SkillMonitor:
    def __init__(self, sk):
        self.sk, self.app, self.ev = sk, sk.app, sk.evidence
        self._thread = None
        self._lock = threading.Lock()

    # ---- one pass
    def check(self, name: str = "", network: bool = True) -> dict:
        with self._lock:
            return self._check(name, network)

    def _files(self, folder: Path) -> dict:
        out = {}
        for p in folder.rglob("*"):
            if p.is_file() and len(out) < 400:
                out[str(p.relative_to(folder)).replace("\\", "/")] = p.read_bytes()
        return out

    def _check(self, only: str, network: bool) -> dict:
        disc = self.sk.discover()
        regs = {r["name"]: r for r in self.sk.registry.list()}
        names = [only] if only else sorted(disc)
        results, opened = [], []
        for name in names:
            s = disc.get(name)
            if s is None:
                continue
            r = {"name": name, "checks": []}
            folder = Path(s["path"])
            # format and integrity of what is on disk
            fmt = spec.validate(folder, require_frontmatter=name in regs, strict_refs=name in regs)
            r["checks"].append({"check": "format", "ok": fmt["ok"], "problems": fmt["problems"]})
            if not fmt["ok"]:
                opened.append(self._open(name, "integrity", "high", {"problems": fmt["problems"]},
                                         "the installed files no longer pass the format check (changed or damaged)",
                                         self._switch_off(name)))
            else:
                self.ev.resolve(name, "integrity", "format check passes again")
            # dependencies
            dep = self.sk.dependencies(name)
            bad = {k: dep[k] for k in ("missing_skills", "missing_python", "missing_tools", "version_conflicts", "cycle") if dep[k]}
            r["checks"].append({"check": "dependencies", "ok": not bad, "problems": bad})
            if bad:
                opened.append(self._open(name, "dependencies", "medium", bad, "a dependency is missing or incompatible",
                                         "reported; install it with approval or turn the skill off"))
            else:
                self.ev.resolve(name, "dependencies", "dependencies present")
            reg = regs.get(name)
            if reg:
                # security re-check of the installed files
                v = vetting.vet(self._files(folder), reg.get("license") or "")
                high = [f for f in v["findings"] if f["severity"] == "high" and f["rule"] != "license-restrictive"]
                r["checks"].append({"check": "security", "ok": not high, "risk": v["risk"], "findings": high[:10]})
                if high:
                    opened.append(self._open(name, "security", "high", {"findings": high[:10]},
                                             "the installed files contain a high-risk pattern", self._switch_off(name)))
                else:
                    self.ev.resolve(name, "security", "vetting passes")
                # repository availability and version
                if network and not self.app.offline:
                    try:
                        up = self.sk.discovery.commit_sha(reg["repo"], reg["ref"] or "HEAD")
                        r["checks"].append({"check": "source", "ok": True, "upstream": up, "installed": reg["commit_sha"]})
                        self.ev.resolve(name, "source_unavailable", "source reachable again")
                        st = self.ev.status(name) or {}
                        if up != reg["commit_sha"]:
                            if st.get("status") in ("active", None, ""):
                                self.ev.set_status(name, "update_available", f"upstream commit {up[:10]}")
                        elif st.get("status") == "update_available":
                            self.ev.set_status(name, "active", "up to date")
                        self.ev.checked(name, up)
                    except SourceError as e:
                        r["checks"].append({"check": "source", "ok": False, "error": str(e)[:300]})
                        opened.append(self._open(name, "source_unavailable", "medium", {"error": str(e)[:500], "repo": reg["repo"]},
                                                 "the source repository could not be reached or was removed",
                                                 "the installed version keeps working; updates are paused"))
            # failures recorded by checks: re-run once, then open an incident
            last = self.sk.evidence.latest(name)
            failed = [k for k in ("functional", "context") if k in last and not last[k]["ok"]]
            if failed and (self.ev.status(name) or {}).get("status") == "failed" and self.sk.is_enabled(name) is False and reg:
                again = self.sk.pipeline.verify(name, functional="functional" in failed)
                r["checks"].append({"check": "re-test", "ok": again["ok"]})
                if not again["ok"]:
                    kept = [h for h in self.sk.registry.history(name) if not h["active"] and h["kept"]]
                    opened.append(self._open(name, "skill_failure", "medium", {"checks": again["checks"]},
                                             again["reason"] or "a check failed",
                                             "switched off; " + ("a previous version is kept: roll back to restore it" if kept else
                                                                 "no previous version is kept")))
                else:
                    self.ev.resolve(name, "skill_failure", "re-test passed")
            r["ok"] = all(c["ok"] for c in r["checks"])
            results.append(r)
        self.app.db.kv_set("skills_monitor_last", time.time())
        self.app.audit.record("skill_monitor", checked=len(results), problems=sum(1 for r in results if not r["ok"]))
        return {"ok": True, "checked": len(results), "results": results, "incidents_opened": [i for i in opened if i],
                "updates": [r["name"] for r in results for c in r["checks"] if c["check"] == "source" and c.get("ok")
                            and c.get("upstream") != c.get("installed")], "at": time.time()}

    def _switch_off(self, name: str) -> str:
        if self.sk.is_enabled(name):
            self.sk._set(name, False)
            self.ev.set_status(name, "failed", "switched off by the monitor")
            return "switched off (turn it on again after checking, or roll back)"
        return "already off"

    def _open(self, name, kind, severity, evidence, cause, action) -> int:
        return self.ev.incident(name, kind, severity, evidence, cause, action)

    def incidents(self, limit: int = 50, name: str = "") -> list:
        return self.ev.incidents(limit, name)

    # ---- schedule (started by the desktop UI server)
    def start_schedule(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return False
        hours = float(self.app.settings.get("skills_engine.monitor_hours", 24) or 0)
        if hours <= 0:
            return False

        def loop():
            time.sleep(90)
            while True:
                last = float(self.app.db.kv_get("skills_monitor_last", 0) or 0)
                if time.time() - last >= hours * 3600:
                    try:
                        self.check()
                    except Exception as e:  # noqa: BLE001
                        self.app.audit.record("skill_monitor_error", error=f"{type(e).__name__}: {e}")
                time.sleep(min(3600, hours * 3600))
        self._thread = threading.Thread(target=loop, daemon=True, name="wonba-skill-monitor")
        self._thread.start()
        return True
