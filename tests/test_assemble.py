from pathlib import Path
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.assemble import assemble

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def _resolver():
    return SchemaResolver(primary=FakeCatalog({
        ("src_sales", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
        ("dw", "orders"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
        ("dw", "orders_stg"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)

def test_assemble_builds_graph_with_swap_and_staging():
    g, report = assemble(str(FIX), _resolver())
    assert "dw.orders_stg" in g.tables
    assert g.tables["dw.orders_stg"].is_staging is True
    assert g.tables["src_sales.orders_raw"].is_source is True
    # swap edge connects stg -> real
    assert any(e.transform_kind == "swap" and e.src_table_id == "dw.orders_stg"
               and e.dst_table_id == "dw.orders" for e in g.table_edges)
    # src -> stg edge exists (verbatim, not rewritten)
    assert any(e.src_table_id == "src_sales.orders_raw" and e.dst_table_id == "dw.orders_stg"
               for e in g.table_edges)
