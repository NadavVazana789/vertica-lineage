"""Airflow DAG: build dw.web_sessions directly (no staging swap).

The compiler reads the literal ``sql=`` of each SQLExecuteQueryOperator, so the
lineage is picked up exactly as if it were a .sql file, but tagged with this
dag_id / task_id in the build report.
"""
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

build_web_sessions = SQLExecuteQueryOperator(
    task_id="build_web_sessions",
    dag_id="web_marts",
    sql="""
        INSERT INTO dw.web_sessions
        SELECT
            s.session_id,
            s.customer_id,
            s.device,
            COUNT(e.event_id) AS event_count,
            s.started_ts
        FROM src_web.sessions_raw s
        JOIN src_web.events_raw e ON s.session_id = e.session_id
        GROUP BY s.session_id, s.customer_id, s.device, s.started_ts;
    """,
)
