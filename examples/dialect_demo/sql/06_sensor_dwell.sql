INSERT INTO {{params.tgt}}
SELECT reading_ts, DATEDIFF('day', first_ts, reading_ts) AS dwell_days
FROM {{params.src}};
