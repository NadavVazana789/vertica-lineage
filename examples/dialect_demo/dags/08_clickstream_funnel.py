from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='clickstream_funnel', dag_id='clickstream_funnel',
    sql='sql/08_clickstream_funnel.sql', params={'tgt': 'analytics.clickstream_funnel', 'src': 'web.clicks'})
