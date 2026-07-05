from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

# Same .sql, two operators, different params -> two SQLs (dw.a and dw.b).
a = SQLExecuteQueryOperator(
    task_id="build_a", dag_id="ab",
    sql="sql/build.sql", params={"target": "dw.a", "src": "src_x.raw"})
b = SQLExecuteQueryOperator(
    task_id="build_b", dag_id="ab",
    sql="sql/build.sql", params={"target": "dw.b", "src": "src_y.raw"})

# References a param key it does not supply -> unresolved.
bad = SQLExecuteQueryOperator(
    task_id="build_bad", dag_id="ab",
    sql="sql/bad.sql", params={"target": "dw.c"})
