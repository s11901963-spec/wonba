-- Real Kimi routes (paid on OpenRouter, from the owner's own credit; the owner asked for them) at the top of
-- ماكس and قوي. The free routes stay below as the next in line when the credit runs out.
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', 'https://openrouter.ai/api/v1', r.model, 'env:OPENROUTER_API_KEY', r.priority, r.note FROM
  (SELECT 'max' AS tier, 'moonshotai/kimi-k3.1-pro' AS model, 12 AS priority, 'OpenRouter · Kimi K3.1 Pro' AS note
   UNION ALL SELECT 'max', 'moonshotai/kimi-k2.6', 11, 'OpenRouter · Kimi K2.6'
   UNION ALL SELECT 'strong', 'moonshotai/kimi-k2.6', 12, 'OpenRouter · Kimi K2.6'
   UNION ALL SELECT 'strong', 'moonshotai/kimi-k2.5', 11, 'OpenRouter · Kimi K2.5') AS r
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = r.tier AND m.base_url = 'https://openrouter.ai/api/v1' AND m.model = r.model);
DELETE FROM model_health;
