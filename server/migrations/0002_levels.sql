-- Five levels: max, strong, medium, light, fast. SQLite cannot widen a CHECK, so the table is rebuilt.
CREATE TABLE models_v2 (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tier TEXT NOT NULL CHECK (tier IN ('max', 'strong', 'medium', 'light', 'fast')),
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
INSERT INTO models_v2 (id, tier, kind, base_url, model, key_ref, key_enc, enabled, priority, note, updated_at)
  SELECT id, tier, kind, base_url, model, key_ref, key_enc, enabled, priority, note, updated_at FROM models;
DROP TABLE models;
ALTER TABLE models_v2 RENAME TO models;
-- ماكس: the strongest model with its deepest thinking (the level, not the row, sets the thinking)
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT * FROM (
  SELECT 'max', 'openai', 'https://api.orcarouter.ai/v1', 'kimi/kimi-k3.1-pro', 'env:ORCAROUTER_API_KEY', 10, 'OrcaRouter · Kimi K3.1 Pro'
  UNION ALL SELECT 'max', 'openai', 'https://api.orcarouter.ai/v1', 'deepseek/deepseek-chat', 'env:ORCAROUTER_API_KEY', 5, 'OrcaRouter · DeepSeek (backup)'
) WHERE NOT EXISTS (SELECT 1 FROM models WHERE tier = 'max');
-- سريع: the lightest Google model with almost no thinking
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT * FROM (
  SELECT 'fast', 'gemini', 'https://generativelanguage.googleapis.com/v1beta', '', 'env:GOOGLE_API_KEY', 10, 'Google · Gemini Flash-Lite'
  UNION ALL SELECT 'fast', 'openai', 'https://api.orcarouter.ai/v1', 'deepseek/deepseek-chat', 'env:ORCAROUTER_API_KEY', 5, 'OrcaRouter · DeepSeek (backup)'
) WHERE NOT EXISTS (SELECT 1 FROM models WHERE tier = 'fast');
INSERT OR IGNORE INTO settings (key, value) VALUES
  ('weight_max', '4'), ('weight_strong', '2'), ('weight_medium', '1'), ('weight_light', '1'), ('weight_fast', '1');
