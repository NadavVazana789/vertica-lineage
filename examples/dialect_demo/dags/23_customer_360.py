from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='customer_360', dag_id='customer_360',
    sql='sql/23_customer_360.sql', params={'tgt': 'mart.customer_360', 'src': 'sales.customers', 'src2': 'finance.revenue_usd'})
