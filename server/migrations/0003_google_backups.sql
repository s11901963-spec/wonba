-- Google's free model backs up every level, so the site answers with only the Google key set (no paid key needed).
INSERT INTO models (tier, kind, base_url, model, key_ref, priority, note)
SELECT t.tier, 'gemini', 'https://generativelanguage.googleapis.com/v1beta', '', 'env:GOOGLE_API_KEY', 1, 'Google · Gemini (free backup)'
FROM (SELECT 'max' AS tier UNION ALL SELECT 'strong') AS t
WHERE NOT EXISTS (SELECT 1 FROM models m WHERE m.tier = t.tier AND m.kind = 'gemini');
