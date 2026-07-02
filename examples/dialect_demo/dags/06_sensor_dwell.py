from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='sensor_dwell', dag_id='sensor_dwell',
    sql='sql/06_sensor_dwell.sql', params={'tgt': 'metrics.sensor_dwell', 'src': 'iot.readings_raw'})
