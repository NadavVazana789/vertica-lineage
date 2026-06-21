import sqlglot
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression, StarUnresolved
import pytest

def _resolver():
    primary = FakeCatalog({("src_s", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)]})
    return SchemaResolver(primary=primary, fallback=None)

def test_star_expands_to_explicit_columns():
    e = sqlglot.parse_one("SELECT * FROM src_s.orders_raw", read="vertica")
    out = qualify_expression(e, _resolver()).sql(dialect="vertica").lower()
    assert "order_id" in out and "amount" in out
    assert "*" not in out

def test_star_unresolved_raises():
    e = sqlglot.parse_one("SELECT * FROM src_s.unknown", read="vertica")
    with pytest.raises(StarUnresolved):
        qualify_expression(e, _resolver())
