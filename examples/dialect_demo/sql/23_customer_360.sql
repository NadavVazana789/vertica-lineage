INSERT INTO {{params.tgt}}
SELECT c.customer_id, c.country, r.revenue_usd
FROM {{params.src}} c LEFT JOIN {{params.src2}} r ON c.customer_id = r.customer_id;
