-- ============================================================================
-- Demo warehouse DDL (Vertica syntax).
-- Schemas:
--   src_sales, src_web  -> source systems (treated as lineage leaves)
--   dw                  -> cleaned/conformed warehouse tables
--   mart                -> reporting marts
-- *_stg tables are staging. The ETL builds the _stg copy then swaps it into
-- the real table with ALTER TABLE a, a_stg RENAME TO a_stg, a.
-- ============================================================================

-- ---- Sources -------------------------------------------------------------
CREATE TABLE src_sales.customers_raw (
    customer_id INT,
    full_name   VARCHAR(200),
    email       VARCHAR(200),
    country     VARCHAR(2),
    signup_date DATE
);

CREATE TABLE src_sales.orders_raw (
    order_id    INT,
    customer_id INT,
    order_ts    TIMESTAMP,
    amount      NUMERIC(12,2),
    status      VARCHAR(20)
);

CREATE TABLE src_sales.line_items_raw (
    line_id     INT,
    order_id    INT,
    product_id  INT,
    qty         INT,
    unit_price  NUMERIC(12,2)
);

CREATE TABLE src_web.events_raw (
    event_id    INT,
    session_id  INT,
    customer_id INT,
    event_ts    TIMESTAMP,
    event_type  VARCHAR(40),
    url         VARCHAR(500)
);

CREATE TABLE src_web.sessions_raw (
    session_id  INT,
    customer_id INT,
    started_ts  TIMESTAMP,
    ended_ts    TIMESTAMP,
    device      VARCHAR(40)
);

-- ---- Warehouse (dw) ------------------------------------------------------
CREATE TABLE dw.customers (
    customer_id INT,
    full_name   VARCHAR(200),
    email       VARCHAR(200),
    country     VARCHAR(2),
    region      VARCHAR(10),
    signup_date DATE
);
CREATE TABLE dw.customers_stg (
    customer_id INT,
    full_name   VARCHAR(200),
    email       VARCHAR(200),
    country     VARCHAR(2),
    region      VARCHAR(10),
    signup_date DATE
);

CREATE TABLE dw.orders (
    order_id    INT,
    customer_id INT,
    order_ts    TIMESTAMP,
    amount      NUMERIC(12,2),
    status      VARCHAR(20),
    is_large    INT
);
CREATE TABLE dw.orders_stg (
    order_id    INT,
    customer_id INT,
    order_ts    TIMESTAMP,
    amount      NUMERIC(12,2),
    status      VARCHAR(20),
    is_large    INT
);

CREATE TABLE dw.order_items (
    line_id    INT,
    order_id   INT,
    product_id INT,
    qty        INT,
    unit_price NUMERIC(12,2),
    line_total NUMERIC(14,2)
);
CREATE TABLE dw.order_items_stg (
    line_id    INT,
    order_id   INT,
    product_id INT,
    qty        INT,
    unit_price NUMERIC(12,2),
    line_total NUMERIC(14,2)
);

CREATE TABLE dw.daily_sales (
    order_date   DATE,
    order_count  INT,
    total_amount NUMERIC(16,2),
    avg_amount   NUMERIC(16,2)
);
CREATE TABLE dw.daily_sales_stg (
    order_date   DATE,
    order_count  INT,
    total_amount NUMERIC(16,2),
    avg_amount   NUMERIC(16,2)
);

CREATE TABLE dw.customer_orders (
    customer_id    INT,
    full_name      VARCHAR(200),
    country        VARCHAR(2),
    order_count    INT,
    lifetime_value NUMERIC(16,2)
);
CREATE TABLE dw.customer_orders_stg (
    customer_id    INT,
    full_name      VARCHAR(200),
    country        VARCHAR(2),
    order_count    INT,
    lifetime_value NUMERIC(16,2)
);

-- Built directly (no staging swap) by an Airflow DAG.
CREATE TABLE dw.web_sessions (
    session_id  INT,
    customer_id INT,
    device      VARCHAR(40),
    event_count INT,
    started_ts  TIMESTAMP
);

-- ---- Marts ---------------------------------------------------------------
CREATE TABLE mart.customer_360 (
    customer_id    INT,
    full_name      VARCHAR(200),
    country        VARCHAR(2),
    lifetime_value NUMERIC(16,2),
    order_count    INT,
    session_count  INT
);
CREATE TABLE mart.customer_360_stg (
    customer_id    INT,
    full_name      VARCHAR(200),
    country        VARCHAR(2),
    lifetime_value NUMERIC(16,2),
    order_count    INT,
    session_count  INT
);

CREATE TABLE mart.top_orders (
    order_id    INT,
    customer_id INT,
    amount      NUMERIC(12,2)
);
-- NOTE: top_orders_stg is built but intentionally NEVER swapped, so it shows up
-- in the build-health "no_swap" list.
CREATE TABLE mart.top_orders_stg (
    order_id    INT,
    customer_id INT,
    amount      NUMERIC(12,2)
);
