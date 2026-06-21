import duckdb
from vcl.model import Graph, BuildReport, Table, Column, ColumnEdge
from vcl.artifact import write_artifact

def test_write_and_read_back(tmp_path):
    g = Graph(
        tables={"dw.orders": Table(id="dw.orders", schema="dw", name="orders", is_staging=False)},
        columns={"dw.orders.total": Column(id="dw.orders.total", table_id="dw.orders", name="total", ordinal=1, recreate_sql="SELECT 1")},
        table_edges=[],
        column_edges=[ColumnEdge("a.b.c", "dw.orders.total", "stmt-0", "select", "SELECT 1")],
    )
    out = str(tmp_path / "art.duckdb")
    write_artifact(g, BuildReport(timestamp="t"), out)
    con = duckdb.connect(out, read_only=True)
    rows = con.execute("SELECT id, recreate_sql FROM columns").fetchall()
    assert ("dw.orders.total", "SELECT 1") in rows
    assert con.execute("SELECT count(*) FROM column_edges").fetchone()[0] == 1
