from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='page_views_daily', dag_id='page_views_daily',
    sql='sql/02_page_views_daily.sql', params={'tgt_schema': 'web', 'tgt_table': 'page_views_daily', 'src_schema': 'web', 'src_table': 'page_hits'})
