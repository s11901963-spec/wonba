-- Who is on the site now: one random id per browser (no IP, no account), refreshed every minute while a page is open
CREATE TABLE IF NOT EXISTS presence (
  visitor TEXT PRIMARY KEY,
  at TEXT NOT NULL,
  page TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS presence_at ON presence (at);
