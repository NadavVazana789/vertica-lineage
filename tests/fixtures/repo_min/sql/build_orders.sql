INSERT INTO dw.orders_stg SELECT * FROM src_sales.orders_raw;
ALTER TABLE dw.orders, dw.orders_stg RENAME TO dw.orders_stg, dw.orders;
