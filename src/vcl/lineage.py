from __future__ import annotations
from dataclasses import dataclass, field
from sqlglot import exp
from sqlglot.lineage import lineage as sqlglot_lineage
from vcl.model import Statement, TableEdge, ColumnEdge, table_id, column_id

@dataclass
class StatementLineage:
    target: tuple
    table_edges: list = field(default_factory=list)
    column_edges: list = field(default_factory=list)
    output_columns: list = field(default_factory=list)

def _target_table(stmt_expr: exp.Expression) -> tuple:
    tbl = stmt_expr.this.find(exp.Table) if isinstance(stmt_expr, exp.Insert) else stmt_expr.find(exp.Table)
    return (tbl.db, tbl.name)

def _select_of(stmt_expr: exp.Expression) -> exp.Select:
    return stmt_expr.find(exp.Select)

def _resolve_table_ref(col: exp.Column, select: exp.Select) -> tuple | None:
    """Map a (possibly qualify()-stamped) column's table reference to (db, name).

    qualify() stamps columns with the table name/alias but not the schema, so we look
    the reference back up against the FROM/JOIN tables to recover the real (db, name).
    """
    tref = col.table
    for tbl in select.find_all(exp.Table):
        if isinstance(tbl.parent, (exp.Insert, exp.Into)):
            continue
        if not tref or tbl.alias == tref or tbl.name == tref:
            return (tbl.db, tbl.name)
    return None

def build_statement_lineage(stmt: Statement, qualified: exp.Expression) -> StatementLineage:
    tschema, tname = _target_table(qualified)
    tgt_id = table_id(tschema, tname)
    # For UNION / UNION ALL the Insert's expression is a Union node, not a Select.
    # sqlglot_lineage can accept a Union directly and will walk all branches.
    # We still need a Select to enumerate output column names, so grab the first branch.
    select = _select_of(qualified)
    inner = qualified.args.get("expression") if isinstance(qualified, exp.Insert) else qualified
    lineage_source = inner if isinstance(inner, exp.Union) else select
    out_cols = [p.alias_or_name for p in select.selects]

    table_edges, column_edges, seen_tables = [], [], set()
    for out in out_cols:
        node = sqlglot_lineage(out, lineage_source, dialect="vertica")
        dst_col = column_id(tschema, tname, out)
        for leaf in node.walk():
            src_tbl = leaf.expression.find(exp.Table) if leaf.expression else None
            if not src_tbl or leaf is node:
                continue
            s_id = table_id(src_tbl.db, src_tbl.name)
            if s_id == tgt_id:
                continue
            col = leaf.name.split(".")[-1] if leaf.name else None
            if col:
                column_edges.append(ColumnEdge(
                    src_column_id=column_id(src_tbl.db, src_tbl.name, col),
                    dst_column_id=dst_col, statement_id=stmt.id))
            if s_id not in seen_tables:
                seen_tables.add(s_id)
                table_edges.append(TableEdge(src_table_id=s_id, dst_table_id=tgt_id, statement_id=stmt.id))

    # --- Vertica TIMESERIES rule ---------------------------------------------
    # sqlglot.lineage cannot see the custom TimeSeries node. The slice alias is NOT a
    # real column, but qualify() optimistically attaches it to the single source table,
    # so the standard walk above emits a spurious edge from <table>.<slice_alias>. We
    # drop those bogus edges and redirect every projection that references the slice
    # alias to the OVER ORDER BY time column instead (TSA-function args like
    # TS_FIRST_VALUE(val) reference real columns and are already handled correctly).
    ts_node = select.args.get("timeseries")
    if ts_node is not None:
        slice_name = ts_node.args["alias"].name
        # Discard the spurious "source column == slice alias" edges.
        column_edges = [ce for ce in column_edges
                        if ce.src_column_id.split(".")[-1] != slice_name]
        window = ts_node.args.get("window")
        order = window.args.get("order") if window is not None else None
        time_col = order.find(exp.Column) if order is not None else None
        resolved = _resolve_table_ref(time_col, select) if time_col is not None else None
        if resolved is not None:
            tdb, tname_src = resolved
            time_src_id = column_id(tdb, tname_src, time_col.name)
            s_id = table_id(tdb, tname_src)
            for proj in select.selects:
                if any(c.name == slice_name for c in proj.find_all(exp.Column)):
                    column_edges.append(ColumnEdge(
                        src_column_id=time_src_id,
                        dst_column_id=column_id(tschema, tname, proj.alias_or_name),
                        statement_id=stmt.id))
                    if s_id != tgt_id and s_id not in seen_tables:
                        seen_tables.add(s_id)
                        table_edges.append(TableEdge(src_table_id=s_id,
                                                     dst_table_id=tgt_id,
                                                     statement_id=stmt.id))
    return StatementLineage(target=(tschema, tname), table_edges=table_edges,
                            column_edges=column_edges, output_columns=out_cols)
