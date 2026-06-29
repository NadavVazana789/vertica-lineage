from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator
op = SQLExecuteQueryOperator(task_id='build', dag_id='scale', sql='sql/build.sql')
