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

# Shared tiny schema used by many cases.
_ORDERS = {
    ("src_s", "orders_raw"): [("order_id", "INT", 1), ("amount", "INT", 2), ("ts", "TIMESTAMP", 3)],
}

# --- Phase 0: seed cases (one per fundamental shape) ---
SEED: list[Case] = [
    Case(
        id="plain_select",
        sql="SELECT order_id, amount FROM src_s.orders_raw",
        schema=_ORDERS,
        expected_kind="plumbing",  # bare SELECT has no destination; _classify returns "plumbing"
        expected_columns=("order_id", "amount"),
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
    ),
    Case(
        id="plumbing_copy",
        sql="COPY dw.orders_stg FROM LOCAL 'orders.csv' DELIMITER ','",
        expected_kind="plumbing",
    ),
]

# Later tasks extend this list (Phase 1..4 append their category lists here).
CASES: list[Case] = [*SEED]
