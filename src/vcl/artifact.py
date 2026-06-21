from __future__ import annotations
import json
import duckdb
from vcl.model import Graph, BuildReport

_SCHEMA = """
CREATE TABLE tables (id VARCHAR, schema VARCHAR, name VARCHAR, kind VARCHAR,
                     is_staging BOOLEAN, is_source BOOLEAN, self_ref BOOLEAN, no_swap BOOLEAN);
CREATE TABLE columns (id VARCHAR, table_id VARCHAR, name VARCHAR, ordinal INTEGER,
                      data_type VARCHAR, recreate_sql VARCHAR, resolved BOOLEAN);
CREATE TABLE table_edges (src_table_id VARCHAR, dst_table_id VARCHAR, statement_id VARCHAR, transform_kind VARCHAR);
CREATE TABLE column_edges (src_column_id VARCHAR, dst_column_id VARCHAR, statement_id VARCHAR,
                           transform_kind VARCHAR, hop_sql VARCHAR);
CREATE TABLE build_meta (key VARCHAR, value VARCHAR);
"""

def write_artifact(graph: Graph, report: BuildReport, path: str) -> None:
    con = duckdb.connect(path)
    con.execute("BEGIN")
    con.execute(_SCHEMA)

    table_rows = [(t.id, t.schema, t.name, t.kind, t.is_staging, t.is_source, t.self_ref, t.no_swap)
                  for t in graph.tables.values()]
    if table_rows:
        con.executemany("INSERT INTO tables VALUES (?,?,?,?,?,?,?,?)", table_rows)

    column_rows = [(c.id, c.table_id, c.name, c.ordinal, c.data_type, c.recreate_sql, c.resolved)
                   for c in graph.columns.values()]
    if column_rows:
        con.executemany("INSERT INTO columns VALUES (?,?,?,?,?,?,?)", column_rows)

    table_edge_rows = [(e.src_table_id, e.dst_table_id, e.statement_id, e.transform_kind)
                       for e in graph.table_edges]
    if table_edge_rows:
        con.executemany("INSERT INTO table_edges VALUES (?,?,?,?)", table_edge_rows)

    column_edge_rows = [(e.src_column_id, e.dst_column_id, e.statement_id, e.transform_kind, e.hop_sql)
                        for e in graph.column_edges]
    if column_edge_rows:
        con.executemany("INSERT INTO column_edges VALUES (?,?,?,?,?)", column_edge_rows)

    meta_rows = [("report", json.dumps(report.__dict__)), ("timestamp", report.timestamp or "")]
    if meta_rows:
        con.executemany("INSERT INTO build_meta VALUES (?,?)", meta_rows)

    con.execute("COMMIT")
    con.close()

def read_tables(path: str) -> list[dict]:
    con = duckdb.connect(path, read_only=True)
    cols = [d[0] for d in con.execute("SELECT * FROM tables").description]
    return [dict(zip(cols, row)) for row in con.execute("SELECT * FROM tables").fetchall()]
