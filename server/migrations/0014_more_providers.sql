-- Keyless free endpoint (Pollinations, anonymous tier: tested live, answers in under a second) as the last real
-- model before the Workers AI backup, for every level; and four more keyed providers (SiliconFlow, Novita, Cohere, Zhipu).
-- Few rows per statement: the Durable Object's SQLite refuses a long compound SELECT.
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', 'https://text.pollinations.ai/openai', 'openai-fast', 'none', 1, 'Pollinations · GPT-OSS 20B (free, no key)' FROM (
  SELECT 'max' AS tier UNION ALL SELECT 'strong' UNION ALL SELECT 'medium' UNION ALL SELECT 'light' UNION ALL SELECT 'fast'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = 'https://text.pollinations.ai/openai');
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.siliconflow.com/v1' AS base_url, 'deepseek-ai/DeepSeek-V3.1' AS model, 'env:SILICONFLOW_API_KEY' AS key_ref, 6 AS priority, 'SiliconFlow · DeepSeek V3.1' AS note
  UNION ALL SELECT 'strong', 'https://api.siliconflow.com/v1', 'Qwen/Qwen3-235B-A22B-Instruct-2507', 'env:SILICONFLOW_API_KEY', 6, 'SiliconFlow · Qwen3 235B'
  UNION ALL SELECT 'max', 'https://api.novita.ai/openai', 'deepseek/deepseek-v3.1', 'env:NOVITA_API_KEY', 5, 'Novita · DeepSeek V3.1'
  UNION ALL SELECT 'strong', 'https://api.novita.ai/openai', 'deepseek/deepseek-v3.1', 'env:NOVITA_API_KEY', 5, 'Novita · DeepSeek V3.1'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.cohere.ai/compatibility/v1' AS base_url, 'command-a-03-2025' AS model, 'env:COHERE_API_KEY' AS key_ref, 5 AS priority, 'Cohere · Command A' AS note
  UNION ALL SELECT 'strong', 'https://api.cohere.ai/compatibility/v1', 'command-a-03-2025', 'env:COHERE_API_KEY', 5, 'Cohere · Command A'
  UNION ALL SELECT 'medium', 'https://api.z.ai/api/paas/v4', 'glm-4.5-flash', 'env:ZAI_API_KEY', 6, 'Zhipu · GLM 4.5 Flash'
  UNION ALL SELECT 'light', 'https://api.z.ai/api/paas/v4', 'glm-4.5-flash', 'env:ZAI_API_KEY', 6, 'Zhipu · GLM 4.5 Flash'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.llm7.io/v1' AS base_url, 'kimi-k3.1-pro' AS model, 'env:LLM7_API_KEY' AS key_ref, 9 AS priority, 'LLM7 · Kimi K3.1 Pro (free key)' AS note
  UNION ALL SELECT 'strong', 'https://api.llm7.io/v1', 'kimi-k2.6', 'env:LLM7_API_KEY', 9, 'LLM7 · Kimi K2.6 (free key)'
  UNION ALL SELECT 'max', 'https://api.llm7.io/v1', 'gpt-oss:120b', 'env:LLM7_API_KEY', 4, 'LLM7 · GPT-OSS 120B (free key)'
  UNION ALL SELECT 'strong', 'https://api.llm7.io/v1', 'gpt-oss:120b', 'env:LLM7_API_KEY', 4, 'LLM7 · GPT-OSS 120B (free key)'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', 'https://api.llm7.io/v1', 'Qwen3.8-Flash', 'env:LLM7_API_KEY', 5, 'LLM7 · Qwen3.8 Flash (free key)' FROM (
  SELECT 'medium' AS tier UNION ALL SELECT 'light' UNION ALL SELECT 'fast'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = 'https://api.llm7.io/v1' AND x.model = 'Qwen3.8-Flash');
DELETE FROM model_health;
