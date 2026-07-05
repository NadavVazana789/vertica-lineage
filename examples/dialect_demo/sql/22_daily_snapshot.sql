INSERT INTO {{params.tgt_schema}}.{{params.tgt_table}}
SELECT customer_id, revenue_usd,
       NTILE(4) OVER (ORDER BY revenue_usd DESC) AS ntile
FROM {{params.src_schema}}.{{params.src_table}};
