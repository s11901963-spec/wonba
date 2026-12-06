-- WONBA server database (Cloudflare D1, SQLite). Read and written only by the Worker.
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  pass TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
  day TEXT NOT NULL,
  subject TEXT NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, subject)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- key_ref: "env:NAME" = a Worker secret; "enc" = key_enc holds an AES-GCM encrypted key added by the owner
CREATE TABLE IF NOT EXISTS models (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tier TEXT NOT NULL CHECK (tier IN ('strong', 'medium', 'light')),
  kind TEXT NOT NULL CHECK (kind IN ('openai', 'gemini')),
  base_url TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  key_ref TEXT NOT NULL DEFAULT 'enc',
  key_enc TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  priority INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS model_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  tier TEXT NOT NULL, model_id INTEGER, ok INTEGER NOT NULL, status INTEGER NOT NULL,
  ms INTEGER NOT NULL, resolved_model TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT ''
);
INSERT OR IGNORE INTO settings (key, value) VALUES ('limit_anon', '40'), ('limit_user', '600');
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT * FROM (
  SELECT 'strong', 'openai', 'https://api.orcarouter.ai/v1', 'kimi/kimi-k3.1-pro', 'env:ORCAROUTER_API_KEY', 10, 'OrcaRouter · Kimi K3.1 Pro'
  UNION ALL SELECT 'strong', 'openai', 'https://api.orcarouter.ai/v1', 'deepseek/deepseek-chat', 'env:ORCAROUTER_API_KEY', 5, 'OrcaRouter · DeepSeek (backup)'
  UNION ALL SELECT 'medium', 'gemini', 'https://generativelanguage.googleapis.com/v1beta', '', 'env:GOOGLE_API_KEY', 10, 'Google · Gemini Flash'
  UNION ALL SELECT 'light', 'gemini', 'https://generativelanguage.googleapis.com/v1beta', '', 'env:GOOGLE_API_KEY', 10, 'Google · Gemini Flash-Lite'
) WHERE NOT EXISTS (SELECT 1 FROM models);
