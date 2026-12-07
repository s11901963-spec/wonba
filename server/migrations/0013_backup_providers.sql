-- Backup providers behind the OpenRouter routes: each has its own quota and is used only once its key is set
-- (secret names: GROQ_API_KEY, CEREBRAS_API_KEY, HF_TOKEN, SAMBANOVA_API_KEY, MISTRAL_API_KEY, GH_MODELS_TOKEN,
-- TOGETHER_API_KEY, DEEPSEEK_API_KEY, FIREWORKS_API_KEY). When one runs out the next answers.
-- Few rows per statement: the Durable Object's SQLite refuses a long compound SELECT.
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.groq.com/openai/v1' AS base_url, 'moonshotai/kimi-k2-instruct-0905' AS model, 'env:GROQ_API_KEY' AS key_ref, 10 AS priority, 'Groq · Kimi K2' AS note
 UNION ALL
  SELECT 'max', 'https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'env:GROQ_API_KEY', 6, 'Groq · GPT-OSS 120B'
 UNION ALL
  SELECT 'strong', 'https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'env:GROQ_API_KEY', 10, 'Groq · GPT-OSS 120B'
 UNION ALL
  SELECT 'strong', 'https://api.groq.com/openai/v1', 'moonshotai/kimi-k2-instruct-0905', 'env:GROQ_API_KEY', 9, 'Groq · Kimi K2'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.cerebras.ai/v1' AS base_url, 'qwen-3-235b-a22b-instruct-2507' AS model, 'env:CEREBRAS_API_KEY' AS key_ref, 9 AS priority, 'Cerebras · Qwen3 235B' AS note
 UNION ALL
  SELECT 'max', 'https://api.cerebras.ai/v1', 'gpt-oss-120b', 'env:CEREBRAS_API_KEY', 6, 'Cerebras · GPT-OSS 120B'
 UNION ALL
  SELECT 'strong', 'https://api.cerebras.ai/v1', 'gpt-oss-120b', 'env:CEREBRAS_API_KEY', 9, 'Cerebras · GPT-OSS 120B'
 UNION ALL
  SELECT 'strong', 'https://api.cerebras.ai/v1', 'qwen-3-235b-a22b-instruct-2507', 'env:CEREBRAS_API_KEY', 8, 'Cerebras · Qwen3 235B'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://router.huggingface.co/v1' AS base_url, 'moonshotai/Kimi-K2-Instruct' AS model, 'env:HF_TOKEN' AS key_ref, 8 AS priority, 'Hugging Face · Kimi K2' AS note
 UNION ALL
  SELECT 'strong', 'https://router.huggingface.co/v1', 'openai/gpt-oss-120b', 'env:HF_TOKEN', 8, 'Hugging Face · GPT-OSS 120B'
 UNION ALL
  SELECT 'max', 'https://api.sambanova.ai/v1', 'DeepSeek-V3.1', 'env:SAMBANOVA_API_KEY', 8, 'SambaNova · DeepSeek V3.1'
 UNION ALL
  SELECT 'strong', 'https://api.sambanova.ai/v1', 'gpt-oss-120b', 'env:SAMBANOVA_API_KEY', 7, 'SambaNova · GPT-OSS 120B'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.mistral.ai/v1' AS base_url, 'mistral-large-latest' AS model, 'env:MISTRAL_API_KEY' AS key_ref, 7 AS priority, 'Mistral · Large' AS note
 UNION ALL
  SELECT 'strong', 'https://api.mistral.ai/v1', 'mistral-medium-latest', 'env:MISTRAL_API_KEY', 7, 'Mistral · Medium'
 UNION ALL
  SELECT 'max', 'https://models.github.ai/inference', 'deepseek/DeepSeek-V3-0324', 'env:GH_MODELS_TOKEN', 7, 'GitHub Models · DeepSeek V3'
 UNION ALL
  SELECT 'strong', 'https://models.github.ai/inference', 'openai/gpt-4.1', 'env:GH_MODELS_TOKEN', 7, 'GitHub Models · GPT-4.1'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.together.xyz/v1' AS base_url, 'moonshotai/Kimi-K2-Instruct' AS model, 'env:TOGETHER_API_KEY' AS key_ref, 5 AS priority, 'Together · Kimi K2' AS note
 UNION ALL
  SELECT 'strong', 'https://api.together.xyz/v1', 'openai/gpt-oss-120b', 'env:TOGETHER_API_KEY', 5, 'Together · GPT-OSS 120B'
 UNION ALL
  SELECT 'max', 'https://api.deepseek.com/v1', 'deepseek-reasoner', 'env:DEEPSEEK_API_KEY', 5, 'DeepSeek · Reasoner'
 UNION ALL
  SELECT 'strong', 'https://api.deepseek.com/v1', 'deepseek-chat', 'env:DEEPSEEK_API_KEY', 5, 'DeepSeek · Chat'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://api.fireworks.ai/inference/v1' AS base_url, 'accounts/fireworks/models/kimi-k2-instruct' AS model, 'env:FIREWORKS_API_KEY' AS key_ref, 4 AS priority, 'Fireworks · Kimi K2' AS note
 UNION ALL
  SELECT 'strong', 'https://api.fireworks.ai/inference/v1', 'accounts/fireworks/models/gpt-oss-120b', 'env:FIREWORKS_API_KEY', 4, 'Fireworks · GPT-OSS 120B'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
DELETE FROM model_health;
