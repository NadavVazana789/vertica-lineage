INSERT INTO {{params.tgt}}
SELECT page, hits
FROM {{params.src}}
LIMIT 10 OVER (PARTITION BY page ORDER BY hits DESC);
