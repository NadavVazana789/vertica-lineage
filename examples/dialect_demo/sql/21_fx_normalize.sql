INSERT INTO {{params.tgt}}
SELECT r.customer_id, r.revenue * f.rate AS revenue_usd
FROM {{params.src}} r CROSS JOIN {{params.src2}} f;
