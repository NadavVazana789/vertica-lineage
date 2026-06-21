from pathlib import Path
import sqlglot
import vcl.sql.dialect  # noqa: F401
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.assemble import assemble

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def _resolver():
    return SchemaResolver(primary=FakeCatalog({
        ("src_sales", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
        ("dw", "orders"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
        ("dw", "orders_stg"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)

def test_real_table_column_inlines_through_swap_to_src():
    g, _ = assemble(str(FIX), _resolver())
    # a column-level swap edge from staging -> real exists
    assert any(e.transform_kind == "swap"
               and e.src_column_id == "dw.orders_stg.amount"
               and e.dst_column_id == "dw.orders.amount"
               for e in g.column_edges)
    # the REAL table column's recreate_sql inlines through the stg builder to src
    col = g.columns["dw.orders.amount"]
    assert col.recreate_sql is not None
    out = col.recreate_sql.lower()
    assert "src_sales" in out            # reached source through the swap
    assert "orders_stg" in out           # stg builder preserved as a CTE
    sqlglot.parse_one(col.recreate_sql, read="vertica")  # valid SQL (raises if not)
