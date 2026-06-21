CREATE TABLE src_sales.orders_raw (order_id INT, amount INT);
CREATE TABLE dw.orders (order_id INT, amount INT);
CREATE TABLE dw.orders_stg (order_id INT, amount INT);
CREATE TABLE dw.report (order_id INT, total INT);
CREATE TABLE dw.report_stg (order_id INT, total INT);
