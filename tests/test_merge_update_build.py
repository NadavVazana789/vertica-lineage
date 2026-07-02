"""Regression: a bare-table MERGE / UPDATE...FROM must build without crashing.

Before the fix, assemble.py computed hop_sql(qualified, col) for every output
column, and hop_sql requires an exp.Select. MERGE / UPDATE...FROM lineage is
hand-built (no Select), so a bare-table source raised
`ValueError: hop_sql: no SELECT found in expression`, which propagated
uncaught out of assemble() and crashed the whole build. Subquery sources
(USING (SELECT ...)) only masked it by happening to contain a Select.
"""
import json

import duckdb

from vcl.cli import main

_SNAP = {
    "catalog_snapshot": {
        "version": 1,
        "tables": {
            "dw.orders": [
                {"name": "order_id", "data_type": "INT", "ordinal": 1},
                {"name": "amount", "data_type": "NUMERIC", "ordinal": 2},
                {"name": "country", "data_type": "VARCHAR", "ordinal": 3},
            ],
            "src.orders_delta": [
                {"name": "order_id", "data_type": "INT", "ordinal": 1},
                {"name": "amount", "data_type": "NUMERIC", "ordinal": 2},
            ],
            "src.customers": [
                {"name": "customer_id", "data_type": "INT", "ordinal": 1},
                {"name": "country", "data_type": "VARCHAR", "ordinal": 2},
            ],
        },
    }
}


def _repo(root, sql: str):
    (root / "dags").mkdir(parents=True)
    (root / "sql").mkdir()
    (root / "sql" / "b.sql").write_text(sql, encoding="utf-8")
    (root / "dags" / "b.py").write_text(
        "from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator\n"
        "op = SQLExecuteQueryOperator(task_id='b', dag_id='b', sql='sql/b.sql')\n",
        encoding="utf-8")
    (root / "catalog.snapshot.json").write_text(json.dumps(_SNAP), encoding="utf-8")


def _build(tmp_path, sql):
    repo = tmp_path / "repo"
    _repo(repo, sql)
    out = tmp_path / "o.duckdb"
    rc = main(["build", "--repo", str(repo), "--out", str(out),
               "--catalog", str(repo / "catalog.snapshot.json")])
    return rc, out


def _edge(con, src_id, dst_id):
    return con.execute(
        "SELECT count(*) FROM column_edges WHERE src_column_id=? AND dst_column_id=?",
        [src_id, dst_id]).fetchone()[0]


def test_bare_table_merge_builds_with_lineage(tmp_path):
    sql = (
        "MERGE INTO dw.orders t USING src.orders_delta s ON t.order_id = s.order_id "
        "WHEN MATCHED THEN UPDATE SET amount = s.amount "
        "WHEN NOT MATCHED THEN INSERT (order_id, amount) VALUES (s.order_id, s.amount);"
    )
    rc, out = _build(tmp_path, sql)
    assert rc == 0                                          # no crash
    con = duckdb.connect(str(out), read_only=True)
    try:
        # SET amount = s.amount  ->  edge src.orders_delta.amount -> dw.orders.amount
        assert _edge(con, "src.orders_delta.amount", "dw.orders.amount") >= 1
        rec = con.execute(
            "SELECT recreate_sql FROM columns WHERE id='dw.orders.amount'").fetchone()
        assert rec and rec[0] and "orders_delta" in rec[0].lower()
    finally:
        con.close()


def test_bare_table_update_from_builds_with_lineage(tmp_path):
    sql = (
        "UPDATE dw.orders t SET country = s.country "
        "FROM src.customers s WHERE t.order_id = s.customer_id;"
    )
    rc, out = _build(tmp_path, sql)
    assert rc == 0                                          # no crash
    con = duckdb.connect(str(out), read_only=True)
    try:
        assert _edge(con, "src.customers.country", "dw.orders.country") >= 1
        rec = con.execute(
            "SELECT recreate_sql FROM columns WHERE id='dw.orders.country'").fetchone()
        assert rec and rec[0] and "customers" in rec[0].lower()
    finally:
        con.close()
