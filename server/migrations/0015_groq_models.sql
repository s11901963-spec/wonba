-- Groq no longer serves the Kimi K2 ids from 0013 (HTTP 404 with a valid key): switch those routes off and
-- add Groq's current models to every level, so a Groq key alone answers all five.
UPDATE models SET enabled = 0 WHERE base_url = 'https://api.groq.com/openai/v1' AND model LIKE 'moonshotai/%';
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.groq.com/openai/v1' AS base_url, 'llama-3.3-70b-versatile' AS model, 'env:GROQ_API_KEY' AS key_ref, 5 AS priority, 'Groq · Llama 3.3 70B' AS note
 UNION ALL
  SELECT 'strong', 'https://api.groq.com/openai/v1', 'llama-3.3-70b-versatile', 'env:GROQ_API_KEY', 8, 'Groq · Llama 3.3 70B'
 UNION ALL
  SELECT 'medium', 'https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'env:GROQ_API_KEY', 8, 'Groq · GPT-OSS 120B'
 UNION ALL
  SELECT 'light', 'https://api.groq.com/openai/v1', 'openai/gpt-oss-20b', 'env:GROQ_API_KEY', 8, 'Groq · GPT-OSS 20B'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'fast' AS tier, 'https://api.groq.com/openai/v1' AS base_url, 'llama-3.1-8b-instant' AS model, 'env:GROQ_API_KEY' AS key_ref, 8 AS priority, 'Groq · Llama 3.1 8B' AS note
 UNION ALL
  SELECT 'light', 'https://api.groq.com/openai/v1', 'llama-3.1-8b-instant', 'env:GROQ_API_KEY', 7, 'Groq · Llama 3.1 8B'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
DELETE FROM model_health;
