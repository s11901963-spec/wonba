-- Conversations of signed-in people (System 1): every row carries the account's user_id and every query filters on it,
-- so one person never reads another's. A deleted conversation leaves only its id and time (conversation_deleted), so
-- the person's other devices remove it too instead of saving it again.
CREATE TABLE IF NOT EXISTS conversations (
  user_id INTEGER NOT NULL,
  id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  titled INTEGER NOT NULL DEFAULT 0,
  project TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  summary_kind TEXT NOT NULL DEFAULT '',
  summary_upto INTEGER NOT NULL DEFAULT 0,
  meta TEXT NOT NULL DEFAULT '{}',
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  chars INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, id)
);
CREATE INDEX IF NOT EXISTS conversations_by_user ON conversations (user_id, updated);
CREATE TABLE IF NOT EXISTS conversation_messages (
  user_id INTEGER NOT NULL,
  conversation_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  at INTEGER,
  err INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, conversation_id, seq)
);
CREATE TABLE IF NOT EXISTS conversation_deleted (
  user_id INTEGER NOT NULL,
  id TEXT NOT NULL,
  at INTEGER NOT NULL,
  PRIMARY KEY (user_id, id)
);
CREATE TABLE IF NOT EXISTS user_profiles (
  user_id INTEGER PRIMARY KEY,
  data TEXT NOT NULL,
  updated INTEGER NOT NULL
);
