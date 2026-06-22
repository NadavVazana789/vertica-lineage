-- dw.customer_orders: join conformed customers to conformed orders and aggregate.
-- Exercises a JOIN + GROUP BY, and lineage that fans in from two dw tables.
INSERT INTO dw.customer_orders_stg
SELECT
    c.customer_id,
    c.full_name,
    c.country,
    COUNT(o.order_id) AS order_count,
    SUM(o.amount)     AS lifetime_value
FROM dw.customers c
JOIN dw.orders o ON c.customer_id = o.customer_id
GROUP BY c.customer_id, c.full_name, c.country;

ALTER TABLE dw.customer_orders, dw.customer_orders_stg
    RENAME TO dw.customer_orders_stg, dw.customer_orders;
