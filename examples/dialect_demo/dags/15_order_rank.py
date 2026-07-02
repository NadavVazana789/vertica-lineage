from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='order_rank', dag_id='order_rank',
    sql='sql/15_order_rank.sql', params={'tgt_schema': 'sales', 'tgt_table': 'order_rank', 'src_schema': 'sales', 'src_table': 'orders'})
