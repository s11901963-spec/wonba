"""SQLite storage shared by memory, tasks, undo journal, command log, digital twin and skills."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS undo(id TEXT PRIMARY KEY, ts REAL, task_id TEXT, kind TEXT, description TEXT,
    data TEXT, status TEXT DEFAULT 'available', result TEXT);
CREATE TABLE IF NOT EXISTS commands(id TEXT PRIMARY KEY, session_id TEXT, task_id TEXT, command TEXT, shell TEXT,
    cwd TEXT, backend TEXT, pid INTEGER, started REAL, ended REAL, exit_code INTEGER, status TEXT,
    output_path TEXT, output_bytes INTEGER DEFAULT 0, title TEXT);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, goal TEXT, status TEXT, created REAL, updated REAL,
    project TEXT, plan TEXT, messages TEXT, result TEXT, verified INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS projects(name TEXT PRIMARY KEY, path TEXT, kind TEXT, description TEXT,
    commands TEXT, status TEXT, created REAL, updated REAL, last_result TEXT);
CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, content TEXT, norm TEXT,
    tags TEXT, project TEXT, created REAL, last_used REAL, use_count INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS twin_snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, data TEXT);
"""
FTS = """CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(norm, tags, content='memories',
    content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS mem_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, norm, tags) VALUES (new.id, new.norm, new.tags); END;
CREATE TRIGGER IF NOT EXISTS mem_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, norm, tags) VALUES('delete', old.id, old.norm, old.tags); END;
CREATE TRIGGER IF NOT EXISTS mem_au AFTER UPDATE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, norm, tags) VALUES('delete', old.id, old.norm, old.tags);
  INSERT INTO memories_fts(rowid, norm, tags) VALUES (new.id, new.norm, new.tags); END;
"""


class DB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)
            self.fts = True
            try:
                self.conn.executescript(FTS)
            except sqlite3.OperationalError:
                self.fts = False

    def execute(self, sql: str, params=()):
        with self.lock:
            return self.conn.execute(sql, params)

    def query(self, sql: str, params=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def kv_get(self, key: str, default=None):
        r = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(r["value"]) if r else default

    def kv_set(self, key: str, value):
        self.execute("INSERT OR REPLACE INTO kv(key,value) VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def close(self):
        with self.lock:
            self.conn.close()
