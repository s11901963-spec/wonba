-- Websites made from code in the chat: each page gets its own address /p/<id>
CREATE TABLE IF NOT EXISTS pages (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  html TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS pages_owner ON pages (owner, created_at);
