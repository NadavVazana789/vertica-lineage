INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT reading_ts,
       reading_val - LAG(reading_val) OVER (ORDER BY reading_ts) AS delta_val
FROM {{params.src_schema}}.{{params.src_table}};
