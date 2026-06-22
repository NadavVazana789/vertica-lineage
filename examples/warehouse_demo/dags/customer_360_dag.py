r"""Airflow DAG: build mart.customer_360 via a staging swap.

This is the deepest chain in the demo. Its lineage fans in across the whole
warehouse:

    src_sales.customers_raw -> dw.customers ---\
                                                dw.customer_orders -> mart.customer_360
    src_sales.orders_raw    -> dw.orders -----/                          ^
    src_web.sessions_raw \                                              /
    src_web.events_raw    -> dw.web_sessions --------------------------/

Both the INSERT and the swap ALTER live in one sql= block (split on ';').
"""
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

build_customer_360 = SQLExecuteQueryOperator(
    task_id="build_customer_360",
    dag_id="customer_marts",
    sql="""
        INSERT INTO mart.customer_360_stg
        SELECT
            co.customer_id,
            co.full_name,
            co.country,
            co.lifetime_value,
            co.order_count,
            COUNT(ws.session_id) AS session_count
        FROM dw.customer_orders co
        LEFT JOIN dw.web_sessions ws ON co.customer_id = ws.customer_id
        GROUP BY co.customer_id, co.full_name, co.country, co.lifetime_value, co.order_count;

        ALTER TABLE mart.customer_360, mart.customer_360_stg
            RENAME TO mart.customer_360_stg, mart.customer_360;
    """,
)
