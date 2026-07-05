from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='customers_upsert', dag_id='customers_upsert',
    sql='sql/03_customers_upsert.sql', params={'tgt_schema': 'sales', 'tgt_table': 'customers', 'tgt_stg_schema': 'sales', 'tgt_stg_table': 'customers_stg', 'src_schema': 'sales', 'src_table': 'customers_raw'})
