-- dw.orders: pass through source orders + flag large orders.
INSERT INTO dw.orders_stg
SELECT
    order_id,
    customer_id,
    order_ts,
    amount,
    status,
    CASE WHEN amount >= 1000 THEN 1 ELSE 0 END AS is_large
FROM src_sales.orders_raw;

ALTER TABLE dw.orders, dw.orders_stg RENAME TO dw.orders_stg, dw.orders;
