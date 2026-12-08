-- Models a Groq key really lists today: GPT-OSS 120B / 20B and Qwen3.8 27B. The Llama ids are gone, so switch them off.
UPDATE models SET enabled = 0 WHERE base_url = 'https://api.groq.com/openai/v1' AND model LIKE '%llama%';
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.groq.com/openai/v1' AS base_url, 'qwen/qwen3.8-27b' AS model, 'env:GROQ_API_KEY' AS key_ref, 5 AS priority, 'Groq · Qwen3.8 27B' AS note
 UNION ALL
  SELECT 'strong', 'https://api.groq.com/openai/v1', 'qwen/qwen3.8-27b', 'env:GROQ_API_KEY', 8, 'Groq · Qwen3.8 27B'
 UNION ALL
  SELECT 'medium', 'https://api.groq.com/openai/v1', 'qwen/qwen3.8-27b', 'env:GROQ_API_KEY', 7, 'Groq · Qwen3.8 27B'
 UNION ALL
  SELECT 'fast', 'https://api.groq.com/openai/v1', 'openai/gpt-oss-20b', 'env:GROQ_API_KEY', 8, 'Groq · GPT-OSS 20B'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
DELETE FROM model_health;
