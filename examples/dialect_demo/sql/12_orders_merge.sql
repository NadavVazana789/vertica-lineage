MERGE INTO {{params.tgt}} t
USING (SELECT order_id, amount FROM {{params.src}}) s ON t.order_id = s.order_id
WHEN MATCHED THEN UPDATE SET amount = s.amount
WHEN NOT MATCHED THEN INSERT (order_id, amount) VALUES (s.order_id, s.amount);
