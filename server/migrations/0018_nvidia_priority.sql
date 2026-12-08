-- NVIDIA's free endpoint is queued (20-90 s per answer): keep Kimi K3.1 Pro first on max only; on the other levels the fast Groq routes answer first and NVIDIA is the backup.
UPDATE models SET priority = 7 WHERE base_url = 'https://integrate.api.nvidia.com/v1' AND tier = 'strong' AND model = 'moonshotai/kimi-k3.1-pro';
UPDATE models SET priority = 4 WHERE base_url = 'https://integrate.api.nvidia.com/v1' AND tier = 'strong' AND model = 'nvidia/nemotron-3-ultra-550b-a55b';
UPDATE models SET priority = 3 WHERE base_url = 'https://integrate.api.nvidia.com/v1' AND tier IN ('medium', 'light', 'fast');
DELETE FROM model_health;
