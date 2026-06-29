"""Airflow DAG: warehouse build steps (staging inserts + swaps).

Each operator references a repo-root-relative .sql file that is collected
by vcl when the repo is built with --catalog catalog.snapshot.json.
"""
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op_customers = SQLExecuteQueryOperator(
    task_id="build_customers", dag_id="warehouse_build", sql="sql/01_customers.sql")

op_orders = SQLExecuteQueryOperator(
    task_id="build_orders", dag_id="warehouse_build", sql="sql/02_orders.sql")

op_order_items = SQLExecuteQueryOperator(
    task_id="build_order_items", dag_id="warehouse_build", sql="sql/03_order_items.sql")

op_daily_sales = SQLExecuteQueryOperator(
    task_id="build_daily_sales", dag_id="warehouse_build", sql="sql/04_daily_sales.sql")

op_customer_orders = SQLExecuteQueryOperator(
    task_id="build_customer_orders", dag_id="warehouse_build", sql="sql/05_customer_orders.sql")

op_top_orders = SQLExecuteQueryOperator(
    task_id="build_top_orders", dag_id="warehouse_build", sql="sql/06_top_orders.sql")
