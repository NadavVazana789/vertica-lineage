-- mart.top_orders: the single largest order per customer, using Vertica's
-- analytic LIMIT ... OVER (the dialect feature this compiler supports).
--
-- NOTE: this builds mart.top_orders_stg but intentionally does NOT swap it into
-- mart.top_orders. It therefore appears in the build-health "no_swap" list,
-- which is handy for exercising the Build-health panel.
INSERT INTO mart.top_orders_stg
SELECT
    order_id,
    customer_id,
    amount
FROM dw.orders
LIMIT 1 OVER (PARTITION BY customer_id ORDER BY amount DESC);
