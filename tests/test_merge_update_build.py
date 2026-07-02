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
import sqlglot
from sqlglot import exp

import vcl.sql.dialect  # noqa: F401 — registers "vertica" dialect
from vcl.cli import main


def _no_dangling_alias(recreate_sql: str) -> bool:
    """Every column's table-qualifier in the recreate SQL is a defined table or
    CTE alias — i.e. the synthesized SQL never references an undefined alias.
    """
    tree = sqlglot.parse_one(recreate_sql, read="vertica")
    defined = {c.alias for c in tree.find_all(exp.CTE)}
    defined |= {t.alias or t.name for t in tree.find_all(exp.Table)}
    used = {c.table for c in tree.find_all(exp.Column) if c.table}
    return used <= defined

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


def test_multi_table_update_from_join_attributes_all_sources(tmp_path):
    # UPDATE...FROM with a JOIN: both source tables must contribute lineage, and
    # the recreate SQL must not reference an undefined alias (the join table is
    # nested inside the `from` node, not top-level `joins`).
    sql = (
        "UPDATE dw.orders t SET amount = s.amount + c.customer_id "
        "FROM src.orders_delta s JOIN src.customers c ON s.order_id = c.customer_id "
        "WHERE t.order_id = s.order_id;"
    )
    rc, out = _build(tmp_path, sql)
    assert rc == 0
    con = duckdb.connect(str(out), read_only=True)
    try:
        assert _edge(con, "src.orders_delta.amount", "dw.orders.amount") >= 1
        assert _edge(con, "src.customers.customer_id", "dw.orders.amount") >= 1
        rec = con.execute(
            "SELECT recreate_sql FROM columns WHERE id='dw.orders.amount'").fetchone()
        assert rec and rec[0]
        assert _no_dangling_alias(rec[0]), rec[0]
    finally:
        con.close()


def test_accumulator_update_keeps_resolved_source_in_recreate(tmp_path):
    # SET amount = t.amount + s.amount: the target self-ref (t) is dropped, but the
    # resolved source (s -> src.orders_delta) must be preserved in the recreate SQL
    # with its FROM — only the unresolved qualifier is stripped, not all of them.
    sql = (
        "UPDATE dw.orders t SET amount = t.amount + s.amount "
        "FROM src.orders_delta s WHERE t.order_id = s.order_id;"
    )
    rc, out = _build(tmp_path, sql)
    assert rc == 0
    con = duckdb.connect(str(out), read_only=True)
    try:
        assert _edge(con, "src.orders_delta.amount", "dw.orders.amount") >= 1
        rec = con.execute(
            "SELECT recreate_sql FROM columns WHERE id='dw.orders.amount'").fetchone()
        assert rec and rec[0]
        assert _no_dangling_alias(rec[0]), rec[0]
        assert "orders_delta" in rec[0].lower()      # resolved source preserved
    finally:
        con.close()


def test_subquery_source_merge_recreate_has_no_dangling_alias(tmp_path):
    # A subquery-source MERGE can't resolve the subquery alias to base tables;
    # the recreate SQL must still not reference an undefined alias.
    sql = (
        "MERGE INTO dw.orders t "
        "USING (SELECT order_id, amount FROM src.orders_delta) s "
        "ON t.order_id = s.order_id "
        "WHEN MATCHED THEN UPDATE SET amount = s.amount;"
    )
    rc, out = _build(tmp_path, sql)
    assert rc == 0
    con = duckdb.connect(str(out), read_only=True)
    try:
        rec = con.execute(
            "SELECT recreate_sql FROM columns WHERE id='dw.orders.amount'").fetchone()
        assert rec and rec[0]
        assert _no_dangling_alias(rec[0]), rec[0]
    finally:
        con.close()
