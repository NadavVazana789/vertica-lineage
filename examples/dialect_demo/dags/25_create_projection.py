from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='create_projection', dag_id='create_projection',
    sql='sql/25_create_projection.sql', params={'tgt': 'dba.orders_proj', 'src': 'sales.orders'})
