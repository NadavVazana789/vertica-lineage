from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='orders_merge', dag_id='orders_merge',
    sql='sql/12_orders_merge.sql', params={'tgt': 'sales.orders', 'src': 'sales.orders_delta'})
