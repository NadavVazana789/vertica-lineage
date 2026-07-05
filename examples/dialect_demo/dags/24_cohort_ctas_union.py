from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='cohort_ctas_union', dag_id='cohort_ctas_union',
    sql='sql/24_cohort_ctas_union.sql', params={'tgt_schema': 'mart', 'tgt_table': 'cohorts', 'src_schema': 'mart', 'src_table': 'cohorts_new', 'src2_schema': 'mart', 'src2_table': 'cohorts_returning'})
