CREATE TABLE {{params.tgt_schema}}.{{params.tgt_table}} AS
SELECT account_id, amount FROM {{params.src_schema}}.{{params.src_table}}
UNION ALL
SELECT account_id, amount FROM {{params.src2_schema}}.{{params.src2_table}};
