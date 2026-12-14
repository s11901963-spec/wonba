"""Long-term memory: notes/facts with Arabic-aware full-text search, plus read access to tasks and projects.

Also System 1 (continuous accumulative memory): classified memory_items (8 categories), version history,
block-list refusal, duplicate/merge/conflict resolution, project-scoped retrieval, and the idle-conversation
background-analysis job handler (System 5's JobQueue calls `run_idle_analysis`).
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
import uuid

from ..agent.tools import Tool
from . import extraction
# NOTE: `filter` imports normalize/stem back from this module, so it is imported lazily (inside methods) to
# avoid a circular import at module load time.

_ITEMS_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_items(
    id TEXT PRIMARY KEY, category TEXT, content TEXT, norm TEXT, project TEXT,
    source_conversation TEXT, created REAL, last_updated REAL, last_confirmed REAL,
    confidence REAL, importance REAL, relevance REAL,
    status TEXT, persistence TEXT, pinned INTEGER DEFAULT 0, deleted INTEGER DEFAULT 0, method TEXT);
CREATE TABLE IF NOT EXISTS memory_versions(
    id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, content TEXT, confidence REAL, importance REAL,
    status TEXT, ts REAL, reason TEXT);
CREATE TABLE IF NOT EXISTS conversation_messages(
    id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT, role TEXT, content TEXT, ts REAL,
    analyzed INTEGER DEFAULT 0);
"""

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
        for stmt in _ITEMS_SCHEMA.split(";"):
            s = stmt.strip()
            if s:
                self.db.execute(s)
        jobs = getattr(app, "jobs", None)
        if jobs is not None:
            jobs.register_handler("idle_conversation_analysis", self._handle_idle_job)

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

    # ================================================================== System 1: accumulative memory
    # ---- settings (master toggle)
    def auto_collect_enabled(self) -> bool:
        return bool(self.app.settings.get("memory.auto_collect", True))

    def set_auto_collect(self, enabled: bool):
        self.app.settings.set("memory.auto_collect", bool(enabled))
        self.app.events.emit("memory_auto_collect_changed", enabled=bool(enabled))

    # ---- conversation tracking + idle scheduling (feeds System 5's JobQueue)
    def on_user_message(self, conversation_id: str, content: str, role: str = "user"):
        """Call this from the chat endpoint for every message. Records it and (re)arms the idle timer."""
        conversation_id = conversation_id or "default"
        self.db.execute("INSERT INTO conversation_messages(conversation_id,role,content,ts) VALUES(?,?,?,?)",
                        (conversation_id, role, content, time.time()))
        jobs = getattr(self.app, "jobs", None)
        if jobs is not None and role == "user":
            jobs.touch_conversation(conversation_id)

    def analyze_now(self, conversation_id: str) -> dict:
        """Manual trigger (System 1.1): run analysis immediately instead of waiting for the idle job."""
        jobs = getattr(self.app, "jobs", None)
        if jobs is not None:
            jid = jobs.enqueue("idle_conversation_analysis", {"conversation_id": conversation_id},
                               conversation_id=conversation_id, dedupe=False)
            return {"ok": True, "job_id": jid}
        return self._run_analysis(conversation_id)

    def _handle_idle_job(self, app, job):
        return self._run_analysis(job.conversation_id, job=job)

    def _run_analysis(self, conversation_id: str, job=None) -> dict:
        rows = self.db.query("SELECT * FROM conversation_messages WHERE conversation_id=? AND analyzed=0 ORDER BY id",
                             (conversation_id,))
        if not rows:
            return {"saved": 0, "refused": 0, "method": "none"}
        messages = [{"role": r["role"], "content": r["content"], "ts": r["ts"]} for r in rows]
        project = ""  # project tagging comes from the caller/UI (conversation-level project is System 1's conv owner's area)
        candidates = extraction.extract_candidates(self.app, messages, conversation_id, project)
        saved, refused, method = 0, 0, "none"
        for cand in candidates:
            method = cand.get("method", method)
            if job is not None and job.cancelled():
                break
            res = self._store_candidate(cand)  # logs its own refusal (audit + event) when it refuses
            if res["action"] == "refuse":
                refused += 1
            else:
                saved += 1
        for r in rows:
            self.db.execute("UPDATE conversation_messages SET analyzed=1 WHERE id=?", (r["id"],))
        jobs = getattr(self.app, "jobs", None)
        if jobs is not None:
            jobs.mark_analyzed(conversation_id)
        if saved:
            self.app.events.emit("memory_saved", count=saved, conversation_id=conversation_id, method=method,
                                 line="تم حفظ تفضيلك في الذاكرة." if saved == 1 else f"تم حفظ {saved} معلومات في الذاكرة.")
        return {"saved": saved, "refused": refused, "method": method}

    # ---- filtering + storage (System 1.3/1.4)
    def _active_items(self, project: str = "") -> list[dict]:
        sql = "SELECT * FROM memory_items WHERE deleted=0"
        params: list = []
        if project:
            sql += " AND project=?"
            params.append(project)
        return self.db.query(sql, params)

    def _store_candidate(self, cand: dict) -> dict:
        from . import filter as memfilter
        existing = self._active_items(cand.get("project", ""))
        decision = memfilter.decide(cand, existing)
        now = time.time()
        if decision["action"] == "refuse":
            self.app.audit.record("memory_candidate_refused", reason=decision["reason"], category=cand.get("category", ""))
            self.app.events.emit("memory_refused", reason=decision["reason"])
            return decision
        if decision["action"] == "insert":
            mid = uuid.uuid4().hex[:16]
            self.db.execute(
                "INSERT INTO memory_items(id,category,content,norm,project,source_conversation,created,"
                "last_updated,last_confirmed,confidence,importance,relevance,status,persistence,pinned,deleted,method)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?)",
                (mid, cand["category"], cand["content"], index_text(cand["content"]), cand.get("project", ""),
                 cand.get("source_conversation", ""), now, now, now, cand.get("confidence", 0.5),
                 cand.get("importance", 0.5), cand.get("relevance", 0.5), cand.get("status", "inferred"),
                 cand.get("persistence", "long_term"), cand.get("method", "fallback")))
            self._add_version(mid, cand["content"], cand.get("confidence", 0.5), cand.get("importance", 0.5),
                              cand.get("status", "inferred"), "created")
            return {"action": "insert", "id": mid}
        if decision["action"] == "merge":
            target = decision["target"]
            self._add_version(target["id"], cand["content"], cand.get("confidence", 0.5), cand.get("importance", 0.5),
                              cand.get("status", "inferred"), "merged")
            new_conf = max(target["confidence"], cand.get("confidence", 0.5))
            new_status = "confirmed" if "confirmed" in (target["status"], cand.get("status")) else target["status"]
            self.db.execute("UPDATE memory_items SET last_updated=?, last_confirmed=?, confidence=?, status=? WHERE id=?",
                            (now, now, new_conf, new_status, target["id"]))
            return {"action": "merge", "id": target["id"]}
        if decision["action"] == "conflict":
            target = decision["target"]
            if decision["keep"] == "existing":
                # never overwrite a confirmed fact with a weaker inference; just log the attempt in history
                self._add_version(target["id"], cand["content"], cand.get("confidence", 0.5),
                                  cand.get("importance", 0.5), cand.get("status", "inferred"), "rejected_conflict")
                return {"action": "conflict_kept_existing", "id": target["id"]}
            self._add_version(target["id"], target["content"], target["confidence"], target["importance"],
                              target["status"], "superseded")
            self.db.execute(
                "UPDATE memory_items SET content=?, norm=?, last_updated=?, last_confirmed=?, confidence=?, "
                "importance=?, status=? WHERE id=?",
                (cand["content"], index_text(cand["content"]), now, now, cand.get("confidence", 0.5),
                 cand.get("importance", 0.5), cand.get("status", "inferred"), target["id"]))
            self._add_version(target["id"], cand["content"], cand.get("confidence", 0.5), cand.get("importance", 0.5),
                              cand.get("status", "inferred"), "updated")
            return {"action": "conflict_updated", "id": target["id"]}
        return decision

    def _add_version(self, item_id: str, content: str, confidence: float, importance: float, status: str, reason: str):
        self.db.execute("INSERT INTO memory_versions(item_id,content,confidence,importance,status,ts,reason)"
                        " VALUES(?,?,?,?,?,?,?)", (item_id, content, confidence, importance, status, time.time(), reason))

    # ---- retrieval (System 1.5): only relevant items, never everything
    def retrieve_for_context(self, message: str, project: str = "", limit: int = 5) -> list[dict]:
        from . import filter as memfilter
        items = self._active_items(project) if project else self._active_items()
        scored = []
        for row in items:
            score = memfilter.jaccard(message, row["content"])
            if row.get("pinned"):
                score += 0.2
            if score > 0.08:
                scored.append((score, row))
        scored.sort(key=lambda t: t[0], reverse=True)
        return [r for _, r in scored[:limit]]

    def context_snippet(self, message: str, project: str = "") -> str:
        """A short text block to add to the model's context. Empty string when nothing is relevant."""
        items = self.retrieve_for_context(message, project)
        if not items:
            return ""
        lines = [f"- [{r['category']}] {r['content']}" for r in items]
        return "ما تتذكره WONBA عن المستخدم (ذو صلة بهذه الرسالة فقط):\n" + "\n".join(lines)

    # ---- memory interface (System 1.6)
    def list_items(self, project: str | None = None, category: str | None = None, include_deleted: bool = False) -> list[dict]:
        sql = "SELECT * FROM memory_items WHERE 1=1"
        params: list = []
        if not include_deleted:
            sql += " AND deleted=0"
        if project:
            sql += " AND project=?"
            params.append(project)
        if category:
            sql += " AND category=?"
            params.append(category)
        sql += " ORDER BY pinned DESC, last_updated DESC"
        rows = self.db.query(sql, params)
        for r in rows:
            r.pop("norm", None)
        return rows

    def item_history(self, item_id: str) -> list[dict]:
        return self.db.query("SELECT * FROM memory_versions WHERE item_id=? ORDER BY ts", (item_id,))

    def correct_item(self, item_id: str, content: str) -> bool:
        from . import filter as memfilter
        row = self.db.one("SELECT * FROM memory_items WHERE id=?", (item_id,))
        if not row:
            return False
        reason = memfilter.looks_sensitive(content)
        if reason:
            self.app.audit.record("memory_correction_refused", item_id=item_id, reason=reason)
            return False
        self._add_version(item_id, row["content"], row["confidence"], row["importance"], row["status"], "updated")
        self.db.execute("UPDATE memory_items SET content=?, norm=?, last_updated=?, last_confirmed=?, status='confirmed' "
                        "WHERE id=?", (content, index_text(content), time.time(), time.time(), item_id))
        self._add_version(item_id, content, row["confidence"], row["importance"], "confirmed", "corrected")
        self.app.events.emit("memory_corrected", id=item_id)
        return True

    def pin_item(self, item_id: str, pinned: bool = True) -> bool:
        return self.db.execute("UPDATE memory_items SET pinned=? WHERE id=?", (1 if pinned else 0, item_id)).rowcount > 0

    def delete_item(self, item_id: str, hard: bool = True) -> bool:
        row = self.db.one("SELECT * FROM memory_items WHERE id=?", (item_id,))
        if not row:
            return False
        self._add_version(item_id, row["content"], row["confidence"], row["importance"], row["status"], "deleted")
        if hard:
            self.db.execute("DELETE FROM memory_items WHERE id=?", (item_id,))
        else:
            self.db.execute("UPDATE memory_items SET deleted=1 WHERE id=?", (item_id,))
        self.app.events.emit("memory_deleted", id=item_id)
        return True

    def recent_activity(self, limit: int = 30) -> list[dict]:
        """Background activity panel (System 6): recent jobs + recent memory changes, real events only."""
        jobs = getattr(self.app, "jobs", None)
        out = []
        if jobs is not None:
            for j in jobs.list(limit=limit):
                out.append({"kind": "job", "type": j["type"], "status": j["status"], "created": j["created"],
                           "finished": j.get("finished"), "error": j.get("error")})
        out.sort(key=lambda r: r.get("finished") or r.get("created") or 0, reverse=True)
        return out[:limit]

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
        reg.register(Tool("memory_items_list", "List classified accumulative memory items (System 1).",
                          {"type": "object", "properties": {"project": {"type": "string"}, "category": {"type": "string"}}},
                          lambda a, c: {"items": self.list_items(a.get("project"), a.get("category"))},
                          categories=("read",), group="memory"))
        reg.register(Tool("memory_analyze_now", "Manually trigger memory analysis for a conversation now.",
                          {"type": "object", "properties": {"conversation_id": {"type": "string"}},
                           "required": ["conversation_id"]},
                          lambda a, c: self.analyze_now(a["conversation_id"]),
                          categories=("write",), group="memory"))
