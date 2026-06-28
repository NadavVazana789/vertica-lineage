# tests/test_parse.py
from vcl.collector import RawSqlUnit
from vcl.model import Origin
from vcl.sql.parse import parse_unit

def _u(sql): return RawSqlUnit(sql=sql, origin=Origin(file="x.sql"), seq=0)

def test_insert_select_is_data():
    p = parse_unit(_u("INSERT INTO dw.a SELECT * FROM src_s.b"))
    assert p.statement.kind == "data"
    assert p.statement.parse_status == "ok"
    assert p.expression is not None

def test_rename_is_plumbing():
    p = parse_unit(_u("ALTER TABLE dw.a, dw.a_stg RENAME TO dw.a_stg, dw.a"))
    assert p.statement.kind == "plumbing"

def test_truncate_is_plumbing():
    assert parse_unit(_u("TRUNCATE TABLE dw.a_stg")).statement.kind == "plumbing"

def test_unparseable_is_unresolved():
    p = parse_unit(_u("INSERT INTO dw.a SELECT FROM WHERE GARBAGE ("))
    assert p.statement.parse_status == "unresolved"
    assert p.expression is None
    assert p.statement.error

def test_parse_unit_short_circuits_on_unresolved_reason():
    from vcl.collector import RawSqlUnit
    from vcl.model import Origin
    from vcl.sql.parse import parse_unit
    unit = RawSqlUnit(sql="INSERT INTO {{params.x}} SELECT 1",
                      origin=Origin(file="sql/a.sql", dag_id="d", task_id="t"),
                      seq=0,
                      unresolved_reason="unresolved param(s) {{params.x}} (file=sql/a.sql, dag=d, task=t)")
    p = parse_unit(unit)
    assert p.expression is None
    assert p.statement.parse_status == "unresolved"
    assert p.statement.error == unit.unresolved_reason
    assert p.statement.kind == "plumbing"
