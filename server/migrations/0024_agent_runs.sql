-- Background ("persistent") Custom Agent runs: see docs/systems/web-persistent-agent-runs.md. A run keeps going
-- after the visitor closes the tab because its state lives here, not in the browser; a GitHub Actions runner
-- (scripts/agent_run_ci.py, .github/workflows/agent-run.yml) drives the step loop and calls back into the Worker
-- (server/src/agent_runs.ts) for every real effect, authenticated by this row's own `token` (not a project secret).
CREATE TABLE IF NOT EXISTS custom_agent_runs (
  user_id INTEGER NOT NULL,
  id TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  token TEXT NOT NULL,
  task TEXT NOT NULL,
  instructions TEXT NOT NULL,   -- snapshot of the agent's instructions when the run was created
  tools TEXT NOT NULL,          -- snapshot of the agent's allow-list (JSON array) when the run was created
  status TEXT NOT NULL,         -- queued | dispatch_failed | running | done | failed
  log TEXT NOT NULL DEFAULT '[]',       -- JSON array of {t, kind, text}
  workspace TEXT NOT NULL DEFAULT '{}', -- JSON map: path -> text content (the run's own small cloud workspace)
  skills TEXT NOT NULL DEFAULT '{}',    -- JSON map: name -> {title, description, instructions, triggers}
  result TEXT NOT NULL DEFAULT '',
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  PRIMARY KEY (user_id, id)
);
CREATE INDEX IF NOT EXISTS custom_agent_runs_by_user ON custom_agent_runs (user_id, updated);
-- looked up by id + token only, from the Actions runner (no user_id known there without a second lookup)
CREATE INDEX IF NOT EXISTS custom_agent_runs_by_id ON custom_agent_runs (id);
