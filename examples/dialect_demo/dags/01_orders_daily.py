from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='orders_daily', dag_id='orders_daily',
    sql='sql/01_orders_daily.sql', params={'tgt': 'sales.orders_daily', 'src': 'sales.orders_raw'})
