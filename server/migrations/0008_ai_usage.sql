-- Neurons used each day by the last-resort model on Cloudflare's own GPUs (kept inside the free daily allocation)
CREATE TABLE IF NOT EXISTS ai_usage (
  day TEXT PRIMARY KEY,
  neurons REAL NOT NULL DEFAULT 0,
  calls INTEGER NOT NULL DEFAULT 0
);
