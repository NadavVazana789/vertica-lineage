from __future__ import annotations
from dataclasses import dataclass, field

@dataclass(frozen=True)
class Case:
    id: str
    sql: str
    schema: dict = field(default_factory=dict)
    expected_kind: str = "data"
    expected_columns: tuple = ()
    expected_edges: frozenset = frozenset()
    roundtrip: str = "tree"
    expected_sql_contains: tuple = ()

# Shared tiny schema used by many cases.
_ORDERS = {
    ("src_s", "orders_raw"): [("order_id", "INT", 1), ("amount", "INT", 2), ("ts", "TIMESTAMP", 3)],
}

# --- Phase 0: seed cases (one per fundamental shape) ---
SEED: list[Case] = [
    Case(
        id="plain_select",
        # Bare SELECT classifies as plumbing in _classify (no INSERT/CTAS/UPDATE/MERGE
        # target). Retained to lock that classification; round-trip of a simple
        # projection is covered by simple_projection_roundtrip above.
        sql="SELECT order_id, amount FROM src_s.orders_raw",
        schema=_ORDERS,
        expected_kind="plumbing",
    ),
    Case(
        id="insert_select",
        sql="INSERT INTO dw.orders_stg SELECT order_id, amount FROM src_s.orders_raw",
        schema=_ORDERS,
        expected_columns=("order_id", "amount"),
        expected_edges=frozenset({
            ("src_s.orders_raw.order_id", "dw.orders_stg.order_id"),
            ("src_s.orders_raw.amount", "dw.orders_stg.amount"),
        }),
    ),
    Case(
        id="cte_passthrough",
        sql="INSERT INTO dw.o2 WITH c AS (SELECT order_id FROM src_s.orders_raw) SELECT order_id FROM c",
        schema=_ORDERS,
        expected_columns=("order_id",),
        expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.o2.order_id")}),
    ),
    Case(
        id="analytic_limit_over",
        sql="INSERT INTO dw.top SELECT order_id, ts FROM src_s.orders_raw "
            "LIMIT 1 OVER (PARTITION BY order_id ORDER BY ts DESC)",
        schema=_ORDERS,
        expected_columns=("order_id", "ts"),
        expected_edges=frozenset({
            ("src_s.orders_raw.order_id", "dw.top.order_id"),
            ("src_s.orders_raw.ts", "dw.top.ts"),
        }),
        expected_sql_contains=("LIMIT 1 OVER (PARTITION BY",),
    ),
    Case(
        id="simple_projection_roundtrip",
        sql="INSERT INTO dw.proj SELECT order_id, amount FROM src_s.orders_raw",
        schema=_ORDERS,
        expected_columns=("order_id", "amount"),
        expected_edges=frozenset({
            ("src_s.orders_raw.order_id", "dw.proj.order_id"),
            ("src_s.orders_raw.amount", "dw.proj.amount"),
        }),
    ),
    Case(
        id="plumbing_copy",
        sql="COPY dw.orders_stg FROM LOCAL 'orders.csv' DELIMITER ','",
        expected_kind="plumbing",
    ),
]

# Later tasks extend this list (Phase 1..4 append their category lists here).
CASES: list[Case] = [*SEED]

# --- Phase 1: expressions & data types ---
PHASE1: list[Case] = [
    Case(id="cast_doublecolon",
         sql="INSERT INTO dw.t SELECT amount::FLOAT AS amt FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("amt",),
         expected_edges=frozenset({("src_s.orders_raw.amount", "dw.t.amt")})),
    Case(id="cast_call",
         sql="INSERT INTO dw.t SELECT CAST(amount AS DECIMAL(18,2)) AS amt FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("amt",),
         expected_edges=frozenset({("src_s.orders_raw.amount", "dw.t.amt")})),
    Case(id="decode",
         sql="INSERT INTO dw.t SELECT DECODE(order_id, 1, 'a', 'b') AS lbl FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("lbl",),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.t.lbl")})),
    Case(id="nvl_zeroifnull",
         sql="INSERT INTO dw.t SELECT NVL(amount, 0) + ZEROIFNULL(order_id) AS v FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("v",),
         expected_edges=frozenset({("src_s.orders_raw.amount", "dw.t.v"),
                                   ("src_s.orders_raw.order_id", "dw.t.v")})),
    Case(id="split_part_regexp",
         sql="INSERT INTO dw.t SELECT SPLIT_PART(REGEXP_REPLACE(order_id::VARCHAR, '\\\\d', 'x'), '-', 1) AS p "
             "FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("p",),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.t.p")})),
    Case(id="datediff_timestampadd",
         sql="INSERT INTO dw.t SELECT DATEDIFF('day', ts, TIMESTAMPADD('hour', 1, ts)) AS d "
             "FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("d",),
         expected_edges=frozenset({("src_s.orders_raw.ts", "dw.t.d")})),
    Case(id="case_expr_concat",
         sql="INSERT INTO dw.t SELECT CASE WHEN amount > 0 THEN order_id::VARCHAR ELSE 'n' END || 'x' AS c "
             "FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("c",),
         expected_edges=frozenset({("src_s.orders_raw.amount", "dw.t.c"),
                                   ("src_s.orders_raw.order_id", "dw.t.c")})),
    Case(id="greatest_least",
         sql="INSERT INTO dw.t SELECT GREATEST(amount, order_id) AS g, LEAST(amount, order_id) AS l "
             "FROM src_s.orders_raw",
         schema=_ORDERS, expected_columns=("g", "l"),
         expected_edges=frozenset({("src_s.orders_raw.amount", "dw.t.g"),
                                   ("src_s.orders_raw.order_id", "dw.t.g"),
                                   ("src_s.orders_raw.amount", "dw.t.l"),
                                   ("src_s.orders_raw.order_id", "dw.t.l")})),
]

CASES += PHASE1

# --- Phase 2: query shape ---
_TWO = {
    ("src_s", "orders_raw"): [("order_id", "INT", 1), ("amount", "INT", 2), ("ts", "TIMESTAMP", 3)],
    ("src_s", "cust"): [("order_id", "INT", 1), ("region", "VARCHAR", 2)],
}
PHASE2: list[Case] = [
    Case(id="join_two_tables",
         sql="INSERT INTO dw.j SELECT o.order_id, c.region FROM src_s.orders_raw o "
             "JOIN src_s.cust c ON o.order_id = c.order_id",
         schema=_TWO, expected_columns=("order_id", "region"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.j.order_id"),
                                   ("src_s.cust.region", "dw.j.region")})),
    Case(id="left_join",
         sql="INSERT INTO dw.j SELECT o.order_id, c.region FROM src_s.orders_raw o "
             "LEFT JOIN src_s.cust c ON o.order_id = c.order_id",
         schema=_TWO, expected_columns=("order_id", "region"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.j.order_id"),
                                   ("src_s.cust.region", "dw.j.region")})),
    Case(id="union_all",
         sql="INSERT INTO dw.u SELECT order_id FROM src_s.orders_raw "
             "UNION ALL SELECT order_id FROM src_s.cust",
         schema=_TWO, expected_columns=("order_id",),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.u.order_id"),
                                   ("src_s.cust.order_id", "dw.u.order_id")})),
    Case(id="scalar_subquery",
         sql="INSERT INTO dw.s SELECT order_id, (SELECT MAX(region) FROM src_s.cust) AS r "
             "FROM src_s.orders_raw",
         schema=_TWO, expected_columns=("order_id", "r"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.s.order_id"),
                                   ("src_s.cust.region", "dw.s.r")})),
    Case(id="derived_table",
         sql="INSERT INTO dw.d SELECT t.order_id FROM (SELECT order_id FROM src_s.orders_raw) t",
         schema=_TWO, expected_columns=("order_id",),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.d.order_id")})),
    Case(id="group_by_agg",
         sql="INSERT INTO dw.g SELECT order_id, SUM(amount) AS total FROM src_s.orders_raw GROUP BY order_id",
         schema=_TWO, expected_columns=("order_id", "total"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.g.order_id"),
                                   ("src_s.orders_raw.amount", "dw.g.total")})),
    Case(id="grouping_sets",
         sql="INSERT INTO dw.gs SELECT order_id, SUM(amount) AS total FROM src_s.orders_raw "
             "GROUP BY GROUPING SETS ((order_id), ())",
         schema=_TWO, expected_columns=("order_id", "total"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.gs.order_id"),
                                   ("src_s.orders_raw.amount", "dw.gs.total")})),
    Case(id="window_rank",
         sql="INSERT INTO dw.w SELECT order_id, RANK() OVER (PARTITION BY order_id ORDER BY amount) AS rk "
             "FROM src_s.orders_raw",
         schema=_TWO, expected_columns=("order_id", "rk"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.w.order_id"),
                                   ("src_s.orders_raw.amount", "dw.w.rk"),
                                   ("src_s.orders_raw.order_id", "dw.w.rk")})),
]

CASES += PHASE2

# --- Phase 3a: analytic LIMIT lineage + TIMESERIES ---
_TS = {("src_s", "events"): [("id", "INT", 1), ("val", "FLOAT", 2), ("ts", "TIMESTAMP", 3)]}
PHASE3A: list[Case] = [
    Case(id="limit_over_order_not_projected",
         sql="INSERT INTO dw.top SELECT id FROM src_s.events "
             "LIMIT 1 OVER (PARTITION BY id ORDER BY ts DESC)",
         schema=_TS, expected_columns=("id",),
         expected_edges=frozenset({("src_s.events.id", "dw.top.id")}),
         expected_sql_contains=("LIMIT 1 OVER (PARTITION BY",)),
]
CASES += PHASE3A

PHASE3A.append(
    Case(id="timeseries_gapfill",
         sql="INSERT INTO dw.ts SELECT slice_time AS st, TS_FIRST_VALUE(val) AS fv "
             "FROM src_s.events TIMESERIES slice_time AS '1 hour' OVER (PARTITION BY id ORDER BY ts)",
         schema=_TS, expected_columns=("st", "fv"),
         expected_edges=frozenset({("src_s.events.ts", "dw.ts.st"),
                                   ("src_s.events.val", "dw.ts.fv")}),
         roundtrip="sql",
         expected_sql_contains=("TIMESERIES slice_time AS '1 hour' OVER (",)))
CASES.append(PHASE3A[-1])

# Subquery-safety: a TIMESERIES query whose FROM is a derived table that itself
# contains GROUP BY. A substring-based splice of the TIMESERIES clause would match the
# INNER " GROUP BY" and land the clause inside the derived table → invalid SQL. The
# structural (AST-positioned) emission must place TIMESERIES on the OUTER select only.
# Edge trace: st = slice_time (the OVER ORDER BY time column ts, traced through derived
# table d back to src_s.events.ts); fv = TS_FIRST_VALUE(val) → src_s.events.val.
PHASE3A.append(
    Case(id="timeseries_derived_table",
         sql="INSERT INTO dw.ts2 SELECT slice_time AS st, TS_FIRST_VALUE(val) AS fv "
             "FROM (SELECT id, val, ts FROM src_s.events GROUP BY id, val, ts) d "
             "TIMESERIES slice_time AS '1 hour' OVER (PARTITION BY id ORDER BY ts)",
         schema=_TS, expected_columns=("st", "fv"),
         expected_edges=frozenset({("src_s.events.ts", "dw.ts2.st"),
                                   ("src_s.events.val", "dw.ts2.fv")}),
         roundtrip="sql",
         expected_sql_contains=("TIMESERIES", ") AS d TIMESERIES")))
CASES.append(PHASE3A[-1])

# --- Phase 3b: MATCH, event-series INTERPOLATE join ---
_EV = {("src_s", "clicks"): [("uid", "INT", 1), ("url", "VARCHAR", 2), ("ts", "TIMESTAMP", 3)]}
PHASE3B: list[Case] = [
    Case(id="match_clause",
         sql="INSERT INTO dw.m SELECT uid, EVENT_NAME() AS ev FROM src_s.clicks "
             "MATCH (PARTITION BY uid ORDER BY ts DEFINE start AS url = 'a', mid AS url = 'b' "
             "PATTERN P AS (start mid))",
         schema=_EV, expected_columns=("uid", "ev"),
         expected_edges=frozenset({("src_s.clicks.uid", "dw.m.uid")}),
         roundtrip="sql",
         expected_sql_contains=("MATCH (", "PATTERN P AS (start mid)")),
    # Quantified PATTERN regex (mid+ fin*). The pattern body must round-trip to VALID
    # Vertica: a naive token space-join renders the quantifiers as "mid + fin *", which
    # re-parses stably but is NOT valid Vertica SQL. The body is captured verbatim from
    # the source so quantifiers/operators keep their exact spelling on regen.
    Case(id="match_clause_quantified",
         sql="INSERT INTO dw.mq SELECT uid FROM src_s.clicks "
             "MATCH (PARTITION BY uid ORDER BY ts "
             "DEFINE start AS url = 'a', mid AS url = 'b', fin AS url = 'c' "
             "PATTERN P AS (start mid+ fin*))",
         schema=_EV, expected_columns=("uid",),
         expected_edges=frozenset({("src_s.clicks.uid", "dw.mq.uid")}),
         roundtrip="sql",
         expected_sql_contains=("(start mid+ fin*)",)),
]
CASES += PHASE3B

PHASE3B += [
    Case(id="event_series_join",
         sql="INSERT INTO dw.es SELECT a.uid, b.url FROM src_s.clicks a "
             "FULL OUTER JOIN src_s.clicks b ON a.ts INTERPOLATE PREVIOUS VALUE b.ts",
         schema=_EV, expected_columns=("uid", "url"),
         expected_edges=frozenset({("src_s.clicks.uid", "dw.es.uid"),
                                   ("src_s.clicks.url", "dw.es.url")}),
         roundtrip="sql",
         expected_sql_contains=("INTERPOLATE PREVIOUS VALUE",)),
]
CASES += PHASE3B[-1:]

# --- Phase 4: statement types & plumbing guard ---
_ST = {("src_s", "orders_raw"): [("order_id", "INT", 1), ("amount", "INT", 2)],
       ("dw", "tgt"): [("order_id", "INT", 1), ("amount", "INT", 2)]}
# Two-source schema for the CTAS+UNION carry-over (mirrors Phase 2's _TWO shape).
_ST_TWO = {("src_s", "orders_raw"): [("order_id", "INT", 1), ("amount", "INT", 2)],
           ("src_s", "cust"): [("order_id", "INT", 1), ("region", "VARCHAR", 2)]}
PHASE4: list[Case] = [
    Case(id="ctas",
         sql="CREATE TABLE dw.c AS SELECT order_id, amount FROM src_s.orders_raw",
         schema=_ST, expected_columns=("order_id", "amount"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.c.order_id"),
                                   ("src_s.orders_raw.amount", "dw.c.amount")}),
         expected_sql_contains=("CREATE TABLE dw.c AS",)),
    Case(id="create_view",
         sql="CREATE VIEW dw.v AS SELECT order_id FROM src_s.orders_raw",
         schema=_ST, expected_columns=("order_id",),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.v.order_id")}),
         expected_sql_contains=("CREATE VIEW dw.v AS",)),
    # Carry-over #1: CTAS over a UNION ALL must contribute BOTH branches' edges (the
    # Task 3 UNION fix was Insert-only; generalised here to the Create path too).
    Case(id="ctas_union",
         sql="CREATE TABLE dw.cu AS SELECT order_id FROM src_s.orders_raw "
             "UNION ALL SELECT order_id FROM src_s.cust",
         schema=_ST_TWO, expected_columns=("order_id",),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.cu.order_id"),
                                   ("src_s.cust.order_id", "dw.cu.order_id")}),
         expected_sql_contains=("UNION ALL",)),
    Case(id="update_from",
         sql="UPDATE dw.tgt SET amount = o.amount FROM src_s.orders_raw o "
             "WHERE dw.tgt.order_id = o.order_id",
         schema=_ST, expected_edges=frozenset({("src_s.orders_raw.amount", "dw.tgt.amount")}),
         expected_sql_contains=("UPDATE dw.tgt SET", "FROM src_s.orders_raw AS o")),
    # Brief's merge expected set lists src_s.orders_raw.amount->dw.tgt.amount twice (once
    # from WHEN MATCHED UPDATE SET, once from WHEN NOT MATCHED INSERT); a frozenset dedups
    # it. The deduped truth is the two distinct edges below.
    Case(id="merge",
         sql="MERGE INTO dw.tgt t USING src_s.orders_raw s ON t.order_id = s.order_id "
             "WHEN MATCHED THEN UPDATE SET amount = s.amount "
             "WHEN NOT MATCHED THEN INSERT (order_id, amount) VALUES (s.order_id, s.amount)",
         schema=_ST, expected_edges=frozenset({("src_s.orders_raw.amount", "dw.tgt.amount"),
                                               ("src_s.orders_raw.order_id", "dw.tgt.order_id")}),
         expected_sql_contains=("MERGE INTO", "WHEN MATCHED THEN UPDATE SET",
                                "WHEN NOT MATCHED THEN INSERT")),
    # Carry-over #2: Vertica SELECT ... INTO <newtable> creates a table. sqlglot models it
    # as exp.Select with an `into` arg (target = the INTO table).
    Case(id="select_into",
         sql="SELECT order_id, amount INTO dw.newt FROM src_s.orders_raw",
         schema=_ST, expected_columns=("order_id", "amount"),
         expected_edges=frozenset({("src_s.orders_raw.order_id", "dw.newt.order_id"),
                                   ("src_s.orders_raw.amount", "dw.newt.amount")}),
         expected_sql_contains=("INTO dw.newt",)),
    Case(id="plumbing_create_projection",
         sql="CREATE PROJECTION dw.p AS SELECT order_id FROM dw.tgt ORDER BY order_id",
         expected_kind="plumbing"),
    Case(id="plumbing_grant",
         sql="GRANT SELECT ON dw.tgt TO analyst",
         expected_kind="plumbing"),
]
CASES += PHASE4
