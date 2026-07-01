from pathlib import Path
from vcl.collector import collect, RawSqlUnit

FIX = Path(__file__).parent / "fixtures" / "repo_min"
PARAMS_FIX = Path(__file__).parent / "fixtures" / "repo_params"


def test_collects_operator_sql_and_inline_dag_sql():
    units = collect(str(FIX))
    sqls = [u.sql.strip().lower() for u in units]
    # from sql/build_orders.sql via the build_orders operator
    assert any(s.startswith("insert into dw.orders_stg") for s in sqls)
    assert any(s.startswith("alter table dw.orders") for s in sqls)
    # from the inline build_report operator
    assert any(s.startswith("insert into dw.report_stg") for s in sqls)
    # operator-run .sql carries the file path origin
    assert any(u.origin.file and u.origin.file.endswith("build_orders.sql") for u in units)
    assert any(u.origin.dag_id == "build_report" for u in units)
    # standalone .sql is no longer collected on its own (no file-only origins)
    assert all(u.origin.dag_id is not None for u in units)


def test_two_operators_one_file_render_to_two_sqls():
    units = collect(str(PARAMS_FIX))
    rendered = [u.sql for u in units if u.unresolved_reason is None]
    assert any("insert into dw.a" in s.lower() and "src_x.raw" in s.lower() for s in rendered)
    assert any("insert into dw.b" in s.lower() and "src_y.raw" in s.lower() for s in rendered)
    # :date bind preserved verbatim
    assert all(":date" in s for s in rendered if "insert into dw.a" in s.lower())


def test_missing_param_key_flags_unresolved():
    units = collect(str(PARAMS_FIX))
    bad = [u for u in units if u.unresolved_reason]
    assert any("{{params.missing}}" in (u.unresolved_reason or "") for u in bad)


def test_missing_sql_file_flags_unresolved(tmp_path):
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "d.py").write_text(
        "from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator\n"
        "op = SQLExecuteQueryOperator(task_id='t', dag_id='d', sql='sql/nope.sql', params={})\n",
        encoding="utf-8")
    units = collect(str(tmp_path))
    assert any("sql file not found" in (u.unresolved_reason or "") for u in units)


def test_unparseable_py_flags_unresolved_and_keeps_going(tmp_path):
    # A syntactically broken .py (e.g. py2 print, a stray edit, a notebook-as-.py)
    # must NOT crash the whole build: it is flagged unresolved and other DAGs still collect.
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "broken.py").write_text(
        "def oops(:\n    print 'py2 syntax'\n", encoding="utf-8")
    (tmp_path / "dags" / "good.py").write_text(
        "from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator\n"
        "op = SQLExecuteQueryOperator(task_id='t', dag_id='d', "
        "sql='INSERT INTO dw.ok SELECT 1', params={})\n",
        encoding="utf-8")
    units = collect(str(tmp_path))  # must not raise
    # the broken file is reported, not silently dropped
    assert any("unparseable Python" in (u.unresolved_reason or "") for u in units)
    assert any("broken.py" in (u.unresolved_reason or "") for u in units)
    # the good DAG still yields its statement
    assert any("insert into dw.ok" in u.sql.lower() for u in units)


def test_undecodable_py_flags_unresolved(tmp_path):
    # A file that isn't valid UTF-8 (or has a null byte) must also be flagged, not crash.
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "bad_bytes.py").write_bytes(b"x = '\xff\xfe not utf8'\n")
    units = collect(str(tmp_path))  # must not raise
    assert any("unparseable Python" in (u.unresolved_reason or "") for u in units)
