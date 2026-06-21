from __future__ import annotations
from sqlglot import exp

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
    # GROUP BY/QUALIFY stay intact (no need to add GROUP BY keys to SELECT)
    select.set("expressions", [target])
    return select.sql(dialect="vertica")
