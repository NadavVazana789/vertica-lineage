-- dw.daily_sales: aggregate dw.orders by day.
-- Multi-hop lineage: src_sales.orders_raw -> dw.orders -> dw.daily_sales.
INSERT INTO dw.daily_sales_stg
SELECT
    CAST(order_ts AS DATE) AS order_date,
    COUNT(*)               AS order_count,
    SUM(amount)            AS total_amount,
    AVG(amount)            AS avg_amount
FROM dw.orders
GROUP BY CAST(order_ts AS DATE);

ALTER TABLE dw.daily_sales, dw.daily_sales_stg RENAME TO dw.daily_sales_stg, dw.daily_sales;
