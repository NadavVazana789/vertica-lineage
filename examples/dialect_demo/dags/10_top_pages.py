from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='top_pages', dag_id='top_pages',
    sql='sql/10_top_pages.sql', params={'tgt': 'analytics.top_pages', 'src': 'web.page_hits_daily'})
