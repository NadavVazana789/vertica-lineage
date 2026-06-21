from vcl.schema import ColumnDef, FakeCatalog, DdlCatalog, SchemaResolver

def test_fake_catalog_and_resolution_order():
    primary = FakeCatalog({("dw", "orders"): [ColumnDef("order_id", "INT", 1)]})
    fallback = FakeCatalog({("src_s", "raw"): [ColumnDef("x", "INT", 1)]})
    r = SchemaResolver(primary=primary, fallback=fallback)
    assert [c.name for c in r.resolve("dw", "orders")] == ["order_id"]
    assert [c.name for c in r.resolve("src_s", "raw")] == ["x"]   # via fallback
    assert r.resolve("dw", "missing") is None

def test_ddl_catalog_parses_create_table():
    ddl = "CREATE TABLE src_s.raw (a INT, b VARCHAR(10))"
    cat = DdlCatalog.from_sql_texts([ddl])
    cols = cat.columns("src_s", "raw")
    assert [c.name for c in cols] == ["a", "b"]
    assert cols[0].ordinal == 1
