from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

# Runs the orders staging insert + the rename swap (DML/plumbing only — no DDL).
build = SQLExecuteQueryOperator(
    task_id="build_orders", dag_id="build_orders", sql="sql/build_orders.sql")
