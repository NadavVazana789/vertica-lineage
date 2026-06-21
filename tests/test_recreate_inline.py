from vcl.recreate import inline_sql, Hop


def test_inline_composes_ctes_to_src_and_preserves_stg_names():
    hops = {
        "dw.report.total": Hop("dw.report", "SELECT total FROM dw.orders_stg", ["dw.orders_stg.total"]),
        "dw.orders_stg.total": Hop("dw.orders_stg", "SELECT SUM(amount) AS total FROM src_s.raw", ["src_s.raw.amount"]),
    }
    def producer(col): return hops.get(col)
    def is_leaf(col): return col.startswith("src_s.")
    out = inline_sql("dw.report.total", producer, is_leaf).lower()
    assert "with" in out
    assert "orders_stg" in out          # stg name preserved as a CTE
    assert "src_s.raw" in out           # inlined down to src
    assert "/* cycle" not in out


def test_inline_cuts_cycle():
    hops = {
        "dw.a.x": Hop("dw.a", "SELECT x FROM dw.a_stg", ["dw.a_stg.x"]),
        "dw.a_stg.x": Hop("dw.a_stg", "SELECT x FROM dw.a", ["dw.a.x"]),  # cycle back
    }
    out = inline_sql("dw.a.x", lambda c: hops.get(c), lambda c: False).lower()
    assert "/* cycle" in out
