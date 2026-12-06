"""SaaS database (separate from the local engine DB): users, sessions, billing, usage, email outbox, devices."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE COLLATE NOCASE, name TEXT,
  pw_hash TEXT, role TEXT DEFAULT 'user', status TEXT DEFAULT 'active', email_verified INTEGER DEFAULT 0,
  created REAL, last_login REAL, locale TEXT DEFAULT 'ar');
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, user_id INTEGER, created REAL, expires REAL, last_seen REAL,
  ip TEXT, ua TEXT, revoked INTEGER DEFAULT 0, csrf TEXT);
CREATE TABLE IF NOT EXISTS tokens(id TEXT PRIMARY KEY, user_id INTEGER, kind TEXT, created REAL, expires REAL,
  used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS login_attempts(email TEXT, ip TEXT, ts REAL, ok INTEGER);
CREATE TABLE IF NOT EXISTS admin_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, actor_id INTEGER, action TEXT,
  target TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, name_ar TEXT, name_en TEXT, price_halalas INTEGER,
  interval TEXT DEFAULT 'month', limits TEXT, features TEXT, active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS subscriptions(user_id INTEGER PRIMARY KEY, plan_id TEXT, status TEXT, period_start REAL,
  period_end REAL, cancel_at_period_end INTEGER DEFAULT 0, provider TEXT, provider_ref TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS payments(id TEXT PRIMARY KEY, user_id INTEGER, plan_id TEXT, amount_halalas INTEGER,
  currency TEXT DEFAULT 'SAR', status TEXT, provider TEXT, provider_ref TEXT, checkout_url TEXT, created REAL,
  paid_at REAL, failure TEXT, invoice_no TEXT);
CREATE TABLE IF NOT EXISTS usage(user_id INTEGER, day TEXT, kind TEXT, count INTEGER DEFAULT 0,
  PRIMARY KEY(user_id, day, kind));
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, to_addr TEXT, subject TEXT,
  template TEXT, status TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, user_id INTEGER, name TEXT, os TEXT, token_hash TEXT,
  created REAL, last_seen REAL, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS pair_codes(code_hash TEXT PRIMARY KEY, user_id INTEGER, expires REAL, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS device_tasks(id TEXT PRIMARY KEY, device_id TEXT, user_id INTEGER, kind TEXT, payload TEXT,
  status TEXT, created REAL, updated REAL, result TEXT);
CREATE TABLE IF NOT EXISTS device_events(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, device_id TEXT,
  user_id INTEGER, ts REAL, type TEXT, data TEXT);
"""


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)

    def x(self, sql: str, params=()):
        with self.lock:
            return self.conn.execute(sql, params)

    def q(self, sql: str, params=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()):
        r = self.q(sql, params)
        return r[0] if r else None

    def admin_log(self, actor_id, action: str, target: str = "", detail=None):
        self.x("INSERT INTO admin_log(ts, actor_id, action, target, detail) VALUES(?,?,?,?,?)",
               (time.time(), actor_id, action, str(target), json.dumps(detail or {}, ensure_ascii=False)))

    def close(self):
        with self.lock:
            self.conn.close()
