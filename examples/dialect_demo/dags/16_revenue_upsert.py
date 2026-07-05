from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='revenue_upsert', dag_id='revenue_upsert',
    sql='sql/16_revenue_upsert.sql', params={'tgt': 'sales.revenue', 'tgt_stg': 'sales.revenue_stg', 'src': 'sales.order_facts'})
