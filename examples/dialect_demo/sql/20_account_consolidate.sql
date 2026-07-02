INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT account_id, name FROM {{params.src_schema}}.{{params.src_table}}
UNION
SELECT account_id, name FROM {{params.src2_schema}}.{{params.src2_table}};
