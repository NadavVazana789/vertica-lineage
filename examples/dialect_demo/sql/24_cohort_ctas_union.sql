CREATE TABLE {{params.tgt_schema}}.{{params.tgt_table}} AS
SELECT customer_id, cohort FROM {{params.src_schema}}.{{params.src_table}}
UNION ALL
SELECT customer_id, cohort FROM {{params.src2_schema}}.{{params.src2_table}};
