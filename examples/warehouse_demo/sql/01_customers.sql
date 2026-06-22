-- dw.customers: clean source customers + derive a region bucket from country.
INSERT INTO dw.customers_stg
SELECT
    customer_id,
    full_name,
    email,
    country,
    CASE
        WHEN country IN ('US', 'CA', 'MX') THEN 'NA'
        WHEN country IN ('GB', 'FR', 'DE', 'ES', 'IT') THEN 'EU'
        ELSE 'ROW'
    END AS region,
    signup_date
FROM src_sales.customers_raw;

ALTER TABLE dw.customers, dw.customers_stg RENAME TO dw.customers_stg, dw.customers;
