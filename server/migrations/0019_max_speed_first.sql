-- Kimi K3.1 Pro on NVIDIA's free queue takes 25-60 s per answer: on max the fast GPT-OSS 120B on Groq answers first and Kimi K3.1 Pro is the next route.
UPDATE models SET priority = 14 WHERE tier = 'max' AND base_url = 'https://api.groq.com/openai/v1' AND model = 'openai/gpt-oss-120b';
DELETE FROM model_health;
