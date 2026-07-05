INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT r.reading_ts, r.reading_val, t.threshold
FROM {{params.src_schema}}.{{params.src_table}} r
FULL OUTER JOIN {{params.src2_schema}}.{{params.src2_table}} t
  ON r.reading_ts INTERPOLATE PREVIOUS VALUE t.threshold_ts;
