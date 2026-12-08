-- Models an NVIDIA key really lists today (build.nvidia.com): Kimi K3.1 Pro, Mistral Large 4, Nemotron 3 Ultra,
-- GLM 5.3 Flash, Nemotron 3.5 Lightning. The older NVIDIA ids (Kimi K2.6, GLM 5.3, DeepSeek V4.1 Flash) are not listed: switch them off.
UPDATE models SET enabled = 0 WHERE base_url = 'https://integrate.api.nvidia.com/v1' AND model IN ('moonshotai/kimi-k2.6', 'z-ai/glm-5.3', 'deepseek-ai/deepseek-v4.1-flash');
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'max' AS tier, 'https://integrate.api.nvidia.com/v1' AS base_url, 'moonshotai/kimi-k3.1-pro' AS model, 'env:NVIDIA_API_KEY' AS key_ref, 13 AS priority, 'NVIDIA · Kimi K3.1 Pro (free credits)' AS note
 UNION ALL
  SELECT 'max', 'https://integrate.api.nvidia.com/v1', 'mistralai/mistral-large-4-1t-a52b', 'env:NVIDIA_API_KEY', 9, 'NVIDIA · Mistral Large 4'
 UNION ALL
  SELECT 'strong', 'https://integrate.api.nvidia.com/v1', 'moonshotai/kimi-k3.1-pro', 'env:NVIDIA_API_KEY', 12, 'NVIDIA · Kimi K3.1 Pro (free credits)'
 UNION ALL
  SELECT 'strong', 'https://integrate.api.nvidia.com/v1', 'nvidia/nemotron-3-ultra-550b-a55b', 'env:NVIDIA_API_KEY', 9, 'NVIDIA · Nemotron 3 Ultra'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT r.tier, 'openai', r.base_url, r.model, r.key_ref, r.priority, r.note FROM (
  SELECT 'medium' AS tier, 'https://integrate.api.nvidia.com/v1' AS base_url, 'z-ai/glm-5.3-flash' AS model, 'env:NVIDIA_API_KEY' AS key_ref, 9 AS priority, 'NVIDIA · GLM 5.3 Flash' AS note
 UNION ALL
  SELECT 'light', 'https://integrate.api.nvidia.com/v1', 'nvidia/nemotron-3.5-lightning-30b-a3b', 'env:NVIDIA_API_KEY', 9, 'NVIDIA · Nemotron 3.5 Lightning'
 UNION ALL
  SELECT 'fast', 'https://integrate.api.nvidia.com/v1', 'nvidia/nemotron-3.5-lightning-30b-a3b', 'env:NVIDIA_API_KEY', 9, 'NVIDIA · Nemotron 3.5 Lightning'
) AS r
WHERE NOT EXISTS (SELECT 1 FROM models x WHERE x.tier = r.tier AND x.base_url = r.base_url AND x.model = r.model);
DELETE FROM model_health;
