"""Application container: builds every subsystem; a module that fails to load is reported, not fatal."""
from __future__ import annotations

import importlib
import traceback
from pathlib import Path

from .config import PLATFORM, Settings, detect_capabilities, clamp_policy
from .core.approval import ApprovalEngine
from .core.audit import AuditLog
from .core.db import DB
from .core.events import EventBus
from .core.stop import StopController
from .core.undo import UndoJournal
from .agent.tools import ToolRegistry, ToolExecutor

NETWORK_CATEGORIES = ("network", "download", "network_send", "publish")

# (attribute, module path, class name) - construction order matters (later modules may use earlier ones)
MODULES = [
    ("terminal", "wonba.exec.terminal", "TerminalManager"),
    ("files", "wonba.control.files", "FileController"),
    ("system", "wonba.control.system", "SystemController"),
    ("desktop", "wonba.control.desktop", "DesktopController"),
    ("toolchain", "wonba.dev.toolchain", "Toolchain"),
    ("github", "wonba.dev.github", "GitHub"),
    ("projects", "wonba.dev.projects", "ProjectManager"),
    ("twin", "wonba.twin.twin", "DigitalTwin"),
    ("jobs", "wonba.core.jobs", "JobQueue"),
    ("memory", "wonba.memory.store", "MemoryStore"),
    ("skills", "wonba.skills.manager", "SkillManager"),
    ("agent", "wonba.agent.orchestrator", "Orchestrator"),
    ("pm", "wonba.agent.pm", "ProjectEngine"),
    ("genesis", "wonba.agent.genesis", "Genesis"),
    ("custom_agents", "wonba.agent.custom_agents", "CustomAgents"),
    ("documents", "wonba.dev.documents", "DocumentEngine"),
    ("file_operator", "wonba.dev.file_operator", "FileOperator"),
    ("browser", "wonba.control.browser", "BrowserController"),
    ("pictures", "wonba.control.pictures", "Pictures"),
    ("computer", "wonba.control.computer", "ComputerUse"),
    ("office", "wonba.control.office", "OfficeApps"),
    ("design", "wonba.control.design", "DesignTools"),
    ("evolution", "wonba.evolution.lab", "EvolutionLab"),
    ("integrations", "wonba.integrations.manager", "IntegrationManager"),
    ("downloads", "wonba.control.downloads", "Downloader"),
]


class App:
    def __init__(self, data_dir: str | Path | None = None, workspace: str | Path | None = None,
                 offline: bool | None = None, modules: list | None = None):
        self.settings = Settings(data_dir, workspace)
        self.platform = PLATFORM
        self.caps = detect_capabilities()
        self.data_dir, self.workspace = self.settings.data_dir, self.settings.workspace
        self.events = EventBus()
        self.audit = AuditLog(self.settings.sub("audit") / "audit.jsonl")
        self.stop = StopController(self.events, self.audit)
        self.db = DB(self.data_dir / "wonba.db")
        self.approvals = ApprovalEngine(self.settings.get("approval"), self.events, self.audit, self.stop,
                                        self.settings.get("approval_timeout", 900))
        self.undo = UndoJournal(self.db, self.settings.sub("undo"), self.audit, self.events)
        self.tools = ToolRegistry()
        self.executor = ToolExecutor(self)
        self.offline = False
        self.set_offline(bool(self.settings.get("offline", False)) if offline is None else offline, persist=False)
        self.module_errors: dict[str, str] = {}
        self.llm = None
        try:
            from .llm.client import LLMClient
            self.llm = LLMClient.from_settings(self.settings)
        except Exception as e:  # noqa: BLE001
            self.module_errors["llm"] = f"{type(e).__name__}: {e}"
        self.models = None
        try:
            from .llm.providers import ProviderManager
            self.models = ProviderManager(self)
            chosen = self.models.client("chat")
            if chosen is not None:
                self.llm = chosen
        except Exception as e:  # noqa: BLE001
            self.module_errors["models"] = f"{type(e).__name__}: {e}"
        for attr, mod, cls in MODULES:
            setattr(self, attr, None)
            if modules is not None and attr not in modules:
                continue
            try:
                setattr(self, attr, getattr(importlib.import_module(mod), cls)(self))
            except Exception as e:  # noqa: BLE001
                self.module_errors[attr] = f"{type(e).__name__}: {e}"
                self.module_errors[attr + "_trace"] = traceback.format_exc(limit=4)
        for attr, _, _ in MODULES:
            obj = getattr(self, attr, None)
            if obj is not None and hasattr(obj, "register_tools"):
                try:
                    obj.register_tools(self.tools)
                except Exception as e:  # noqa: BLE001
                    self.module_errors[attr + ".tools"] = f"{type(e).__name__}: {e}"
        self.stop.on_stop(self._on_stop)
        self.audit.record("app_start", platform=self.platform, caps=self.caps.to_dict(), offline=self.offline,
                          module_errors={k: v for k, v in self.module_errors.items() if not k.endswith("_trace")})

    # ---- helpers for modules
    def guard(self, action: str, assessment, summary: str, details: dict | None = None, task_id: str = ""):
        """Ask for approval (per policy) for an internal step; raises PermissionError if refused."""
        d = self.approvals.request(action, assessment, summary, details or {}, task_id)
        if not d.approved:
            raise PermissionError(f"{d.mode}: {d.reason or summary}")
        return d

    def set_offline(self, flag: bool, persist: bool = True):
        self.offline = bool(flag)
        policy = clamp_policy(self.settings.get("approval"))
        if self.offline:
            for cat in NETWORK_CATEGORIES:
                policy[cat] = "block"
        self.approvals.policy = policy
        if persist:
            self.settings.set("offline", self.offline)
        self.events.emit("offline_changed", offline=self.offline)

    def _on_stop(self, reason):
        for name in ("terminal", "projects", "agent", "desktop"):
            obj = getattr(self, name, None)
            fn = getattr(obj, "on_stop", None) if obj is not None else None
            if fn:
                try:
                    fn(reason)
                except Exception:
                    pass
        self.approvals.cancel_all("stop")

    def status(self) -> dict:
        return {"platform": self.platform, "caps": self.caps.to_dict(), "offline": self.offline,
                "stopped": self.stop.stopped, "workspace": str(self.workspace), "data_dir": str(self.data_dir),
                "tools": len(self.tools.names()),
                "modules": {a: getattr(self, a, None) is not None for a, _, _ in MODULES},
                "module_errors": {k: v for k, v in self.module_errors.items() if not k.endswith("_trace")}}

    def close(self):
        try:
            jobs = getattr(self, "jobs", None)
            if jobs is not None and hasattr(jobs, "stop"):
                jobs.stop()                                     # stop the background job worker/idle threads
            if getattr(self, "models", None) is not None and hasattr(self.models, "close"):
                self.models.close()                             # stop the built-in llama-server
            self.stop.trigger("shutdown") if getattr(self, "terminal", None) else None
            integ = getattr(self, "integrations", None)
            if integ is not None and hasattr(integ, "close"):
                integ.close()                                   # stop MCP server processes cleanly
            br = getattr(self, "browser", None)
            if br is not None:
                try:
                    br.close()                                  # WONBA's own browser window
                except Exception:  # noqa: BLE001
                    pass
        finally:
            self.db.close()
