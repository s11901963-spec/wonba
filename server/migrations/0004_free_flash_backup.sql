-- The free backup of ماكس and قوي is Google Flash with deep thinking: Gemini Pro's free quota is too small.
UPDATE models SET model = 'gemini-flash-latest', note = 'Google · Gemini Flash (free backup)'
WHERE kind = 'gemini' AND tier IN ('max', 'strong') AND priority = 1 AND model = '';
