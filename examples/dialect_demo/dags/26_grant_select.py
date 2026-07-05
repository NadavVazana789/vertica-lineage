from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='grant_select', dag_id='grant_select',
    sql='sql/26_grant_select.sql', params={'tgt': 'sales.orders'})
