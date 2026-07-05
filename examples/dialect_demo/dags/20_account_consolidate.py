from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='account_consolidate', dag_id='account_consolidate',
    sql='sql/20_account_consolidate.sql', params={'tgt_schema': 'finance', 'tgt_table': 'accounts', 'src_schema': 'finance', 'src_table': 'accounts_us', 'src2_schema': 'finance', 'src2_table': 'accounts_eu'})
