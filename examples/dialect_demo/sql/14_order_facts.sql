INSERT INTO {{params.tgt}}
WITH joined AS (
  SELECT o.order_id, o.customer_id, o.amount
  FROM {{params.src}} o JOIN {{params.src2}} c ON o.customer_id = c.customer_id)
SELECT order_id, customer_id, amount FROM joined;
