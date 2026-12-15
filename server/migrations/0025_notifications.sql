-- A real notification channel: see docs/systems/notifications.md. `notifications` is the persisted, per-account
-- record a bell/dropdown in the website reads; `request_owners` only maps a skill-acquisition or GPU-training
-- request id (neither has a user_id of its own) back to the signed-in account that asked for it, so a later poll
-- of its status can still notify the right account. Background Custom Agent runs need none of this extra table:
-- their own `custom_agent_runs` row already has a real `user_id`.
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  kind TEXT NOT NULL,       -- 'skill_request' | 'agent_run' | 'gpu_train'
  ref_id TEXT NOT NULL,     -- the run/request id this notification is about
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  read_at INTEGER,
  emailed_at INTEGER
);
CREATE INDEX IF NOT EXISTS notifications_by_user ON notifications (user_id, created_at);

CREATE TABLE IF NOT EXISTS request_owners (
  kind TEXT NOT NULL,
  request_id TEXT NOT NULL,
  user_id INTEGER NOT NULL,
  notified INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (kind, request_id)
);
