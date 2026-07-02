from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='orders_enrich', dag_id='orders_enrich',
    sql='sql/13_orders_enrich.sql', params={'tgt_schema': 'sales', 'tgt_table': 'orders', 'src_schema': 'sales', 'src_table': 'customers'})
