-- dw.order_items: compute a line_total from two source columns (qty * unit_price).
-- line_total has TWO upstream parents, which is useful for testing the column view.
INSERT INTO dw.order_items_stg
SELECT
    line_id,
    order_id,
    product_id,
    qty,
    unit_price,
    qty * unit_price AS line_total
FROM src_sales.line_items_raw;

ALTER TABLE dw.order_items, dw.order_items_stg RENAME TO dw.order_items_stg, dw.order_items;
