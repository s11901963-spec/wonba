"""Long-term memory: notes/facts with Arabic-aware full-text search, plus read access to tasks and projects."""
from __future__ import annotations

import json
import re
import time
import unicodedata

from ..agent.tools import Tool

_DIAC = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")      # harakat, Quranic marks, tatweel
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})
_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ف", "ب", "ك", "ل")
_SUFFIXES = ("ات", "ون", "ين", "ها", "هم", "كم", "نا")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    return _DIAC.sub("", t).translate(_AR_MAP).lower()


def stem(word: str) -> str:
    if not re.match(r"^[؀-ۿ]+$", word):
        return word
    for p in _PREFIXES:
        if word.startswith(p) and len(word) - len(p) >= 3:
            word = word[len(p):]
            break
    for s in _SUFFIXES:
        if word.endswith(s) and len(word) - len(s) >= 3:
            word = word[: -len(s)]
            break
    return word


def index_text(text: str) -> str:
    n = normalize(text)
    toks = re.findall(r"\w+", n)
    return n + " " + " ".join(sorted({stem(t) for t in toks}))


class MemoryStore:
    def __init__(self, app):
        self.app, self.db = app, app.db

    # ---- memories
    def remember(self, content: str, kind: str = "note", tags: str = "", project: str = "") -> int:
        now = time.time()
        cur = self.db.execute("INSERT INTO memories(kind,content,norm,tags,project,created,last_used) VALUES(?,?,?,?,?,?,?)",
                              (kind, content, index_text(content), normalize(tags), project, now, now))
        self.app.events.emit("memory_saved", id=cur.lastrowid, kind=kind)
        return cur.lastrowid

    def search(self, query: str, limit: int = 5, kind: str | None = None, project: str | None = None) -> list[dict]:
        toks = [stem(t) for t in re.findall(r"\w+", normalize(query)) if len(t) >= 2]
        if not toks:
            return []
        rows = []
        if self.db.fts:
            q = " OR ".join('"' + t.replace('"', "") + '"*' for t in dict.fromkeys(toks))
            sql = ("SELECT m.*, bm25(memories_fts) AS score FROM memories_fts JOIN memories m ON m.id = memories_fts.rowid "
                   "WHERE memories_fts MATCH ?")
            params = [q]
        else:
            sql = "SELECT m.*, 0 AS score FROM memories m WHERE (" + " OR ".join("m.norm LIKE ?" for _ in toks) + ")"
            params = [f"%{t}%" for t in toks]
        if kind:
            sql += " AND m.kind = ?"
            params.append(kind)
        if project:
            sql += " AND m.project = ?"
            params.append(project)
        sql += " ORDER BY score LIMIT ?"
        params.append(limit)
        rows = self.db.query(sql, params)
        now = time.time()
        for r in rows:
            self.db.execute("UPDATE memories SET last_used=?, use_count=use_count+1 WHERE id=?", (now, r["id"]))
            r.pop("norm", None)
        return rows

    def forget(self, mid: int) -> bool:
        return self.db.execute("DELETE FROM memories WHERE id=?", (mid,)).rowcount > 0

    def recent(self, limit: int = 20) -> list[dict]:
        rows = self.db.query("SELECT id, kind, content, tags, project, created FROM memories ORDER BY created DESC LIMIT ?",
                             (limit,))
        return rows

    # ---- tasks & projects (written by the orchestrator / project manager)
    def list_tasks(self, limit: int = 30, status: str | None = None) -> list[dict]:
        sql = "SELECT id, goal, status, created, updated, verified FROM tasks"
        if status:
            return self.db.query(sql + " WHERE status=? ORDER BY updated DESC LIMIT ?", (status, limit))
        return self.db.query(sql + " ORDER BY updated DESC LIMIT ?", (limit,))

    def load_task(self, task_id: str) -> dict | None:
        r = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if r:
            r["messages"] = json.loads(r["messages"] or "[]")
            r["result"] = json.loads(r["result"] or "{}")
        return r

    def projects(self) -> list[dict]:
        return self.db.query("SELECT name, path, kind, description, status, updated FROM projects ORDER BY updated DESC")

    # ---- tools
    def register_tools(self, reg):
        reg.register(Tool("memory_save", "Save a fact, preference or project note to long-term memory.",
                          {"type": "object", "properties": {"content": {"type": "string"}, "kind": {"type": "string"},
                                                            "tags": {"type": "string"}, "project": {"type": "string"}},
                           "required": ["content"]},
                          lambda a, c: {"ok": True, "id": self.remember(a["content"], a.get("kind", "note"),
                                                                       a.get("tags", ""), a.get("project", ""))},
                          categories=("write",), group="memory", summary=lambda a: "remember: " + a.get("content", "")[:80]))
        reg.register(Tool("memory_search", "Search long-term memory (Arabic/English).",
                          {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                           "required": ["query"]},
                          lambda a, c: {"results": [{k: r[k] for k in ("id", "kind", "content", "tags", "project")}
                                                    for r in self.search(a["query"], int(a.get("limit", 5)))]},
                          categories=("read",), group="memory", summary=lambda a: "recall: " + a.get("query", "")[:80]))
        reg.register(Tool("task_list", "List recent tasks and their real status.",
                          {"type": "object", "properties": {"limit": {"type": "integer"}, "status": {"type": "string"}}},
                          lambda a, c: {"tasks": self.list_tasks(int(a.get("limit", 20)), a.get("status"))},
                          categories=("read",), group="memory"))
