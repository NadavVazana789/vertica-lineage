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


def _bare_name(table_id: str) -> str:
    return table_id.split(".")[-1]   # preserves _stg verbatim


def _qualified_name(table_id: str) -> str:
    # schema.table -> schema_table; used only to disambiguate same-named tables.
    return table_id.replace(".", "_")


def _rewrite_cte_refs(body_sql: str, cte_by_tableid: dict) -> str:
    """Point table refs that are themselves CTEs at the CTE alias (dropping the
    schema/catalog). Leaf tables (src_ tables, etc.) keep their qualified names.
    The cycle sentinel (``/* cycle: … */ SELECT NULL``) fails to parse — left
    as-is.
    """
    try:
        tree = sqlglot.parse_one(body_sql, read="vertica")
    except Exception:
        return body_sql  # e.g. the /* cycle */ sentinel — leave as-is
    for tbl in tree.find_all(exp.Table):
        tid = (f"{tbl.db}.{tbl.name}" if tbl.db else tbl.name).lower()
        alias = cte_by_tableid.get(tid)
        if alias is not None:
            tbl.set("db", None)
            tbl.set("catalog", None)
            tbl.set("this", exp.to_identifier(alias))
    return tree.sql(dialect="vertica")


def inline_sql(column: str,
               producer: Callable[[str], Optional[Hop]],
               is_leaf: Callable[[str], bool],
               cycles_out: Optional[list] = None) -> str:
    # Keyed by table_id (one CTE per table). The CTE *alias* is resolved later:
    # bare table name when unique, schema-qualified only when names collide.
    order: list[str] = []                       # table_ids in dependency order
    template: dict[str, str] = {}               # table_id -> a hop_sql for FROM/JOIN/WHERE/GROUP BY context
    projections: dict[str, list[exp.Expression]] = {}  # table_id -> SELECT-list expressions
    cycle_bodies: dict[str, str] = {}           # table_id -> sentinel body for cut cycles

    def add_projection(tid: str, proj: exp.Expression):
        rendered = proj.sql(dialect="vertica")
        existing = projections.setdefault(tid, [])
        if rendered not in {p.sql(dialect="vertica") for p in existing}:
            existing.append(proj)

    def visit(col: str, path: frozenset) -> None:
        if col in path:
            tid = col.rsplit(".", 1)[0]
            if tid not in cycle_bodies:
                cycle_bodies[tid] = f"/* cycle: {col} */ SELECT NULL"
                if tid not in order:
                    order.append(tid)
            if cycles_out is not None:
                cycles_out.append(col)
            return
        if is_leaf(col):
            return
        hop = producer(col)
        if hop is None:
            return
        tid = hop.table_id
        # Post-order: recurse into dependencies BEFORE recording this table so that
        # producers appear before consumers in `order`.
        for parent in hop.parent_columns:
            visit(parent, path | {col})
        # Record this column's single-column projection under its table's CTE.
        sel = sqlglot.parse_one(hop.hop_sql, read="vertica").find(exp.Select)
        if sel is not None and sel.selects:
            add_projection(tid, sel.selects[0])
        template.setdefault(tid, hop.hop_sql)
        if tid not in order:
            order.append(tid)

    visit(column, frozenset())

    if not order:
        hop = producer(column)
        return hop.hop_sql if hop else f"/* unresolved: {column} */"

    # Alias per table: keep the readable bare name when unique within this
    # recreate; schema-qualify only those whose bare names collide (same table
    # name in different schemas).
    from collections import Counter
    bare_counts = Counter(_bare_name(t) for t in order)
    cte_by_tableid = {
        t: (_bare_name(t) if bare_counts[_bare_name(t)] == 1 else _qualified_name(t))
        for t in order
    }

    bodies: list[tuple[str, str]] = []
    for tid in order:
        alias = cte_by_tableid[tid]
        if tid in cycle_bodies:
            bodies.append((alias, cycle_bodies[tid]))
            continue
        tree = sqlglot.parse_one(template[tid], read="vertica")
        sel = tree.find(exp.Select)
        sel.set("expressions", projections[tid])
        bodies.append((alias, _rewrite_cte_refs(tree.sql(dialect="vertica"), cte_by_tableid)))

    with_clause = ",\n".join(f"{a} AS (\n  {sql}\n)" for a, sql in bodies)
    final_alias = cte_by_tableid[producer(column).table_id]
    final_col = column.rsplit(".", 1)[-1]
    return f"WITH {with_clause}\nSELECT {final_col} FROM {final_alias}"
