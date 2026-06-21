from vcl.model import (
    is_staging_name, base_name, table_id, column_id, is_source_schema,
    Table, Column, ColumnEdge, Graph, BuildReport,
)

def test_staging_and_base_name():
    assert is_staging_name("orders_stg") is True
    assert is_staging_name("orders") is False
    assert base_name("orders_stg") == "orders"
    assert base_name("orders") == "orders"

def test_ids_lowercased():
    assert table_id("DW", "Orders") == "dw.orders"
    assert column_id("DW", "Orders", "Amount") == "dw.orders.amount"

def test_source_schema():
    assert is_source_schema("src_sales") is True
    assert is_source_schema("dw") is False

def test_graph_holds_nodes():
    t = Table(id="dw.orders", schema="dw", name="orders")
    g = Graph(tables={t.id: t}, columns={}, table_edges=[], column_edges=[])
    assert g.tables["dw.orders"].name == "orders"
    assert BuildReport().unresolved == []
