-- Health of each model: one that just failed is skipped for a while (longer each time), so a visitor does not wait
-- for every dead or rate-limited provider before a working one answers. One success clears it.
CREATE TABLE IF NOT EXISTS model_health (
  model_id INTEGER PRIMARY KEY,
  fails INTEGER NOT NULL DEFAULT 0,
  cool_until INTEGER NOT NULL DEFAULT 0,
  last_status INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- More routes at Kimi level for ماكس and قوي, each provider with its own quota (used only once its key is set:
-- OPENROUTER_API_KEY, NVIDIA_API_KEY). Free models and free credits only; the owner can change them on the models page.
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT t.tier, r.kind, r.base_url, r.model, r.key_ref, r.priority, r.note FROM
  (SELECT 'max' AS tier UNION ALL SELECT 'strong') AS t,
  (SELECT 'openai' AS kind, 'https://integrate.api.nvidia.com/v1' AS base_url, 'moonshotai/kimi-k2.6' AS model, 'env:NVIDIA_API_KEY' AS key_ref, 9 AS priority, 'NVIDIA · Kimi K2.6 (free credits)' AS note
   UNION ALL SELECT 'openai', 'https://openrouter.ai/api/v1', 'moonshotai/kimi-k2.6:free', 'env:OPENROUTER_API_KEY', 9, 'OpenRouter · Kimi K2.6 (free)'
   UNION ALL SELECT 'openai', 'https://integrate.api.nvidia.com/v1', 'z-ai/glm-5.3', 'env:NVIDIA_API_KEY', 8, 'NVIDIA · GLM 5.3 (free credits)'
   UNION ALL SELECT 'openai', 'https://integrate.api.nvidia.com/v1', 'deepseek-ai/deepseek-v4.1-flash', 'env:NVIDIA_API_KEY', 7, 'NVIDIA · DeepSeek V4.1 Flash (free credits)') AS r
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = t.tier AND m.base_url = r.base_url AND m.model = r.model);

-- the other levels: a free route through OpenRouter's free-model router and NVIDIA, behind each level's own model
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT t.tier, r.kind, r.base_url, r.model, r.key_ref, r.priority, r.note FROM
  (SELECT 'medium' AS tier UNION ALL SELECT 'light' UNION ALL SELECT 'fast') AS t,
  (SELECT 'openai' AS kind, 'https://integrate.api.nvidia.com/v1' AS base_url, 'deepseek-ai/deepseek-v4.1-flash' AS model, 'env:NVIDIA_API_KEY' AS key_ref, 4 AS priority, 'NVIDIA · DeepSeek V4.1 Flash (free credits)' AS note
   UNION ALL SELECT 'openai', 'https://openrouter.ai/api/v1', 'openrouter/free', 'env:OPENROUTER_API_KEY', 3, 'OpenRouter · free models router') AS r
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = t.tier AND m.base_url = r.base_url AND m.model = r.model);
