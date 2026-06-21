import sqlglot
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression
from vcl.recreate import hop_sql

def _q(sql):
    r = SchemaResolver(primary=FakeCatalog({
        ("dw", "orders"): [ColumnDef("customer_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)
    return qualify_expression(sqlglot.parse_one(sql, read="vertica"), r)

def test_projection_pruned_keeps_context_trims_select():
    sql = ("SELECT customer_id, SUM(amount) AS total FROM dw.orders "
           "WHERE customer_id > 0 GROUP BY customer_id")
    out = hop_sql(_q(sql), "total").lower()
    assert "sum(" in out                       # the target column expression kept
    assert "where" in out and "> 0" in out     # predicate kept (not pruned)
    assert "group by" in out                   # grouping kept
    assert "customer_id," not in out.split("from")[0]  # other projection trimmed
