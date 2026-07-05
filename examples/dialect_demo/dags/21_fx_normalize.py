from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='fx_normalize', dag_id='fx_normalize',
    sql='sql/21_fx_normalize.sql', params={'tgt': 'finance.revenue_usd', 'src': 'sales.revenue', 'src2': 'finance.fx_rates'})
