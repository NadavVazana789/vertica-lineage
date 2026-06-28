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

def test_snapshot_catalog_from_obj_resolves_columns():
    from vcl.schema import SnapshotCatalog
    obj = {"catalog_snapshot": {"version": 1, "tables": {
        "dw.orders": [
            {"name": "order_id", "data_type": "BIGINT", "ordinal": 1},
            {"name": "amount", "data_type": "INT", "ordinal": 2},
        ],
    }}}
    cat = SnapshotCatalog.from_obj(obj)
    cols = cat.columns("dw", "orders")
    assert [c.name for c in cols] == ["order_id", "amount"]
    assert cols[0].data_type == "BIGINT"
    assert cols[0].ordinal == 1
    assert cat.columns("dw", "missing") is None
    # keyed via table_id (case-insensitive)
    assert cat.columns("DW", "Orders") is not None
