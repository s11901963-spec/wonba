"""Local LLM client (stdlib only).

One OpenAI-compatible code path serves Ollama (/v1), llama.cpp `llama-server`, OnDevice LLM on iPad/iPhone
(port 11434, Bearer key) and any other local OpenAI-compatible server. Ollama / llama.cpp extras are used
when detected. Loopback requests never go through a proxy.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field

from .. import __version__ as _VERSION
from . import gemini_native


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    raw_arguments: str = ""

    def to_openai(self) -> dict:
        return {"id": self.id, "type": "function",
                "function": {"name": self.name, "arguments": json.dumps(self.arguments, ensure_ascii=False)}}


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list = field(default_factory=list)
    finish_reason: str = ""
    usage: dict = field(default_factory=dict)
    reasoning: str = ""
    model: str = ""
    parsed_from_text: bool = False
    effort: str = ""
    backup: bool = False        # the WONBA server's free last-resort model answered (the level's own models did not)


def is_loopback(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").strip("[]")
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# ------------------------------------------------------------------ a failed call, said plainly
_HTTP_FAIL = re.compile(r"^HTTP (\d{3}) from (\S+): ?(.*)$", re.S)
_NO_REACH = re.compile(r"^cannot reach (\S+): (.*)$", re.S)


def _service_said(detail: str) -> str:
    """The message a service put in its error reply ({"error": {"message": ...}} or {"error": "..."}), if any."""
    try:
        d = json.loads(detail)
    except ValueError:
        return ""
    e = d.get("error") if isinstance(d, dict) else None
    if isinstance(e, dict):
        e = e.get("message")
    return e.strip()[:300] if isinstance(e, str) else ""


def explain_error(err, ar: bool = False) -> str:
    """What happened when a model could not answer, and what the person can do, in their language.
    The technical text (addresses, raw replies) is for the log, not for this message."""
    text = str(err)
    m = _HTTP_FAIL.match(text)
    if m:
        code, local, said = int(m.group(1)), is_loopback(m.group(2)), _service_said(m.group(3).strip())
        if said and (code == 429 or code >= 500 or not local):
            return said
        if code in (401, 403):
            return ("رفضت خدمة النموذج المفتاح (غير صحيح أو بلا صلاحية لهذا النموذج). حدّثه من صفحة النماذج." if ar else
                    "The model service refused the key (wrong, or not allowed for this model). Update it on the models page.")
        if code == 402:
            return ("انتهى الرصيد لدى مزوّد النموذج. اشحن الحساب أو اختر مستوى آخر من صفحة النماذج." if ar else
                    "The model provider says the credit has run out. Top it up, or pick another level on the models page.")
        if code == 404:
            return ("النموذج المطلوب غير موجود لدى الخدمة (ربما تغيّر اسمه). اختر نموذجاً آخر من صفحة النماذج." if ar else
                    "The service does not have this model (its name may have changed). Pick another one on the models page.")
        if code == 429:
            return ("خدمة النموذج مشغولة أو وصلت للحد المسموح. انتظر قليلاً ثم حاول مرة ثانية." if ar else
                    "The model service is busy or at its limit. Wait a little and try again.")
        if code >= 500:
            return (f"خدمة النموذج لا تستجيب الآن (خطأ {code}). حاول بعد قليل." if ar else
                    f"The model service is not answering right now (error {code}). Try again shortly.")
        return (f"تعذّر الحصول على رد من النموذج (خطأ {code}). {said}".strip() if ar else
                f"The model could not answer (error {code}). {said}".strip())
    m = _NO_REACH.match(text)
    if m:
        if is_loopback(m.group(1)):
            return ("النموذج المحلي على جهازك لا يعمل الآن (Ollama أو llama-server غير مشغّل). شغّله، أو اختر مستوى "
                    "من سيرفر WONBA في صفحة النماذج." if ar else
                    "The model on this computer is not running (Ollama or llama-server). Start it, or pick a WONBA "
                    "server level on the models page.")
        return ("تعذّر الوصول إلى خدمة النموذج. تأكد من اتصال الإنترنت ثم حاول مرة ثانية." if ar else
                "Could not reach the model service. Check the internet connection and try again.")
    if text.startswith("no local model configured"):
        return ("لا يوجد نموذج جاهز للعمل. شغّل Ollama أو llama-server على جهازك، أو اختر مستوى من سيرفر WONBA في "
                "صفحة النماذج." if ar else
                "No model is ready. Start Ollama or llama-server on this computer, or pick a WONBA server level on "
                "the models page.")
    return (f"تعذّر الحصول على رد من النموذج: {text[:300]}" if ar else f"The model could not answer: {text[:300]}")


_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_DEFAULT = urllib.request.build_opener()


# Cloudflare refuses Python's default "Python-urllib" signature (error 1010), so the app names itself.
USER_AGENT = f"WONBA/{_VERSION} (desktop app; +https://s11901963-spec.github.io/wonba/)"


def http_json(method: str, url: str, body=None, headers=None, timeout: float = 30, stream: bool = False):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT, **(headers or {})}
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        resp = (_NOPROXY if is_loopback(url) else _DEFAULT).open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = e.read()[:600].decode("utf-8", "replace")
        raise LLMError(f"HTTP {e.code} from {url}: {detail}") from e
    except (urllib.error.URLError, OSError) as e:
        raise LLMError(f"cannot reach {url}: {getattr(e, 'reason', e)}") from e
    if stream:
        return resp
    with resp:
        raw = resp.read()
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return {"_text": raw.decode("utf-8", "replace")}


# ------------------------------------------------------------------ text helpers
_THINK = re.compile(r"<think>(.*?)</think>", re.S | re.I)


def split_think(text: str) -> tuple[str, str]:
    if not text:
        return "", ""
    thoughts = [m.group(1).strip() for m in _THINK.finditer(text)]
    rest = _THINK.sub("", text)
    if re.match(r"\s*<think>", rest, re.I):          # unterminated reasoning block
        thoughts.append(re.sub(r"(?is)^\s*<think>", "", rest).strip())
        rest = ""
    return rest.strip(), "\n".join(t for t in thoughts if t)


def _json_spans(text: str):
    """Yield (start, end, obj) for every balanced top-level JSON object in text."""
    i, n = 0, len(text)
    while i < n:
        s = text.find("{", i)
        if s < 0:
            return
        depth, j, q, esc = 0, s, False, False
        while j < n:
            ch = text[j]
            if q:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    q = False
            elif ch == '"':
                q = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        yield s, j + 1, json.loads(text[s:j + 1])
                        i = j + 1
                        break
                    except ValueError:
                        i = s + 1
                        break
            j += 1
        else:
            return


def _coerce_args(args) -> dict:
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        args = args.strip()
        if not args:
            return {}
        try:
            v = json.loads(args)
            return v if isinstance(v, dict) else {"input": v}
        except ValueError:
            return {"input": args}
    return {} if args is None else {"input": args}


def _as_calls(obj, names) -> list:
    if isinstance(obj, list):
        return [c for o in obj for c in _as_calls(o, names)]
    if not isinstance(obj, dict):
        return []
    if isinstance(obj.get("tool_calls"), list):
        return _as_calls(obj["tool_calls"], names)
    if isinstance(obj.get("function"), dict):
        obj = {**obj, **obj["function"]}
    name = obj.get("name") or obj.get("tool") or obj.get("tool_name") or obj.get("action")
    if not isinstance(name, str) or (names and name not in names):
        return []
    args = next((obj[k] for k in ("arguments", "parameters", "args", "input", "action_input") if k in obj), {})
    return [ToolCall("call_" + uuid.uuid4().hex[:8], name, _coerce_args(args),
                     args if isinstance(args, str) else json.dumps(args, ensure_ascii=False))]


def parse_text_tool_calls(text: str, names=None) -> tuple[list, str]:
    """Recover tool calls that a model wrote as text (Hermes <tool_call>, <function=..>, ```json, bare JSON)."""
    if not text:
        return [], text
    names = set(names or [])
    calls, spans = [], []
    for m in re.finditer(r"<function=([\w\-.]+)>(.*?)</function>", text, re.S):
        if not names or m.group(1) in names:
            calls.append(ToolCall("call_" + uuid.uuid4().hex[:8], m.group(1), _coerce_args(m.group(2)), m.group(2)))
            spans.append((m.start(), m.end()))
    for m in re.finditer(r"<tool_call>(.*?)(?:</tool_call>|$)", text, re.S):
        found = [c for _, _, o in _json_spans(m.group(1)) for c in _as_calls(o, names)]
        if found:
            calls += found
            spans.append((m.start(), m.end()))
    if not calls:
        for s, e, obj in _json_spans(text):
            found = _as_calls(obj, names)
            if found:
                calls += found
                spans.append((s, e))
    rest = text
    for s, e in sorted(spans, reverse=True):
        rest = rest[:s] + rest[e:]
    rest = re.sub(r"```(?:json|tool_call|tool)?\s*```", "", rest)
    rest = rest.replace("<|python_tag|>", "").strip()
    return calls, rest


def text_tool_prompt(tools: list) -> str:
    lines = ["You can use these tools. To call one, reply ONLY with:",
             '<tool_call>{"name": "<tool name>", "arguments": {...}}</tool_call>',
             "You may emit several <tool_call> blocks. When no tool is needed, answer normally.", "Tools:"]
    for t in tools:
        f = t.get("function", t)
        props = f.get("parameters", {}).get("properties", {})
        req = set(f.get("parameters", {}).get("required", []))
        params = ", ".join(f"{k}{'' if k in req else '?'}:{v.get('type', 'any')}" for k, v in props.items())
        lines.append(f"- {f['name']}({params}): {f.get('description', '')[:160]}")
    return "\n".join(lines)


def to_text_mode(messages: list, tools: list) -> list:
    """Convert a native tool conversation for servers/models without tool support."""
    out, sys_done = [], False
    for m in messages:
        role = m.get("role")
        if role == "system" and not sys_done:
            out.append({"role": "system", "content": (m.get("content") or "") + "\n\n" + text_tool_prompt(tools)})
            sys_done = True
        elif role == "assistant" and m.get("tool_calls"):
            body = "".join("<tool_call>" + json.dumps({"name": c["function"]["name"],
                                                         "arguments": _coerce_args(c["function"]["arguments"])},
                                                        ensure_ascii=False) + "</tool_call>" for c in m["tool_calls"])
            out.append({"role": "assistant", "content": ((m.get("content") or "") + "\n" + body).strip()})
        elif role == "tool":
            out.append({"role": "user", "content": f"[tool result: {m.get('name', '')}]\n{m.get('content', '')}"})
        else:
            out.append({"role": role, "content": m.get("content") or ""})
    if not sys_done:
        out.insert(0, {"role": "system", "content": text_tool_prompt(tools)})
    return out


# ------------------------------------------------------------------ client
class LLMClient:
    def __init__(self, base_url: str = "http://127.0.0.1:11434/v1", model: str = "", api_key: str = "",
                 timeout: float = 600, temperature: float = 0.2, max_tokens: int = 1200, native_tools: bool = True):
        self.timeout, self.temperature, self.max_tokens = timeout, temperature, max_tokens
        self.native_tools = native_tools
        self._app = None
        self._lock = threading.Lock()
        self.configure(base_url=base_url, model=model, api_key=api_key)

    @classmethod
    def from_settings(cls, settings) -> "LLMClient":
        g = lambda k, d=None: settings.get("llm." + k, d)  # noqa: E731
        return cls(g("base_url", "http://127.0.0.1:11434/v1"), g("model", ""), g("api_key", ""), g("timeout", 600),
                   g("temperature", 0.2), g("max_tokens", 1200), g("native_tools", True))

    def configure(self, base_url=None, model=None, api_key=None, **kw):
        if base_url is not None:
            b = (base_url or "http://127.0.0.1:11434/v1").strip().rstrip("/")
            self.gemini = gemini_native.is_gemini(b)               # Google's native API (AQ. auth keys)
            self.direct_url = b if b.endswith("/api/chat") else ""   # the WONBA server's level endpoint (Cloudflare)
            if self.gemini:
                self.root = self.v1 = gemini_native.native_base(b)
            elif b.endswith("/v1"):
                self.root, self.v1 = b[:-3], b
            elif urllib.parse.urlsplit(b).path.strip("/"):
                self.root = self.v1 = b                            # a versioned prefix given as is (/api/paas/v4, /api/v3)
            else:
                self.root, self.v1 = b, b + "/v1"
            self.base_url = b
        if model is not None:
            self.model = model
        if api_key is not None:
            self.api_key = api_key
        for k, v in kw.items():
            if hasattr(self, k) and v is not None:
                setattr(self, k, v)
        self._health = (0.0, None)
        self._provider = None
        self._no_tools = set()
        self._no_effort: set = set()      # (model, effort) pairs this provider refused
        if not hasattr(self, "level"):
            self.level, self.effort_chain, self.level_max_tokens = "", (), 0

    def set_level(self, level: str) -> "LLMClient":
        """Apply one of the five levels (max/strong/medium/light/fast): thinking effort + answer length."""
        from .levels import PROFILE, normalize
        lv = normalize(level)
        prof = PROFILE.get(lv, {"effort": (), "max_tokens": 0})
        self.level, self.effort_chain, self.level_max_tokens = lv, tuple(prof["effort"]), int(prof["max_tokens"])
        return self

    def _efforts(self, model: str) -> list:
        return [e for e in self.effort_chain if (model, e) not in self._no_effort] + [""]

    @staticmethod
    def _refused_option(err: Exception) -> bool:
        s = str(err)
        return "HTTP 400" in s or "HTTP 422" in s

    def attach(self, app):
        """Give the client access to offline mode + approval guard (used by pull)."""
        self._app = app

    @property
    def headers(self) -> dict:
        # evaluation runs (WONBA_TEST_TRAFFIC=1) say so, and the WONBA server then never spends its visitors' free backup
        extra = {"x-wonba-purpose": "test"} if os.environ.get("WONBA_TEST_TRAFFIC") == "1" else {}
        if not self.api_key:
            return extra
        if getattr(self, "gemini", False):
            return {"x-goog-api-key": self.api_key, **extra}
        return {"Authorization": f"Bearer {self.api_key}", **extra}

    def _get(self, url, timeout=None):
        return http_json("GET", url, headers=self.headers, timeout=timeout or 10)

    def _post(self, url, body, timeout=None, stream=False):
        return http_json("POST", url, body, headers=self.headers, timeout=timeout or self.timeout, stream=stream)

    # ---- discovery
    def detect_provider(self) -> str:
        if self._provider:
            return self._provider
        if self.gemini or self.direct_url:
            self._provider = "gemini" if self.gemini else "wonba-cloud"
            return self._provider
        try:
            if "version" in self._get(self.root + "/api/version", 4):
                self._provider = "ollama"
                return self._provider
        except LLMError:
            pass
        try:
            h = self._get(self.root + "/health", 4)
            if isinstance(h, dict) and (h.get("status") in ("ok", "loading model") or "slots_idle" in h):
                self._provider = "llama.cpp"
                return self._provider
        except LLMError:
            pass
        try:
            self._get(self.v1 + "/models", 6)          # raises if nothing answers
        except LLMError as e:
            if not re.search(r"HTTP (4\d\d|501)\b", str(e)):   # the server answered but has no model list (chat-only endpoint): fine
                raise
        self._provider = "openai-compatible"
        return self._provider

    def list_models(self) -> list[dict]:
        if self.gemini:
            return [{"id": n} for n in gemini_native.model_names(self._get(self.v1 + "/models?pageSize=1000"))]
        if self.direct_url:                          # the WONBA server: the levels it serves right now
            root = self.direct_url[: -len("/api/chat")]
            d = self._get(root + "/api/levels", 8)
            ids = [f"wonba-{x.get('id')}" for x in (d or {}).get("levels", []) if x.get("available")]
            if not ids:
                raise LLMError("خادم WONBA لا يقدّم أي مستوى الآن")
            return [{"id": i} for i in ids]
        if self.detect_provider() == "ollama":
            d = self._get(self.root + "/api/tags")
            return [{"id": m.get("name") or m.get("model"), "size": m.get("size"), "details": m.get("details", {})}
                    for m in d.get("models", [])]
        d = self._get(self.v1 + "/models")
        return [{"id": m.get("id"), "owned_by": m.get("owned_by", "")} for m in d.get("data", []) if m.get("id")]

    def health(self, refresh: bool = False) -> dict:
        ts, cached = self._health
        if cached is not None and not refresh and time.time() - ts < 10:
            return cached
        info = {"ok": False, "base_url": self.v1, "provider": None, "model": self.model, "models": [], "error": ""}
        try:
            info["provider"] = self.detect_provider()
            info["models"] = [m["id"] for m in self.list_models()]
            info["ok"] = True
            if not self.model and info["models"]:
                info["model"] = info["models"][0]
            if self.model and info["models"] and self.model not in info["models"]:
                info["warning"] = f"model '{self.model}' not listed by the server"
        except LLMError as e:
            info["error"] = str(e)
            self._provider = None
        self._health = (time.time(), info)
        return info

    @property
    def available(self) -> bool:
        h = self.health()
        return bool(h["ok"] and h.get("model"))

    def effective_model(self) -> str:
        return self.model or self.health().get("model") or ""

    def capabilities(self, model: str | None = None) -> set:
        model = model or self.effective_model()
        caps = {"completion"}
        try:
            prov = self.detect_provider()
            if prov == "ollama":
                d = self._post(self.root + "/api/show", {"model": model}, timeout=15)
                caps |= set(d.get("capabilities") or [])
            elif prov == "llama.cpp":
                p = self._get(self.root + "/props")
                if (p.get("modalities") or {}).get("vision"):
                    caps.add("vision")
                if "tool" in json.dumps(p.get("chat_template", ""))[:20000].lower():
                    caps.add("tools")
        except LLMError:
            pass
        return caps

    def props(self) -> dict:
        return self._get(self.root + "/props")

    # ---- chat
    def chat(self, messages: list, tools: list | None = None, stream: bool = False, on_delta=None,
             json_schema: dict | None = None, stop_event=None, temperature: float | None = None,
             max_tokens: int | None = None, model: str | None = None) -> ChatResult:
        model = model or self.effective_model()
        if not model:
            raise LLMError("no local model configured/available (start Ollama or llama-server, or set llm.model)")
        if self.gemini:
            return self._gemini_chat(messages, tools, model, temperature, max_tokens, json_schema, on_delta)
        if self.direct_url:
            stream = False                                   # the site answers in one JSON reply
        native = bool(tools) and self.native_tools and model not in self._no_tools
        msgs = messages if (native or not tools) else to_text_mode(messages, tools)
        payload = {"model": model, "messages": msgs, "stream": bool(stream),
                   "temperature": self.temperature if temperature is None else temperature,
                   "max_tokens": max_tokens or self.level_max_tokens or self.max_tokens}
        if native:
            payload["tools"], payload["tool_choice"] = tools, "auto"
        if json_schema:
            payload["response_format"] = {"type": "json_schema",
                                          "json_schema": {"name": "output", "schema": json_schema, "strict": True}}
        try:
            res = self._send_with_effort(payload, model, stream, on_delta, stop_event)
        except LLMError as e:
            msg = str(e).lower()
            if native and ("tool" in msg or "function" in msg) and ("support" in msg or "400" in msg or "500" in msg):
                self._no_tools.add(model)          # model/server lacks native tools -> text protocol
                return self.chat(messages, tools, stream, on_delta, json_schema, stop_event, temperature, max_tokens, model)
            raise
        res.model = model
        content, think = split_think(res.content)
        res.content, res.reasoning = content, (res.reasoning + "\n" + think).strip()
        if tools and not res.tool_calls:
            names = [t.get("function", t).get("name") for t in tools]
            calls, rest = parse_text_tool_calls(res.content, names)
            if calls:
                res.tool_calls, res.content, res.parsed_from_text = calls, rest, True
        return res

    def _send_with_effort(self, payload, model, stream, on_delta, stop_event) -> ChatResult:
        """Send with the level's thinking effort; a provider that refuses the option is asked again without it."""
        if not self.direct_url and is_loopback(self.v1) and self.detect_provider() == "llama.cpp":
            # a model on this computer's own processor answers straight away at every level: measured on real
            # Windows and Linux machines, a small open model asked to think first ran for minutes (24k characters
            # of hidden reasoning) and gave no answer; without it, it answered in 1-3 seconds
            body = dict(payload, chat_template_kwargs={"enable_thinking": False})
            res = self._stream(body, on_delta, stop_event) if stream else self._once(body)
            res.effort = "none"
            return res
        refused, last = [], None
        for effort in self._efforts(model):
            body = dict(payload)
            if effort:
                body["reasoning_effort"] = effort
            try:
                res = self._stream(body, on_delta, stop_event) if stream else self._once(body)
            except LLMError as e:
                if effort and self._refused_option(e):
                    refused.append(effort)
                    last = e
                    continue
                raise
            self._no_effort.update((model, r) for r in refused)
            res.effort = effort
            return res
        raise last or LLMError("no answer")

    def _gemini_chat(self, messages, tools, model, temperature, max_tokens, json_schema, on_delta) -> ChatResult:
        from .levels import gemini_level
        url = lambda m: f"{self.v1}/models/{urllib.parse.quote(m, safe='-._')}:generateContent"  # noqa: E731

        def build(effort: str) -> dict:
            return gemini_native.to_request(messages, tools if self.native_tools else None,
                                            self.temperature if temperature is None else temperature,
                                            max_tokens or self.level_max_tokens or self.max_tokens, json_schema,
                                            gemini_level(effort) if effort else "")

        def send(m: str):
            refused, last = [], None
            for effort in self._efforts(m):
                try:
                    d = self._post(url(m), build(effort))
                except LLMError as e:
                    if effort and self._refused_option(e):
                        refused.append(effort)
                        last = e
                        continue
                    raise
                self._no_effort.update((m, r) for r in refused)
                return d, effort
            raise last or LLMError("no answer")

        try:
            d, effort = send(model)
        except LLMError as e:
            if "HTTP 404" not in str(e):
                raise
            # the model was retired or renamed: take the newest one of the same family and remember it
            names = gemini_native.model_names(self._get(self.v1 + "/models?pageSize=1000"))
            picked = gemini_native.pick_model(gemini_native.family_of(model), names)
            if not picked or picked == model:
                raise
            model = self.model = picked
            d, effort = send(model)
        out = gemini_native.from_response(d)
        calls = [ToolCall(c["id"], c["name"], c["arguments"], json.dumps(c["arguments"], ensure_ascii=False))
                 for c in out["tool_calls"]]
        if on_delta and out["content"]:
            on_delta(out["content"])
        res = ChatResult(out["content"], calls, out["finish_reason"], out["usage"], "")
        res.model, res.effort = model, effort
        return res

    def _once(self, payload) -> ChatResult:
        d = self._post(self.direct_url or (self.v1 + "/chat/completions"), payload)
        if "error" in d:
            raise LLMError(str(d["error"]))
        ch = (d.get("choices") or [{}])[0]
        msg = ch.get("message") or {}
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw = fn.get("arguments")
            calls.append(ToolCall(tc.get("id") or "call_" + uuid.uuid4().hex[:8], fn.get("name", ""),
                                  _coerce_args(raw), raw if isinstance(raw, str) else json.dumps(raw or {})))
        res = ChatResult(content, calls, ch.get("finish_reason") or "", d.get("usage") or {},
                         msg.get("reasoning_content") or msg.get("reasoning") or "")
        res.backup = d.get("backup") is True
        return res

    def _stream(self, payload, on_delta, stop_event) -> ChatResult:
        resp = self._post(self.v1 + "/chat/completions", payload, stream=True)
        parts, reasoning, acc, finish, usage = [], [], {}, "", {}
        try:
            for raw in resp:
                if stop_event is not None and stop_event.is_set():
                    finish = "stopped"
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                if "error" in chunk:
                    raise LLMError(str(chunk["error"]))
                usage = chunk.get("usage") or usage
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    if delta.get("content"):
                        parts.append(delta["content"])
                        if on_delta:
                            on_delta(delta["content"])
                    r = delta.get("reasoning_content") or delta.get("reasoning")
                    if r:
                        reasoning.append(r)
                    for tc in delta.get("tool_calls") or []:
                        slot = acc.setdefault(tc.get("index", len(acc)), {"id": "", "name": "", "args": ""})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments") is not None:
                            a = fn["arguments"]
                            slot["args"] += a if isinstance(a, str) else json.dumps(a)
                    finish = ch.get("finish_reason") or finish
        finally:
            resp.close()
        calls = [ToolCall(s["id"] or "call_" + uuid.uuid4().hex[:8], s["name"], _coerce_args(s["args"]), s["args"])
                 for _, s in sorted(acc.items()) if s["name"]]
        return ChatResult("".join(parts), calls, finish, usage, "".join(reasoning))

    # ---- embeddings / model download
    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        model = model or self.effective_model()
        if self.detect_provider() == "ollama":
            return self._post(self.root + "/api/embed", {"model": model, "input": texts}).get("embeddings", [])
        d = self._post(self.v1 + "/embeddings", {"model": model, "input": texts})
        return [x.get("embedding", []) for x in d.get("data", [])]

    def pull(self, model: str, on_progress=None, task_id: str = "") -> dict:
        """Download a model through Ollama (network: blocked offline, needs approval)."""
        if self._app is None:
            raise LLMError("model download needs approval: call attach(app) first")
        if True:
            if self._app.offline:
                raise LLMError("offline mode: model download disabled")
            from ..core.risk import Assessment
            self._app.guard("llm_pull", Assessment({"download"}, [f"download model {model} via Ollama"]),
                            f"download model {model}", {"model": model}, task_id)
        if self.detect_provider() != "ollama":
            raise LLMError("model download is only supported through Ollama")
        resp = self._post(self.root + "/api/pull", {"model": model, "stream": True}, stream=True)
        last = {}
        with resp:
            for raw in resp:
                try:
                    last = json.loads(raw)
                except ValueError:
                    continue
                if "error" in last:
                    raise LLMError(last["error"])
                if on_progress:
                    on_progress(last.get("status", ""), last.get("completed"), last.get("total"))
        self._health = (0.0, None)
        return {"ok": last.get("status") == "success", "status": last.get("status", "")}
