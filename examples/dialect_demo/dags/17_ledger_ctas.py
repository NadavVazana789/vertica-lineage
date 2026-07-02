from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='ledger_ctas', dag_id='ledger_ctas',
    sql='sql/17_ledger_ctas.sql', params={'tgt': 'finance.ledger', 'src': 'finance.postings'})
