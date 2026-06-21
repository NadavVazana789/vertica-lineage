from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

build = SQLExecuteQueryOperator(
    task_id="build_report",
    dag_id="build_report",
    sql="""
        INSERT INTO dw.report_stg
        SELECT o.order_id, SUM(o.amount) AS total
        FROM dw.orders o
        GROUP BY o.order_id;
    """,
)
