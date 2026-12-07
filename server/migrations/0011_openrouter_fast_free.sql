-- Fast free tool-capable route for every level, and the free router as a last OpenRouter route for the top levels,
-- so no level is left without a route that answers.
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT t.tier, 'openai', 'https://openrouter.ai/api/v1', 'google/gemma-4-26b-a4b-it:free', 'env:OPENROUTER_API_KEY', 8, 'OpenRouter · Gemma 4 26B (free)'
FROM (SELECT 'max' AS tier UNION ALL SELECT 'strong' UNION ALL SELECT 'medium' UNION ALL SELECT 'light' UNION ALL SELECT 'fast') AS t
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = t.tier AND m.base_url = 'https://openrouter.ai/api/v1' AND m.model = 'google/gemma-4-26b-a4b-it:free');
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT t.tier, 'openai', 'https://openrouter.ai/api/v1', 'openrouter/free', 'env:OPENROUTER_API_KEY', 3, 'OpenRouter · free models router'
FROM (SELECT 'max' AS tier UNION ALL SELECT 'strong') AS t
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = t.tier AND m.base_url = 'https://openrouter.ai/api/v1' AND m.model = 'openrouter/free');
DELETE FROM model_health;
