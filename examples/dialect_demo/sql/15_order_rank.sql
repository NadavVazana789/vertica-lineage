INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT customer_id, amount,
       RANK() OVER (PARTITION BY customer_id ORDER BY amount DESC) AS rnk
FROM {{params.src_schema}}.{{params.src_table}};
