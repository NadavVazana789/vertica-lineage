UPDATE {{params.tgt_schema}}.{{params.tgt_table}} t
SET country = s.country
FROM (SELECT customer_id, country FROM {{params.src_schema}}.{{params.src_table}}) s
WHERE t.order_id = s.customer_id;
