INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT user_id, EVENT_NAME() AS event_name
FROM {{params.src_schema}}.{{params.src_table}}
MATCH (PARTITION BY user_id ORDER BY event_ts
  DEFINE land AS page = 'landing', mid AS page = 'browse', buy AS page = 'checkout'
  PATTERN p AS (land mid* buy));
