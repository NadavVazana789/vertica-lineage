from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Optional
import sqlglot
from sqlglot import exp
import vcl.sql.dialect  # noqa: F401 — registers "vertica" dialect

def _select_of(expr: exp.Expression) -> exp.Select:
    return expr.find(exp.Select)

def hop_sql(qualified: exp.Expression, output_column: str) -> str:
    select = _select_of(qualified)
    if select is None:
        raise ValueError("hop_sql: no SELECT found in expression")
    select = select.copy()
    target = None
    for proj in select.selects:
        if proj.alias_or_name == output_column:
            target = proj
            break
    if target is None:
        raise KeyError(f"output column {output_column!r} not in SELECT")
    # Replace the SELECT list with just the target column
    # GROUP BY clause is kept intact; its keys are NOT re-added to the SELECT list (that would pollute aggregate projections).
    select.set("expressions", [target])
    return select.sql(dialect="vertica")


@dataclass
class Hop:
    table_id: str
    hop_sql: str
    parent_columns: list


def _cte_name(table_id: str) -> str:
    return table_id.split(".")[-1]   # preserves _stg verbatim


def _rewrite_cte_refs(body_sql: str, cte_names: set[str]) -> str:
    """Strip schema/catalog qualifiers from table refs that are themselves CTEs.

    Leaf tables (src_ tables, etc.) keep their qualified names.  The cycle
    sentinel (``/* cycle: … */ SELECT NULL``) fails to parse — left as-is.
    """
    try:
        tree = sqlglot.parse_one(body_sql, read="vertica")
    except Exception:
        return body_sql  # e.g. the /* cycle */ sentinel — leave as-is
    for tbl in tree.find_all(exp.Table):
        if tbl.name.lower() in cte_names:
            tbl.set("db", None)
            tbl.set("catalog", None)
    return tree.sql(dialect="vertica")


def inline_sql(column: str,
               producer: Callable[[str], Optional[Hop]],
               is_leaf: Callable[[str], bool],
               cycles_out: Optional[list] = None) -> str:
    # Per CTE name (one per table): the shared-context "template" hop_sql plus the
    # ordered list of projection expressions contributed by that table's columns.
    order: list[str] = []                       # CTE names in dependency order
    template: dict[str, str] = {}               # name -> a hop_sql to use for FROM/JOIN/WHERE/GROUP BY context
    projections: dict[str, list[exp.Expression]] = {}  # name -> list of SELECT-list expressions
    cycle_bodies: dict[str, str] = {}           # name -> sentinel body for cut cycles

    def add_projection(name: str, proj: exp.Expression):
        rendered = proj.sql(dialect="vertica")
        existing = projections.setdefault(name, [])
        if rendered not in {p.sql(dialect="vertica") for p in existing}:
            existing.append(proj)

    def visit(col: str, path: frozenset) -> Optional[str]:
        if col in path:
            name = _cte_name(col.rsplit(".", 1)[0])
            if name not in cycle_bodies:
                cycle_bodies[name] = f"/* cycle: {col} */ SELECT NULL"
                if name not in order:
                    order.append(name)
            if cycles_out is not None:
                cycles_out.append(col)
            return name
        if is_leaf(col):
            return None
        hop = producer(col)
        if hop is None:
            return None
        name = _cte_name(hop.table_id)
        # Post-order: recurse into dependencies BEFORE recording this table so that
        # producers appear before consumers in `order`.
        for parent in hop.parent_columns:
            visit(parent, path | {col})
        # Record this column's single-column projection under its table's CTE.
        sel = sqlglot.parse_one(hop.hop_sql, read="vertica").find(exp.Select)
        if sel is not None and sel.selects:
            add_projection(name, sel.selects[0])
        template.setdefault(name, hop.hop_sql)
        if name not in order:
            order.append(name)
        return name

    visit(column, frozenset())

    if not order:
        hop = producer(column)
        return hop.hop_sql if hop else f"/* unresolved: {column} */"

    cte_names = {n.lower() for n in order}
    bodies: list[tuple[str, str]] = []
    for name in order:
        if name in cycle_bodies:
            bodies.append((name, cycle_bodies[name]))
            continue
        tree = sqlglot.parse_one(template[name], read="vertica")
        sel = tree.find(exp.Select)
        sel.set("expressions", projections[name])
        bodies.append((name, tree.sql(dialect="vertica")))

    with_clause = ",\n".join(
        f"{n} AS (\n  {_rewrite_cte_refs(sql, cte_names)}\n)" for n, sql in bodies
    )
    final_table = _cte_name(producer(column).table_id)
    final_col = column.rsplit(".", 1)[-1]
    return f"WITH {with_clause}\nSELECT {final_col} FROM {final_table}"
