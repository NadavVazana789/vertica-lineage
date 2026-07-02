INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT view_date, COUNT(hit_id) AS views
FROM {{params.src_schema}}.{{params.src_table}}
GROUP BY view_date;
