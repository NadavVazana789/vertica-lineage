from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='order_facts', dag_id='order_facts',
    sql='sql/14_order_facts.sql', params={'tgt': 'sales.order_facts', 'src': 'sales.orders', 'src2': 'sales.customers'})
