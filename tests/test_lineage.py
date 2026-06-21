import sqlglot
from vcl.model import Statement, Origin
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression
from vcl.lineage import build_statement_lineage

def _stmt(sql):
    return Statement(id="stmt-0", origin=Origin(file="x.sql"), raw_sql=sql, kind="data")

def _resolver():
    return SchemaResolver(primary=FakeCatalog({
        ("src_s", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)

def test_insert_select_star_edges_to_source_columns():
    sql = "INSERT INTO dw.orders_stg SELECT * FROM src_s.orders_raw"
    e = qualify_expression(sqlglot.parse_one(sql, read="vertica"), _resolver())
    lin = build_statement_lineage(_stmt(sql), e)
    assert lin.target == ("dw", "orders_stg")
    assert ("src_s.orders_raw" , "dw.orders_stg") == (lin.table_edges[0].src_table_id, lin.table_edges[0].dst_table_id)
    pairs = {(ce.src_column_id, ce.dst_column_id) for ce in lin.column_edges}
    assert ("src_s.orders_raw.order_id", "dw.orders_stg.order_id") in pairs
    assert ("src_s.orders_raw.amount", "dw.orders_stg.amount") in pairs
