from pathlib import Path
from vcl.collector import collect, RawSqlUnit

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def test_collects_sql_files_and_dag_inline_sql():
    units = collect(str(FIX))
    sqls = [u.sql.strip().lower() for u in units]
    # from sql/build_orders.sql (two statements split on ;)
    assert any(s.startswith("insert into dw.orders_stg") for s in sqls)
    assert any(s.startswith("alter table dw.orders") for s in sqls)
    # from the DAG's SQLExecuteQueryOperator(sql=...)
    assert any(s.startswith("insert into dw.report_stg") for s in sqls)
    # origins are populated
    assert any(u.origin.file and u.origin.file.endswith("build_orders.sql") for u in units)
    assert any(u.origin.dag_id == "build_report" for u in units)
