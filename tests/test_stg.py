from vcl.stg import is_rename_swap, parse_swap, swap_edges, validate_swaps

def test_is_rename_swap():
    assert is_rename_swap("ALTER TABLE dw.a, dw.a_stg RENAME TO dw.a_stg, dw.a") is True
    assert is_rename_swap("INSERT INTO dw.a SELECT 1") is False

def test_parse_swap_pairs():
    pairs = set(parse_swap("ALTER TABLE dw.orders, dw.orders_stg RENAME TO dw.orders_stg, dw.orders"))
    assert ("dw.orders", "dw.orders_stg") in pairs
    assert ("dw.orders_stg", "dw.orders") in pairs

def test_swap_edges_only_from_staging():
    edges = swap_edges([("dw.orders", "dw.orders_stg"), ("dw.orders_stg", "dw.orders")])
    ids = {(e.src_table_id, e.dst_table_id, e.transform_kind) for e in edges}
    assert ("dw.orders_stg", "dw.orders", "swap") in ids
    assert all(not (s == "dw.orders" and d == "dw.orders_stg") for s, d, _ in ids)

def test_validate_swaps_flags_missing():
    missing = validate_swaps({"dw.a_stg", "dw.b_stg"}, [("dw.a_stg", "dw.a")])
    assert missing == ["dw.b_stg"]
