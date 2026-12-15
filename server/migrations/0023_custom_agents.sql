-- Custom Agents (website): a stored definition only (name, instructions, an allow-list of tool names), kept per
-- signed-in account like `conversations`. The Worker never executes a tool itself: see docs/systems/web-custom-agents.md
-- for why there is no server-side "run" here (the one real tool-execution loop lives in the visitor's browser).
CREATE TABLE IF NOT EXISTS custom_agents (
  user_id INTEGER NOT NULL,
  id TEXT NOT NULL,
  name TEXT NOT NULL,
  instructions TEXT NOT NULL,
  tools TEXT NOT NULL DEFAULT '[]',
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  PRIMARY KEY (user_id, id)
);
CREATE INDEX IF NOT EXISTS custom_agents_by_user ON custom_agents (user_id, updated);
