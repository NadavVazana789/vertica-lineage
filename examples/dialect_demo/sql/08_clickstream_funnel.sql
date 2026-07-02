INSERT INTO {{params.tgt}}
SELECT user_id, MATCH_ID() AS match_id
FROM {{params.src}}
MATCH (PARTITION BY user_id ORDER BY event_ts
  DEFINE land AS page = 'landing', buy AS page = 'checkout'
  PATTERN p AS (land buy));
