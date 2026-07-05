from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='trial_balance', dag_id='trial_balance',
    sql='sql/19_trial_balance.sql', params={'tgt': 'finance.trial_balance', 'src': 'finance.ledger'})
