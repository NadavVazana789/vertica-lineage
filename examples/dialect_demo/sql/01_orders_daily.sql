INSERT INTO {{params.tgt}}
SELECT order_date, SUM(amount) AS amount
FROM {{params.src}}
GROUP BY order_date;
