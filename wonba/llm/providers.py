"""Model Provider Manager: the user picks the models; WONBA never calls a provider the user did not choose.

- Any OpenAI-compatible endpoint: Ollama, llama.cpp, LM Studio, OnDevice LLM (iPad), OpenAI, DeepSeek, Gemini, custom.
- API keys are NEVER stored in code or config.json: read from an environment variable or from a local
  secrets file (data_dir/secrets.json, owner-only permissions).
- Routing per role (chat, code, vision, plan). Fallback only through the list the user wrote; a paid provider is
  never used as an automatic fallback unless the user put it in that list.
- Usage metering per provider and day; optional daily token limit per provider.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .client import LLMClient, LLMError

PRESETS = {
    "ollama":       {"base_url": "http://127.0.0.1:11434/v1", "local": True},
    "llamacpp":     {"base_url": "http://127.0.0.1:8080/v1", "local": True},
    "lmstudio":     {"base_url": "http://127.0.0.1:1234/v1", "local": True},
    # built-in model: llama-server started by WONBA itself from files in <data_dir>/models (port chosen at start)
    "embedded":     {"base_url": "http://127.0.0.1:0/v1", "local": True},
    "ondevice-ios": {"base_url": "http://127.0.0.1:11434/v1", "local": True, "key_env": "WONBA_ONDEVICE_KEY"},
    "openai":       {"base_url": "https://api.openai.com/v1", "local": False, "key_env": "OPENAI_API_KEY"},
    "deepseek":     {"base_url": "https://api.deepseek.com/v1", "local": False, "key_env": "DEEPSEEK_API_KEY"},
    # Google's native API: takes AI Studio "AQ." auth keys and older "AIza" keys (x-goog-api-key)
    "gemini":       {"base_url": "https://generativelanguage.googleapis.com/v1beta", "local": False,
                     "key_env": "GEMINI_API_KEY"},
    # one key for many open models (Kimi, DeepSeek, Qwen, GLM, ...): OpenAI-compatible
    "orcarouter":   {"base_url": "https://api.orcarouter.ai/v1", "local": False, "key_env": "ORCAROUTER_API_KEY"},
    # the five levels of a WONBA server (https://wonba-api.<account>.workers.dev/api/chat): the server holds the keys
    "wonba-cloud":  {"base_url": "", "local": False},
    "qwen":         {"base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "local": False, "key_env": "DASHSCOPE_API_KEY"},
    "kimi":         {"base_url": "https://api.moonshot.ai/v1", "local": False, "key_env": "MOONSHOT_API_KEY"},
    "glm":          {"base_url": "https://api.z.ai/api/paas/v4", "local": False, "key_env": "ZAI_API_KEY"},
    "minimax":      {"base_url": "https://api.minimax.io/v1", "local": False, "key_env": "MINIMAX_API_KEY"},
    "doubao":       {"base_url": "https://ark.cn-beijing.volces.com/api/v3", "local": False, "key_env": "ARK_API_KEY"},
    "siliconflow":  {"base_url": "https://api.siliconflow.com/v1", "local": False, "key_env": "SILICONFLOW_API_KEY"},
    "yi":           {"base_url": "https://api.lingyiwanwu.com/v1", "local": False, "key_env": "YI_API_KEY"},
    "baichuan":     {"base_url": "https://api.baichuan-ai.com/v1", "local": False, "key_env": "BAICHUAN_API_KEY"},
    "stepfun":      {"base_url": "https://api.stepfun.com/v1", "local": False, "key_env": "STEPFUN_API_KEY"},
    "openrouter":   {"base_url": "https://openrouter.ai/api/v1", "local": False, "key_env": "OPENROUTER_API_KEY"},
    "nvidia":       {"base_url": "https://integrate.api.nvidia.com/v1", "local": False, "key_env": "NVIDIA_API_KEY"},
    "groq":         {"base_url": "https://api.groq.com/openai/v1", "local": False, "key_env": "GROQ_API_KEY"},
    "cerebras":     {"base_url": "https://api.cerebras.ai/v1", "local": False, "key_env": "CEREBRAS_API_KEY"},
    "huggingface":  {"base_url": "https://router.huggingface.co/v1", "local": False, "key_env": "HF_TOKEN"},
    "github":       {"base_url": "https://models.github.ai/inference", "local": False, "key_env": "GH_MODELS_TOKEN"},
    "mistral":      {"base_url": "https://api.mistral.ai/v1", "local": False, "key_env": "MISTRAL_API_KEY"},
    "sambanova":    {"base_url": "https://api.sambanova.ai/v1", "local": False, "key_env": "SAMBANOVA_API_KEY"},
    "together":     {"base_url": "https://api.together.xyz/v1", "local": False, "key_env": "TOGETHER_API_KEY"},
    "pollinations": {"base_url": "https://text.pollinations.ai/openai", "local": False, "key_env": ""},   # free, no key
    "llm7":         {"base_url": "https://api.llm7.io/v1", "local": False, "key_env": "LLM7_API_KEY"},
    "novita":       {"base_url": "https://api.novita.ai/openai", "local": False, "key_env": "NOVITA_API_KEY"},
    "cohere":       {"base_url": "https://api.cohere.ai/compatibility/v1", "local": False, "key_env": "COHERE_API_KEY"},
    "fireworks":    {"base_url": "https://api.fireworks.ai/inference/v1", "local": False, "key_env": "FIREWORKS_API_KEY"},
    "custom":       {"base_url": "", "local": None},
}
# starting model names (they change often: `wonba models test <id>` lists the provider's real models)
CATALOG = {
    "gemini": ["gemini-flash-latest", "gemini-pro-latest", "gemini-flash-lite-latest"],
    "orcarouter": ["kimi/kimi-k3.1-pro", "deepseek/deepseek-chat", "kimi/kimi-k3"],
    "wonba-cloud": ["wonba-max", "wonba-strong", "wonba-medium", "wonba-light", "wonba-fast"],
    "deepseek": ["deepseek-chat", "deepseek-reasoner"],
    "qwen": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen3-coder-plus", "qwen-vl-max"],
    "kimi": ["kimi-k2-turbo-preview", "kimi-k2-0905-preview", "moonshot-v1-128k"],
    "glm": ["glm-4.6", "glm-4.5", "glm-4.5-air"], "minimax": ["MiniMax-M2"],
    "siliconflow": ["deepseek-ai/DeepSeek-V3", "deepseek-ai/DeepSeek-R1", "Qwen/Qwen2.5-72B-Instruct"],
    "ollama": ["qwen3:8b", "qwen2.5-coder:7b", "deepseek-r1:7b", "glm4:9b"],
}
ROLES = ("chat", "code", "vision", "plan")
ID_RX = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
USAGE_SQL = """CREATE TABLE IF NOT EXISTS provider_usage(day TEXT, provider TEXT, calls INTEGER DEFAULT 0,
    prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0, PRIMARY KEY(day, provider))"""


def _is_local(url: str) -> bool:
    return bool(re.match(r"^https?://(127\.0\.0\.1|localhost|\[::1\]|192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)", url or ""))


class MeteredClient:
    """Proxy around LLMClient: enforces the provider's daily limit and records real usage."""

    _LAZY = ("chat", "health", "list_models", "embed", "detect_provider", "capabilities", "props")

    def __init__(self, manager, pid: str, client: LLMClient, pre=None):
        self._m, self._pid, self._c, self._pre = manager, pid, client, pre

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if self._pre is None:
            return attr
        if name in self._LAZY and callable(attr):
            def lazy(*a, **kw):
                self._pre()
                return attr(*a, **kw)
            return lazy
        if name in ("available", "effective_model"):          # properties/methods that probe the server
            try:
                self._pre()
            except LLMError:
                return False if name == "available" else (lambda: "")
            return getattr(self._c, name)
        return attr

    @property
    def provider_id(self):
        return self._pid

    def chat(self, *a, **kw):
        self._m.check_limit(self._pid)
        if self._pre is not None:
            self._pre()
        res = self._c.chat(*a, **kw)
        u = getattr(res, "usage", None) or {}
        self._m.record_usage(self._pid, int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
        return res


class ProviderManager:
    def __init__(self, app):
        self.app = app
        self.s = app.settings
        app.db.execute(USAGE_SQL)
        self.secrets_path = Path(app.data_dir) / "secrets.json"
        if not self.s.get("providers.items"):
            # migrate the single legacy endpoint (local by default) into the registry
            base = self.s.get("llm.base_url", PRESETS["ollama"]["base_url"])
            self.s.set("providers", {"items": {"local": {
                "kind": "ollama" if ":11434" in base else "custom", "base_url": base,
                "model": self.s.get("llm.model", ""), "key_env": "", "paid": not _is_local(base),
                "daily_token_limit": 0, "enabled": True}}, "default": "local", "routes": {}, "fallback": []})
        self._embedded = None
        try:
            self.register_embedded()
        except Exception:                                     # the built-in model must never break startup
            pass

    # ---------------------------------------------------------------- built-in model (النموذج المدمج)
    @property
    def embedded(self):
        if self._embedded is None:
            from .embedded import EmbeddedModels
            from ..core.risk import Assessment
            app = self.app

            def guard(cats, summary, details, task_id=""):
                app.guard("embedded_model", Assessment(set(cats), [summary]), summary, details, task_id)
            self._embedded = EmbeddedModels(app.data_dir, guard=guard, offline=lambda: app.offline, audit=app.audit,
                                            on_change=self.register_embedded)
        return self._embedded

    def register_embedded(self) -> bool:
        """Register provider 'embedded' (مدمج) once models + runtime exist; default when nothing else was chosen."""
        emb = self.embedded
        cfg = self._cfg()
        if not emb.ready() or "embedded" in cfg["items"]:
            return False
        cfg["items"]["embedded"] = {"kind": "embedded", "base_url": emb.base_url(), "model": "", "key_env": "",
                                    "label": "مدمج", "paid": False, "daily_token_limit": 0, "enabled": True}
        cur = cfg.get("default")
        legacy = cfg["items"].get(cur) or {}
        untouched = cur == "local" and not legacy.get("model") and not (cfg.get("routes") or {})
        if not cur or cur not in cfg["items"] or untouched:
            cfg["default"] = "embedded"
        self._save(cfg)
        self.app.audit.record("provider_added", provider="embedded", kind="embedded", default=cfg["default"] == "embedded")
        if cfg["default"] == "embedded" and getattr(self.app, "llm", None) is not None:
            try:
                self.app.llm = self.client("chat")
            except Exception:
                pass
        return True

    def close(self):
        if self._embedded is not None:
            self._embedded.close()

    # ---------------------------------------------------------------- registry
    def _cfg(self) -> dict:
        return self.s.get("providers") or {"items": {}, "default": "", "routes": {}, "fallback": []}

    def _save(self, cfg: dict):
        self.s.set("providers", cfg)
        self.app.events.emit("providers_changed")

    def list(self) -> list[dict]:
        cfg, out = self._cfg(), []
        for pid, p in cfg["items"].items():
            out.append({"id": pid, **p, "default": pid == cfg.get("default"),
                        "roles": [r for r, v in (cfg.get("routes") or {}).items() if v == pid],
                        "key_set": bool(self._key(pid, p)), "usage_today": self.usage(pid)})
        return out

    def add(self, pid: str, kind: str = "custom", base_url: str = "", model: str = "", key_env: str = "",
            paid: bool | None = None, daily_token_limit: int = 0, tier: str = "", key_from: str = "") -> dict:
        if not ID_RX.match(pid or ""):
            return {"ok": False, "error": "id: lowercase letters, digits, - and _"}
        if kind not in PRESETS:
            return {"ok": False, "error": f"kind must be one of {sorted(PRESETS)}"}
        pre = PRESETS[kind]
        base = (base_url or pre.get("base_url") or "").rstrip("/")
        if not re.match(r"^https?://", base):
            return {"ok": False, "error": "base_url must start with http:// or https://"}
        if re.search(r"(sk-|AIza|ghp_)[A-Za-z0-9]", key_env or ""):
            return {"ok": False, "error": "key_env is the NAME of an environment variable, never the key itself"}
        local = _is_local(base) if pre.get("local") is None else pre["local"]
        cfg = self._cfg()
        cfg["items"][pid] = {"kind": kind, "base_url": base, "model": model, "key_env": key_env or pre.get("key_env", ""),
                             "paid": (not local) if paid is None else bool(paid),
                             "daily_token_limit": int(daily_token_limit or 0), "enabled": True}
        from .levels import LEVELS, normalize
        if normalize(tier) in LEVELS:
            cfg["items"][pid]["tier"] = normalize(tier)
        if key_from:
            if key_from not in cfg["items"]:
                return {"ok": False, "error": f"key_from: no provider '{key_from}'"}
            cfg["items"][pid]["key_from"] = key_from
        if not cfg.get("default"):
            cfg["default"] = pid
        self._save(cfg)
        self.app.audit.record("provider_added", provider=pid, kind=kind, base_url=base, model=model)
        return {"ok": True, "id": pid, **cfg["items"][pid]}

    def update(self, pid: str, **fields) -> dict:
        cfg = self._cfg()
        if pid not in cfg["items"]:
            return {"ok": False, "error": "unknown provider"}
        for k in ("model", "base_url", "key_env", "paid", "daily_token_limit", "enabled"):
            if k in fields and fields[k] is not None:
                cfg["items"][pid][k] = fields[k]
        if fields.get("tier") is not None:
            from .levels import LEVELS, normalize
            if normalize(fields["tier"]) not in LEVELS:
                return {"ok": False, "error": f"tier must be one of {LEVELS}"}
            cfg["items"][pid]["tier"] = normalize(fields["tier"])
        self._save(cfg)
        return {"ok": True, "id": pid, **cfg["items"][pid]}

    def remove(self, pid: str) -> dict:
        cfg = self._cfg()
        if pid not in cfg["items"]:
            return {"ok": False, "error": "unknown provider"}
        cfg["items"].pop(pid)
        if not any(v.get("key_from") == pid for v in cfg["items"].values()):      # its stored key goes too (nobody shares it)
            sec = self._secrets()
            if pid in sec:
                sec.pop(pid)
                self.secrets_path.write_text(json.dumps(sec), encoding="utf-8")
        cfg["routes"] = {r: v for r, v in (cfg.get("routes") or {}).items() if v != pid}
        cfg["fallback"] = [f for f in cfg.get("fallback", []) if f != pid]
        if cfg.get("default") == pid:
            cfg["default"] = next(iter(cfg["items"]), "")
        self._save(cfg)
        self._forget_key(pid)
        return {"ok": True}

    def set_default(self, pid: str) -> dict:
        cfg = self._cfg()
        if pid not in cfg["items"]:
            return {"ok": False, "error": "unknown provider"}
        cfg["default"] = pid
        self._save(cfg)
        self.app.audit.record("provider_default", provider=pid)
        return {"ok": True, "default": pid}

    def set_route(self, role: str, pid: str) -> dict:
        if role not in ROLES:
            return {"ok": False, "error": f"role must be one of {ROLES}"}
        cfg = self._cfg()
        if pid and pid not in cfg["items"]:
            return {"ok": False, "error": "unknown provider"}
        cfg.setdefault("routes", {})[role] = pid
        self._save(cfg)
        return {"ok": True, "routes": cfg["routes"]}

    def set_fallback(self, ids: list) -> dict:
        cfg = self._cfg()
        bad = [i for i in ids if i not in cfg["items"]]
        if bad:
            return {"ok": False, "error": f"unknown providers: {bad}"}
        cfg["fallback"] = list(ids)
        self._save(cfg)
        return {"ok": True, "fallback": ids}

    # ---------------------------------------------------------------- secrets (never in config or code)
    def _secrets(self) -> dict:
        try:
            return json.loads(self.secrets_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def set_key(self, pid: str, key: str) -> dict:
        if pid not in self._cfg()["items"]:
            return {"ok": False, "error": "unknown provider"}
        sec = self._secrets()
        sec[pid] = key
        tmp = self.secrets_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sec), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, self.secrets_path)
        self.app.audit.record("provider_key_set", provider=pid)          # value is never logged
        return {"ok": True, "stored": "local secrets file (not config, not code)"}

    def _forget_key(self, pid):
        sec = self._secrets()
        if sec.pop(pid, None) is not None:
            self.secrets_path.write_text(json.dumps(sec), encoding="utf-8")

    def _key(self, pid: str, p: dict) -> str:
        if p.get("key_env") and os.environ.get(p["key_env"]):
            return os.environ[p["key_env"]]
        return self._secrets().get(p.get("key_from") or pid, "")      # key_from: share another provider's key

    # ---------------------------------------------------------------- clients, routing, metering
    def _build(self, pid: str, level: str = "") -> MeteredClient:
        p = self._cfg()["items"][pid]
        g = lambda k, d=None: self.s.get("llm." + k, d)  # noqa: E731
        if p.get("kind") == "embedded":
            emb = self.embedded
            c = LLMClient(emb.base_url(emb.tier_for_level(level)), p.get("model", ""), "", g("timeout", 600), g("temperature", 0.2),
                          g("max_tokens", 1200), g("native_tools", True))

            def pre():                                        # lazy start on first use, restart if it died
                try:
                    url = emb.ensure_running(emb.tier_for_level(level))
                except Exception as e:  # noqa: BLE001
                    raise LLMError(str(e)) from e
                if c.v1 != url.rstrip("/"):
                    c.configure(base_url=url)
                    c.v1 = url.rstrip("/")
            if hasattr(c, "attach"):
                c.attach(self.app)
            return MeteredClient(self, pid, c, pre)
        c = LLMClient(p["base_url"], p.get("model", ""), self._key(pid, p), g("timeout", 600),
                      g("temperature", 0.2), g("max_tokens", 1200), g("native_tools", True))
        c.v1 = p["base_url"].rstrip("/")            # exact API base (not always /v1)
        if p.get("kind") == "gemini" or c.gemini:   # Google's native API, also for older saved .../openai URLs
            from .gemini_native import native_base
            c.gemini = True
            c.root = c.v1 = native_base(p["base_url"])
        if hasattr(c, "attach"):
            c.attach(self.app)
        return MeteredClient(self, pid, c)

    def level_map(self) -> dict:
        """level -> provider ids (enabled, default first) for the levels the user's providers cover."""
        from .levels import LEVELS
        cfg = self._cfg()
        out: dict = {}
        order = [cfg.get("default")] + [x for x in cfg["items"] if x != cfg.get("default")]
        for pid in order:
            it = cfg["items"].get(pid or "")
            if it and it.get("enabled", True) and it.get("tier") in LEVELS:
                out.setdefault(it["tier"], []).append(pid)
        return out

    def levels(self) -> list:
        """The five levels for a picker: which are served, and by which nearby level when one is missing."""
        from .levels import menu, nearest
        have = self.level_map()
        if not have and self._cfg()["items"].get("embedded", {}).get("enabled", False):
            return [{**m, "available": True, "served_by": "local"} for m in menu()]
        return [{**m, "available": m["id"] in have, "served_by": nearest(m["id"], have) or ""} for m in menu()]

    def client_for_level(self, level: str):
        """A client for one of the five levels: the provider of that level (or the nearest one the user has),
        with the level's thinking effort and answer length. None when no provider has a level."""
        from .levels import nearest, normalize
        have = self.level_map()
        got = nearest(normalize(level) or "medium", have)
        if got is None:
            items = self._cfg()["items"]
            if not items.get("embedded", {}).get("enabled", True) or "embedded" not in items:
                return None
            cl = self._build("embedded", normalize(level) or "medium")   # the level picks the local model, its thinking and length
            cl.set_level(normalize(level) or "medium")
            return cl
        cl = self._build(have[got][0])
        cl.set_level(normalize(level) or got)
        return cl

    def client(self, role: str = "chat", check_health: bool = False, level: str = ""):
        """The provider the user chose for `role` (else default). Fallback only along the user's list."""
        if level:
            cl = self.client_for_level(level)
            if cl is not None:
                return cl
        cfg = self._cfg()
        first = (cfg.get("routes") or {}).get(role) or cfg.get("default")
        chain = [first] + [f for f in cfg.get("fallback", []) if f != first]
        chain = [c for c in chain if c in cfg["items"] and cfg["items"][c].get("enabled", True)]
        if not chain:
            return None
        if not check_health:
            return self._build(chain[0])
        for i, pid in enumerate(chain):
            cl = self._build(pid)
            try:
                ok = cl.health(refresh=True).get("ok")
            except Exception:
                ok = False
            if ok:
                if i:
                    self.app.events.emit("model_fallback", role=role, wanted=chain[0], used=pid)
                    self.app.audit.record("model_fallback", role=role, wanted=chain[0], used=pid)
                return cl
        return self._build(chain[0])            # unhealthy: caller reports it; no silent switch

    def test(self, pid: str) -> dict:
        if pid not in self._cfg()["items"]:
            return {"ok": False, "error": "unknown provider"}
        cl = self._build(pid)
        try:
            h = cl.health(refresh=True)
            models = cl.list_models() if h.get("ok") else []
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return {"ok": bool(h.get("ok")), "health": h, "models": models[:50]}

    def ping(self, pid: str) -> dict:
        """One real, tiny chat through the provider: the only proof that a key and model work."""
        if pid not in self._cfg()["items"]:
            return {"ok": False, "error": "unknown provider"}
        t0 = time.time()
        try:
            r = self._build(pid).chat([{"role": "user", "content": "ردّ بكلمة واحدة فقط: تم"}], max_tokens=256)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}", "ms": int((time.time() - t0) * 1000)}
        return {"ok": True, "model": r.model, "reply": (r.content or "").strip()[:80], "ms": int((time.time() - t0) * 1000)}

    # ---------------------------------------------------------------- the WONBA server (the website's API)
    def cloud_status(self) -> dict:
        items = self._cfg()["items"]
        return {"server": self.s.get("cloud.server", "") or "",
                "connected": any(p.get("kind") == "wonba-cloud" and p.get("enabled", True) for p in items.values()),
                "account": self.s.get("cloud.account", "") or "", "unlimited": bool(self.s.get("cloud.unlimited", False))}

    def cloud_login(self, email: str, password: str) -> dict:
        """Sign this app in to the user's WONBA account, so the app uses that account's daily balance (the owner's
        account has none). The password goes only to the WONBA server, once; only the sign-in token is kept here."""
        from .client import LLMError, http_json
        from .levels import LEVELS
        email = (email or "").strip()
        if not email or not password:
            return {"ok": False, "error": "اكتب الإيميل وكلمة المرور"}
        if not self.cloud_status()["connected"]:
            r = self.connect_cloud()
            if not r.get("ok"):
                return r
        root = (self.s.get("cloud.server", "") or "").rstrip("/")
        try:
            d = http_json("POST", root + "/api/auth/login", {"email": email, "password": password}, timeout=20)
        except LLMError as e:
            msg = str(e)
            if " 401 " in msg or "HTTP 401" in msg:
                return {"ok": False, "error": "الإيميل أو كلمة المرور غير صحيحة"}
            return {"ok": False, "error": f"تعذّر تسجيل الدخول: {msg[:200]}"}
        token = str((d or {}).get("token") or "")
        if not token:
            return {"ok": False, "error": "الخادم لم يرسل رمز الدخول"}
        for lid in LEVELS:
            if f"wonba-{lid}" in self._cfg()["items"]:
                self.set_key(f"wonba-{lid}", token)
        me = {}
        try:
            me = http_json("GET", root + "/api/auth/me", headers={"authorization": f"Bearer {token}"}, timeout=15) or {}
        except LLMError:
            pass
        account = str((d or {}).get("email") or email)
        self.s.set("cloud.account", account)
        self.s.set("cloud.unlimited", bool(me.get("unlimited")))
        self.app.audit.record("cloud_login", account=account)
        try:
            self.app.llm = self.client("chat")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "account": account, "unlimited": bool(me.get("unlimited")), "usage": me.get("usage")}

    def cloud_logout(self) -> dict:
        from .levels import LEVELS
        for lid in LEVELS:
            if f"wonba-{lid}" in self._cfg()["items"]:
                self.set_key(f"wonba-{lid}", "")
        self.s.set("cloud.account", "")
        self.s.set("cloud.unlimited", False)
        self.app.audit.record("cloud_logout")
        try:
            self.app.llm = self.client("chat")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True}

    def discover_cloud(self, timeout: float = 6) -> str:
        """The server's address, published by its deploy (site/server.json). '' when offline or not deployed yet."""
        from .client import http_json
        if getattr(self.app, "offline", False):
            return ""
        for u in self.s.get("cloud.discovery", []) or []:
            try:
                d = http_json("GET", u, timeout=timeout)
            except Exception:  # noqa: BLE001
                continue
            api = str((d or {}).get("api") or "").strip().rstrip("/")
            # https in the real world; plain http only on this machine (a local test or development server)
            if re.match(r"^(https://[A-Za-z0-9.-]+(:\d+)?|http://(127\.0\.0\.1|localhost)(:\d+)?)(/[\w./-]*)?$", api):
                return api
        return ""

    def connect_cloud(self, url: str = "") -> dict:
        """Use the WONBA server like the website does: its five levels become providers (no key on this device)."""
        from .client import LLMError, http_json
        from .levels import LEVELS
        root = (url or self.s.get("cloud.server", "") or self.discover_cloud()).strip().rstrip("/")
        root = root[: -len("/api/chat")] if root.endswith("/api/chat") else root
        if not re.match(r"^https?://", root):
            return {"ok": False, "error": "خادم WONBA غير متاح بعد"}
        try:
            h = http_json("GET", root + "/health", timeout=8)
            lv = http_json("GET", root + "/api/levels", timeout=8)
        except LLMError as e:
            return {"ok": False, "error": f"تعذّر الوصول لخادم WONBA: {e}"}
        if not (isinstance(h, dict) and h.get("ok")):
            return {"ok": False, "error": "خادم WONBA لم يرد بشكل صحيح"}
        for lid in LEVELS:
            r = self.add(f"wonba-{lid}", "wonba-cloud", base_url=root + "/api/chat", model=f"wonba-{lid}", tier=lid, paid=False)
            if not r.get("ok"):
                return r
        self.set_default("wonba-medium")
        self.s.set("cloud.server", root)
        self.app.audit.record("cloud_connected", server=root)
        try:
            self.app.llm = self.client("chat")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "server": root,
                "available": [x.get("id") for x in (lv or {}).get("levels", []) if x.get("available")]}

    def connect(self, orcarouter_key: str = "", google_key: str = "") -> dict:
        """Link the owner's keys to the five levels in one step (keys go to the local secrets file only)."""
        linked = []
        if orcarouter_key:
            self.add("orca-strong", "orcarouter", model="kimi/kimi-k3.1-pro", tier="strong")
            self.set_key("orca-strong", orcarouter_key)
            self.add("orca-max", "orcarouter", model="kimi/kimi-k3.1-pro", tier="max", key_from="orca-strong")
            self.add("orca-backup", "orcarouter", model="deepseek/deepseek-chat", tier="strong", key_from="orca-strong")
            linked += ["orca-max", "orca-strong", "orca-backup"]
        if google_key:
            self.add("google-medium", "gemini", model="gemini-flash-latest", tier="medium")
            self.set_key("google-medium", google_key)
            self.add("google-light", "gemini", model="gemini-flash-lite-latest", tier="light", key_from="google-medium")
            self.add("google-fast", "gemini", model="gemini-flash-lite-latest", tier="fast", key_from="google-medium")
            linked += ["google-medium", "google-light", "google-fast"]
        if "orca-strong" in linked:
            self.set_default("orca-strong")
            self.set_fallback(["orca-backup", *[x for x in ("google-medium", "google-light") if x in linked]])
        elif "google-medium" in linked:
            self.set_default("google-medium")
        return {"ok": bool(linked), "linked": linked}

    def connect_free(self) -> dict:
        """The free provider that needs no key (Pollinations): linked to every level only after a real chat answers.
        The person chose it on purpose: their prompts go to that service."""
        pid = "pollinations"
        if pid in self._cfg()["items"]:
            self.remove(pid)
        r = self.add(pid, "pollinations", model="openai-fast", paid=False)
        if not r.get("ok"):
            return r
        p = self.ping(pid)
        if not p.get("ok"):
            self.remove(pid)
            return {"ok": False, "error": str(p.get("error", ""))[:300]}
        for lv in ("max", "strong", "medium", "light", "fast"):
            self.add(f"pollinations-{lv}", "pollinations", model="openai-fast", tier=lv, paid=False)
        self.remove(pid)
        self.set_default("pollinations-medium")
        return {"ok": True, "linked": [f"pollinations-{lv}" for lv in ("max", "strong", "medium", "light", "fast")],
                "model": "openai-fast", "note": "free service without a key: your prompts go to it"}

    def connect_key(self, key: str, provider: str = "") -> dict:
        """Any provider's key: tested with real chats, and only the models that answered are linked."""
        from .keyring import connect_key
        return connect_key(self, key, provider)

    def usage(self, pid: str, day: str | None = None) -> dict:
        day = day or time.strftime("%Y-%m-%d")
        r = self.app.db.one("SELECT calls, prompt_tokens, completion_tokens FROM provider_usage WHERE day=? AND provider=?",
                            (day, pid))
        return r or {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}

    def record_usage(self, pid: str, prompt: int, completion: int):
        day = time.strftime("%Y-%m-%d")
        self.app.db.execute("INSERT INTO provider_usage(day, provider, calls, prompt_tokens, completion_tokens) "
                            "VALUES(?,?,1,?,?) ON CONFLICT(day, provider) DO UPDATE SET calls=calls+1, "
                            "prompt_tokens=prompt_tokens+excluded.prompt_tokens, "
                            "completion_tokens=completion_tokens+excluded.completion_tokens",
                            (day, pid, prompt, completion))

    def check_limit(self, pid: str):
        p = self._cfg()["items"].get(pid, {})
        lim = int(p.get("daily_token_limit") or 0)
        if lim:
            u = self.usage(pid)
            if u["prompt_tokens"] + u["completion_tokens"] >= lim:
                raise LLMError(f"daily token limit reached for provider '{pid}' ({lim}); change it in settings")
        if self.app.offline and not _is_local(p.get("base_url", "")):
            raise LLMError(f"offline mode: provider '{pid}' is not local")


# ---------------------------------------------------------------- one-step local model setup (on the user's PC)
def recommended_models(ram_gb: float) -> dict:
    """Open-weight models served by Ollama, chosen by the computer's memory."""
    if ram_gb < 8:
        return {"chat": "qwen2.5:3b", "code": "qwen2.5-coder:3b"}
    if ram_gb < 16:
        return {"chat": "qwen2.5:7b", "code": "qwen2.5-coder:7b", "vision": "qwen2.5vl:7b"}
    return {"chat": "qwen2.5:14b", "code": "qwen2.5-coder:14b", "vision": "qwen2.5vl:7b"}


def setup_local_models(app, roles=("chat", "code"), task_id: str = "", on_progress=None) -> dict:
    """Install Ollama if missing (approval), download the recommended models (approval), make them the defaults."""
    import shutil
    from ..core.risk import Assessment
    steps = []
    try:
        import psutil
        ram = psutil.virtual_memory().total / 2**30
    except Exception:
        ram = 8.0
    rec = recommended_models(ram)
    m = app.models
    if "local" not in m._cfg()["items"]:
        m.add("local", "ollama")
    m.update("local", base_url=PRESETS["ollama"]["base_url"])
    probe = m._build("local")
    if not probe.health(refresh=True).get("ok"):
        if not shutil.which("ollama"):
            if app.platform != "windows":
                return {"ok": False, "steps": steps, "error": "Ollama is not installed; install it from ollama.com, then run this again"}
            app.guard("models_setup", Assessment({"install"}, ["installs Ollama (official package via winget)"]),
                      "winget install Ollama.Ollama", {}, task_id)
            r = app.terminal.run("winget install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements",
                                 shell="powershell", preapproved=True, task_id=task_id, title="install Ollama", timeout=1800)
            steps.append({"step": "install ollama", "exit_code": r.get("exit_code")})
            if r.get("exit_code") != 0:
                return {"ok": False, "steps": steps, "error": "Ollama installation failed"}
        app.terminal.run("ollama serve", background=True, preapproved=True, task_id=task_id, title="ollama serve")
        import time
        for _ in range(30):
            if probe.health(refresh=True).get("ok"):
                break
            time.sleep(1)
        else:
            return {"ok": False, "steps": steps, "error": "Ollama did not start"}
    have = {x.get("id") or x.get("name") for x in (probe.list_models() or []) if isinstance(x, dict)}
    for role in roles:
        model = rec.get(role)
        if not model:
            continue
        pid = "local" if role == "chat" else f"local-{role}"
        if model not in have:
            probe.pull(model, on_progress=on_progress, task_id=task_id)       # asks approval (download)
            steps.append({"step": f"download {model}"})
        if pid != "local" and pid not in m._cfg()["items"]:
            m.add(pid, "ollama")
        m.update(pid, model=model)
        m.set_route(role, pid)
    m.set_default("local")
    app.llm = m.client("chat")
    return {"ok": True, "ram_gb": round(ram, 1), "models": rec, "steps": steps, "verify": m.test("local")}
