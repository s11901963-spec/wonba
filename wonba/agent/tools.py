"""Tool contract shared by every module: registry + executor (validation, risk, approval, audit, redaction)."""
from __future__ import annotations

import json
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.redact import redact_obj
from ..core.risk import Assessment
from ..core.stop import StoppedError


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict                                   # JSON schema (type=object)
    handler: Callable[[dict, "ToolContext"], Any]       # returns dict (preferred) or str
    assess: Callable[[dict, "ToolContext"], Assessment] | None = None
    categories: tuple = ("read",)                      # used when assess is None
    group: str = "core"                                # files|exec|dev|system|desktop|memory|control|skills
    platforms: tuple = ("windows", "linux", "macos", "ios")
    summary: Callable[[dict], str] | None = None       # human readable one-liner for approval cards
    network: bool = False                              # disabled in offline mode

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


@dataclass
class ToolContext:
    app: Any                       # wonba.app.App
    task_id: str = ""
    step: int = 0
    extra: dict = field(default_factory=dict)

    @property
    def stop(self):
        return self.app.stop


@dataclass
class ToolOutcome:
    call_id: str
    tool: str
    ok: bool
    data: Any = None
    error: str = ""
    status: str = "ok"            # ok | error | denied | blocked | stopped | invalid
    duration: float = 0.0
    risk: dict = field(default_factory=dict)
    approval: str = ""

    def to_model_text(self, limit: int = 6000) -> str:
        body = {"ok": self.ok, "status": self.status}
        if self.error:
            body["error"] = self.error
        if self.data is not None:
            body["result"] = self.data
        txt = json.dumps(body, ensure_ascii=False, default=str)
        if len(txt) > limit:
            txt = txt[: limit // 2] + f"\n...[{len(txt) - limit} chars truncated]...\n" + txt[-limit // 2:]
        return txt

    def to_dict(self):
        return {"call_id": self.call_id, "tool": self.tool, "ok": self.ok, "status": self.status,
                "error": self.error, "duration": round(self.duration, 3), "risk": self.risk,
                "approval": self.approval, "data": self.data}


def _check_type(v, t) -> bool:
    return {"string": isinstance(v, str), "integer": isinstance(v, int) and not isinstance(v, bool),
            "number": isinstance(v, (int, float)) and not isinstance(v, bool), "boolean": isinstance(v, bool),
            "array": isinstance(v, list), "object": isinstance(v, dict)}.get(t, True)


def validate_args(schema: dict, args: dict) -> str:
    if not isinstance(args, dict):
        return "arguments must be a JSON object"
    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in args:
            return f"missing required argument '{req}'"
    for k, v in args.items():
        if k not in props:
            continue
        spec = props[k]
        t = spec.get("type")
        if t and not _check_type(v, t):
            if t == "integer" and isinstance(v, str) and v.strip().lstrip("-").isdigit():
                args[k] = int(v)
                continue
            if t == "boolean" and isinstance(v, str) and v.lower() in ("true", "false"):
                args[k] = v.lower() == "true"
                continue
            return f"argument '{k}' must be {t}"
        if "enum" in spec and v not in spec["enum"]:
            return f"argument '{k}' must be one of {spec['enum']}"
    return ""


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool):
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def list(self, groups=None, platform: str | None = None, offline: bool = False) -> list[Tool]:
        out = []
        for t in self._tools.values():
            if groups and t.group not in groups:
                continue
            if platform and platform not in t.platforms:
                continue
            if offline and t.network:
                continue
            out.append(t)
        return sorted(out, key=lambda t: (t.group, t.name))


class ToolExecutor:
    def __init__(self, app):
        self.app = app

    def execute(self, name: str, args: dict, ctx: ToolContext, call_id: str = "") -> ToolOutcome:
        app = self.app
        call_id = call_id or uuid.uuid4().hex[:10]
        tool = app.tools.get(name)
        t0 = time.time()
        if tool is None:
            return ToolOutcome(call_id, name, False, error=f"unknown tool '{name}'", status="invalid")
        if app.offline and tool.network:
            return ToolOutcome(call_id, name, False, error="offline mode: network tools are disabled", status="blocked")
        if app.platform not in tool.platforms:
            return ToolOutcome(call_id, name, False, error=f"not available on {app.platform}", status="invalid")
        allowed = (ctx.extra or {}).get("allowed_tools")
        if allowed is not None and name not in allowed and name != "task_done":
            # a custom agent's own, fixed tool subset (see agent/custom_agents.py): enforced here, not only hidden
            # from the model, so a disallowed tool is refused even if something still tries to call it.
            return ToolOutcome(call_id, name, False, error=f"tool '{name}' is not allowed for this agent", status="denied")
        args = dict(args or {})
        err = validate_args(tool.parameters, args)
        if err:
            return ToolOutcome(call_id, name, False, error=err, status="invalid")
        try:
            assessment = tool.assess(args, ctx) if tool.assess else Assessment(set(tool.categories))
        except Exception as e:  # noqa: BLE001
            assessment = Assessment({"execute"}, [f"risk analysis failed: {e}"])
        hook = (ctx.extra or {}).get("assess_extra")       # e.g. screen control: what the click target says
        if hook is not None:
            try:
                more = hook(name, args)
                if more is not None:
                    assessment.merge(more)
            except Exception as e:  # noqa: BLE001
                assessment.add("execute", f"extra risk check failed: {e}")
        summary = tool.summary(args) if tool.summary else f"{name} {json.dumps(args, ensure_ascii=False)[:300]}"
        if (ctx.extra or {}).get("summary_prefix"):
            summary = f"{ctx.extra['summary_prefix']}{summary}"
        risk = assessment.to_dict()
        app.events.emit("tool_start", task_id=ctx.task_id, call_id=call_id, tool=name, summary=summary,
                        args=redact_obj(args), risk=risk)
        decision = app.approvals.request(name, assessment, summary, {"args": redact_obj(args)}, ctx.task_id)
        if not decision.approved:
            status = {"blocked": "blocked", "stopped": "stopped"}.get(decision.mode, "denied")
            out = ToolOutcome(call_id, name, False, error=f"{status}: {decision.reason}", status=status,
                              risk=risk, approval=decision.mode, duration=time.time() - t0)
            self._finish(ctx, out, summary, args)
            return out
        try:
            app.stop.check()
            data = tool.handler(args, ctx)
            if isinstance(data, dict) and data.get("ok") is False:
                out = ToolOutcome(call_id, name, False, data=redact_obj(data), error=str(data.get("error", "")),
                                  status="error", risk=risk, approval=decision.mode)
            else:
                out = ToolOutcome(call_id, name, True, data=redact_obj(data), risk=risk, approval=decision.mode)
        except StoppedError as e:
            out = ToolOutcome(call_id, name, False, error=str(e), status="stopped", risk=risk, approval=decision.mode)
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc(limit=3)
            out = ToolOutcome(call_id, name, False, error=f"{type(e).__name__}: {e}", status="error",
                              data={"traceback": tb[-1500:]}, risk=risk, approval=decision.mode)
        out.duration = time.time() - t0
        self._finish(ctx, out, summary, args)
        return out

    def _finish(self, ctx, out: ToolOutcome, summary: str, args: dict):
        app = self.app
        app.audit.record("tool_call", task_id=ctx.task_id, call_id=out.call_id, tool=out.tool, summary=summary,
                         args=args, status=out.status, ok=out.ok, error=out.error, risk=out.risk,
                         approval=out.approval, duration=round(out.duration, 3),
                         result_preview=json.dumps(out.data, ensure_ascii=False, default=str)[:800])
        app.events.emit("tool_end", task_id=ctx.task_id, call_id=out.call_id, tool=out.tool, ok=out.ok,
                        status=out.status, error=out.error, duration=round(out.duration, 3),
                        preview=json.dumps(out.data, ensure_ascii=False, default=str)[:1500])
