from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='clickstream_funnel_q', dag_id='clickstream_funnel_q',
    sql='sql/09_clickstream_funnel_q.sql', params={'tgt_schema': 'analytics', 'tgt_table': 'clickstream_funnel_q', 'src_schema': 'web', 'src_table': 'clicks'})
