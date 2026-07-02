from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='sensor_delta', dag_id='sensor_delta',
    sql='sql/07_sensor_delta.sql', params={'tgt_schema': 'metrics', 'tgt_table': 'sensor_delta', 'src_schema': 'iot', 'src_table': 'readings_raw'})
