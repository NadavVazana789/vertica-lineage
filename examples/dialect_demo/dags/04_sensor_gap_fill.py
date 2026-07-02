from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='sensor_gap_fill', dag_id='sensor_gap_fill',
    sql='sql/04_sensor_gap_fill.sql', params={'tgt': 'metrics.sensor_gap_filled', 'src': 'iot.readings_raw'})
