import sqlglot
import vcl.sql.dialect  # noqa: F401 — registers "vertica" dialect
from sqlglot import exp
from vcl.recreate import inline_sql, hop_sql, Hop


def _cte_aliases(sql: str) -> list[str]:
    """Return list of CTE alias names from a WITH ... query."""
    tree = sqlglot.parse_one(sql, read="vertica")
    with_node = tree.find(exp.With)
    if with_node is None:
        return []
    return [cte.alias for cte in with_node.find_all(exp.CTE)]


def test_inline_composes_ctes_to_src_and_preserves_stg_names():
    hops = {
        "dw.report.total": Hop("dw.report", "SELECT total FROM dw.orders_stg", ["dw.orders_stg.total"]),
        "dw.orders_stg.total": Hop("dw.orders_stg", "SELECT SUM(amount) AS total FROM src_s.raw", ["src_s.raw.amount"]),
    }
    def producer(col): return hops.get(col)
    def is_leaf(col): return col.startswith("src_s.")
    out = inline_sql("dw.report.total", producer, is_leaf)

    # Must parse as valid SQL — raises if invalid
    sqlglot.parse_one(out, read="vertica")

    out_lower = out.lower()

    # stg name preserved as a CTE alias
    assert "orders_stg" in out_lower

    # Bug 2: inner CTE body references bare alias, NOT schema-qualified table
    assert "from orders_stg" in out_lower, (
        "CTE body must reference the bare CTE alias 'orders_stg', not the schema-qualified name"
    )
    assert "dw.orders_stg" not in out_lower, (
        "Schema-qualified 'dw.orders_stg' must be rewritten to bare CTE alias"
    )

    # Leaf table keeps its schema qualification
    assert "src_s.raw" in out_lower

    # No cycle markers expected
    assert "/* cycle" not in out_lower

    # No duplicate CTE names — this is what Bug 1 would break
    aliases = _cte_aliases(out)
    assert len(aliases) == len(set(aliases)), f"Duplicate CTE aliases: {aliases}"


def test_inline_merges_sibling_columns_of_shared_table():
    hops = {
        "dw.report.total": Hop("dw.report",
            "SELECT mid.order_id + mid.amount AS total FROM dw.mid AS mid",
            ["dw.mid.order_id", "dw.mid.amount"]),
        "dw.mid.order_id": Hop("dw.mid", "SELECT raw.order_id AS order_id FROM src_s.raw AS raw", ["src_s.raw.order_id"]),
        "dw.mid.amount":   Hop("dw.mid", "SELECT raw.amount AS amount FROM src_s.raw AS raw", ["src_s.raw.amount"]),
    }
    out = inline_sql("dw.report.total", lambda c: hops.get(c), lambda c: c.startswith("src_s."))
    import sqlglot, vcl.sql.dialect  # noqa: F401
    tree = sqlglot.parse_one(out, read="vertica")  # valid SQL
    # the `mid` CTE must project BOTH order_id and amount
    from sqlglot import exp
    mid_cte = next(c for c in tree.find(exp.With).expressions if c.alias == "mid")
    proj_names = {s.alias_or_name for s in mid_cte.this.selects}
    assert {"order_id", "amount"} <= proj_names


def test_inline_disambiguates_same_table_name_across_schemas():
    # Two non-leaf tables both named 't', in different schemas, in one chain.
    # Naively aliasing CTEs by table name collapses them; aliases must stay unique
    # so the chain still reaches the source.
    hops = {
        "b.t.x": Hop("b.t", "SELECT x FROM a.t", ["a.t.x"]),
        "a.t.x": Hop("a.t", "SELECT x FROM src.t", ["src.t.x"]),
    }
    out = inline_sql("b.t.x", lambda c: hops.get(c), lambda c: c.startswith("src."))

    sqlglot.parse_one(out, read="vertica")          # valid SQL
    aliases = _cte_aliases(out)
    assert len(aliases) == 2
    assert len(aliases) == len(set(aliases)), f"colliding CTE aliases: {aliases}"
    # the chain is not collapsed: the leaf source table is still referenced
    assert "src.t" in out.lower()


def test_hop_sql_union_keeps_all_branches():
    # INSERT ... SELECT ... UNION ALL SELECT ...: lineage edges include every
    # branch's source, so the recreate hop_sql must too — not just the first branch.
    stmt = sqlglot.parse_one(
        "INSERT INTO dw.u SELECT order_id FROM src.a "
        "UNION ALL SELECT order_id FROM src.b",
        read="vertica")
    out = hop_sql(stmt, "order_id")

    sqlglot.parse_one(out, read="vertica")  # valid SQL — raises if not
    low = out.lower()
    assert "src.a" in low and "src.b" in low, (
        f"UNION recreate dropped a branch (edges keep both): {out}")
    assert "union" in low, f"UNION structure lost: {out}"


def test_hop_sql_union_slices_matching_position_in_each_branch():
    # Branch column names differ; UNION aligns by position. Slicing the 2nd output
    # column must keep each branch's 2nd projection (amt / total), drop the 1st.
    stmt = sqlglot.parse_one(
        "INSERT INTO dw.u SELECT a.id AS id, a.amt AS amt FROM src.a AS a "
        "UNION ALL SELECT b.id AS id, b.total AS total FROM src.b AS b",
        read="vertica")
    out = hop_sql(stmt, "amt")

    sqlglot.parse_one(out, read="vertica")  # valid SQL
    low = out.lower()
    assert "amt" in low and "total" in low, f"lost a branch projection: {out}"
    assert "src.a" in low and "src.b" in low, f"lost a branch source: {out}"


def _branch_selects(node):
    if isinstance(node, exp.Union):
        return _branch_selects(node.this) + _branch_selects(node.expression)
    return [node if isinstance(node, exp.Select) else node.find(exp.Select)]


def test_inline_multicol_union_keeps_matched_arms():
    # A downstream table reads TWO columns from a UNION target. The composed CTE
    # must keep both branches AND both projections in every branch (matched arms) —
    # not mismatched arms (2 cols in branch 1, 1 in branch 2), which is invalid Vertica.
    uq = sqlglot.parse_one(
        "INSERT INTO dw.u SELECT a.id AS id, a.amt AS amt FROM src.a AS a "
        "UNION ALL SELECT b.id AS id, b.total AS total FROM src.b AS b",
        read="vertica")
    hops = {
        "dw.report.combined": Hop(
            "dw.report", "SELECT u.id + u.amt AS combined FROM dw.u AS u",
            ["dw.u.id", "dw.u.amt"]),
        "dw.u.id":  Hop("dw.u", hop_sql(uq, "id"),  ["src.a.id", "src.b.id"]),
        "dw.u.amt": Hop("dw.u", hop_sql(uq, "amt"), ["src.a.amt", "src.b.total"]),
    }
    out = inline_sql("dw.report.combined", lambda c: hops.get(c),
                     lambda c: c.rsplit(".", 1)[0].startswith("src."))

    tree = sqlglot.parse_one(out, read="vertica")  # parseable
    union = tree.find(exp.Union)
    assert union is not None, f"UNION structure lost: {out}"
    counts = {len(b.selects) for b in _branch_selects(union)}
    assert counts == {2}, f"UNION arms have unequal projection counts: {out}"
    low = out.lower()
    assert "src.a" in low and "src.b" in low, f"lost a branch source: {out}"
    assert "amt" in low and "total" in low, f"lost a branch projection: {out}"


def test_inline_cuts_cycle():
    hops = {
        "dw.a.x": Hop("dw.a", "SELECT x FROM dw.a_stg", ["dw.a_stg.x"]),
        "dw.a_stg.x": Hop("dw.a_stg", "SELECT x FROM dw.a", ["dw.a.x"]),  # cycle back
    }
    out = inline_sql("dw.a.x", lambda c: hops.get(c), lambda c: False)

    # Cycle sentinel must be present
    assert "/* cycle" in out

    # Must parse as valid SQL even with a cycle
    sqlglot.parse_one(out, read="vertica")

    # Bug 1: no duplicate CTE alias names
    aliases = _cte_aliases(out)
    assert len(aliases) == len(set(aliases)), (
        f"Duplicate CTE aliases detected (Bug 1): {aliases}"
    )
