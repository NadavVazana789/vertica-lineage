from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='daily_snapshot', dag_id='daily_snapshot',
    sql='sql/22_daily_snapshot.sql', params={'tgt_schema': 'finance', 'tgt_table': 'revenue_snapshot', 'src_schema': 'finance', 'src_table': 'revenue_usd'})
