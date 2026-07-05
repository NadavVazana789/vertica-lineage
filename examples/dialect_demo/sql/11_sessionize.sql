INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT user_id, event_ts,
       ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY event_ts) AS seq
FROM {{params.src_schema}}.{{params.src_table}};
