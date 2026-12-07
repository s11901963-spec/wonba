"""A local model that cannot load: the task continues on the WONBA server's level, once, and says so."""
from types import SimpleNamespace

from wonba.agent.orchestrator import Orchestrator


class Events:
    def __init__(self):
        self.seen = []

    def emit(self, kind, **kw):
        self.seen.append((kind, kw))


class Models:
    def __init__(self, connected):
        self.connected, self.default = connected, "ollama"

    def cloud_status(self):
        return {"connected": self.connected}

    def connect_cloud(self):
        self.connected, self.default = True, "wonba-medium"
        return {"ok": True}

    def set_default(self, pid):
        self.default = pid

    def client(self, role, level=""):
        return SimpleNamespace(level=level or "default", provider=self.default)


def make(connected=False):
    app = SimpleNamespace(models=Models(connected), events=Events(), audit=SimpleNamespace(record=lambda *a, **k: None), llm=None)
    o = Orchestrator.__new__(Orchestrator)
    o.app = app
    return o, app


def test_local_failure_moves_to_the_server_once_and_says_so():
    o, app = make()
    task = {"id": "t1", "goal": "اكتب لي خطة", "level": ""}
    local = SimpleNamespace(v1="http://127.0.0.1:11434/v1")
    cl = o._cloud_instead(local, RuntimeError("HTTP 500 unable to allocate buffer"), task)
    assert cl is not None and cl.level == "medium" and app.models.default == "wonba-medium"
    assert any(k == "model_fallback" and "سيرفر WONBA" in kw["note"] for k, kw in app.events.seen)
    assert o._cloud_instead(local, RuntimeError("again"), task) is None          # only once per task


def test_a_remote_model_error_is_not_hidden():
    o, app = make(connected=True)
    remote = SimpleNamespace(v1="https://wonba-api.example.workers.dev/api/chat")
    assert o._cloud_instead(remote, RuntimeError("HTTP 429"), {"id": "t2", "goal": "x"}) is None
    assert app.events.seen == []
