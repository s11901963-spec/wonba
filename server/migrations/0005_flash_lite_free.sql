-- Measured on the live server with a free Google key: Gemini Flash did not answer within 90 seconds, while
-- Flash-Lite answered at once. The free levels use Flash-Lite (the level still sets its thinking and length);
-- ماكس and قوي use DeepSeek/Kimi first when the OrcaRouter key is set.
UPDATE models SET model = 'gemini-flash-lite-latest', note = 'Google · Gemini Flash-Lite (free)'
WHERE kind = 'gemini' AND tier IN ('medium', 'strong', 'max');
