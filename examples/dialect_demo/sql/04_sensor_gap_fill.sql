INSERT INTO {{params.tgt}}
SELECT slice_ts, TS_FIRST_VALUE(reading_val) AS reading_val
FROM {{params.src}}
TIMESERIES slice_ts AS '1 minute' OVER (ORDER BY reading_ts);
