from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='sensor_interpolate', dag_id='sensor_interpolate',
    sql='sql/05_sensor_interpolate.sql', params={'tgt_schema': 'metrics', 'tgt_table': 'sensor_joined', 'src_schema': 'iot', 'src_table': 'readings_raw', 'src2_schema': 'iot', 'src2_table': 'thresholds'})
