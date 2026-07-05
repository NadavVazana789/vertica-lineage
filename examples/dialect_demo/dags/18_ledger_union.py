from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='ledger_union', dag_id='ledger_union',
    sql='sql/18_ledger_union.sql', params={'tgt_schema': 'finance', 'tgt_table': 'all_postings', 'src_schema': 'finance', 'src_table': 'postings_2023', 'src2_schema': 'finance', 'src2_table': 'postings_2024'})
