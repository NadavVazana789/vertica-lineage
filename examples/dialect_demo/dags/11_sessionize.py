from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='sessionize', dag_id='sessionize',
    sql='sql/11_sessionize.sql', params={'tgt_schema': 'analytics', 'tgt_table': 'sessions', 'src_schema': 'web', 'src_table': 'clicks'})
