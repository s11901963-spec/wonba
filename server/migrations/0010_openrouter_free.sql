-- The free Kimi slug on OpenRouter no longer exists; point those routes at free, tool-capable models that do.
UPDATE models SET model = 'nvidia/nemotron-3-ultra-550b-a55b:free', note = 'OpenRouter · Nemotron 3 Ultra (free)'
 WHERE base_url = 'https://openrouter.ai/api/v1' AND model = 'moonshotai/kimi-k2.6:free';
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT t.tier, 'openai', 'https://openrouter.ai/api/v1', 'google/gemma-4-31b-it:free', 'env:OPENROUTER_API_KEY', 6, 'OpenRouter · Gemma 4 31B (free)'
FROM (SELECT 'max' AS tier UNION ALL SELECT 'strong' UNION ALL SELECT 'medium') AS t
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = t.tier AND m.base_url = 'https://openrouter.ai/api/v1' AND m.model = 'google/gemma-4-31b-it:free');

-- the keys arrived after the first failures: forget the cool-downs so every route is tried again
DELETE FROM model_health;
