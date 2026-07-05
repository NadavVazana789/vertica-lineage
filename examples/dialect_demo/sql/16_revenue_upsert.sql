INSERT INTO {{params.tgt_stg}}
SELECT customer_id, SUM(amount) AS revenue
FROM {{params.src}} GROUP BY customer_id;

ALTER TABLE {{params.tgt}}, {{params.tgt_stg}}
    RENAME TO {{params.tgt_stg}}, {{params.tgt}};
