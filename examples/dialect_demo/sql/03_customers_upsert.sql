INSERT INTO {{params.tgt_stg_schema}}.{{params.tgt_stg_table}}
SELECT customer_id, full_name, country
FROM {{params.src_schema}}.{{params.src_table}};

ALTER TABLE {{params.tgt_schema}}.{{params.tgt_table}}, {{params.tgt_stg_schema}}.{{params.tgt_stg_table}}
    RENAME TO {{params.tgt_stg_schema}}.{{params.tgt_stg_table}}, {{params.tgt_schema}}.{{params.tgt_table}};
