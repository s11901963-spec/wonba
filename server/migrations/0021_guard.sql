-- Limits that must hold across every copy of the Worker: new accounts per address per day, failed sign-ins per account.
-- key: what is counted ("signup:<address>", "loginfail:<hash of the e-mail>"); until: when the count starts again (ms).
CREATE TABLE IF NOT EXISTS guard (
  key TEXT PRIMARY KEY,
  count INTEGER NOT NULL DEFAULT 0,
  until INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS guard_until ON guard (until);
