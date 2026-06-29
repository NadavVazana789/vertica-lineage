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

def _from_join_sources(select: exp.Select) -> list:
    """The immediate FROM + JOIN sources of `select` (one scope level only)."""
    sources = []
    frm = select.args.get("from")
    if frm is not None:
        sources.append(frm.this)
    for join in select.args.get("joins") or []:
        sources.append(join.this)
    return sources

def _resolve_column_origin(tref: str, col_name: str, select: exp.Select) -> tuple | None:
    """Resolve a (table-ref, column) within `select`'s scope to its ultimate (db, name, col).

    qualify() stamps columns with the table name/alias but not the schema. We look the
    reference up against `select`'s immediate FROM/JOIN sources and follow derived tables
    (subqueries) recursively, so a column reaching the warehouse through one or more nested
    SELECTs is traced back to the real base table and column it originates from.
    """
    for src in _from_join_sources(select):
        if isinstance(src, exp.Table):
            if isinstance(src.parent, (exp.Insert, exp.Into)):
                continue
            if not tref or src.alias == tref or src.name == tref:
                return (src.db, src.name, col_name)
        elif isinstance(src, exp.Subquery) and isinstance(src.this, exp.Select):
            if tref and src.alias != tref:
                continue
            for proj in src.this.selects:
                if proj.alias_or_name == col_name:
                    inner = proj.find(exp.Column)
                    if inner is None:
                        return None
                    return _resolve_column_origin(inner.table, inner.name, src.this)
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
        # Output columns that reference the slice alias — these are the destinations whose
        # lineage must come from the OVER ORDER BY time column, not from qualify()'s
        # spurious slice-as-source stamp.
        slice_dsts = {
            column_id(tschema, tname, proj.alias_or_name)
            for proj in select.selects
            if any(c.name == slice_name for c in proj.find_all(exp.Column))
        }
        # Drop spurious edges scoped by DESTINATION (the slice-referencing outputs), NOT by
        # source-column name: a legitimately projected source column that merely shares the
        # slice alias's name must keep its edge.
        column_edges = [ce for ce in column_edges if ce.dst_column_id not in slice_dsts]
        window = ts_node.args.get("window")
        order = window.args.get("order") if window is not None else None
        time_col = order.find(exp.Column) if order is not None else None
        resolved = (_resolve_column_origin(time_col.table, time_col.name, select)
                    if time_col is not None else None)
        if resolved is not None and slice_dsts:
            tdb, tname_src, tcol = resolved
            time_src_id = column_id(tdb, tname_src, tcol)
            s_id = table_id(tdb, tname_src)
            for dst in slice_dsts:
                column_edges.append(ColumnEdge(
                    src_column_id=time_src_id, dst_column_id=dst, statement_id=stmt.id))
            if s_id != tgt_id and s_id not in seen_tables:
                seen_tables.add(s_id)
                table_edges.append(TableEdge(src_table_id=s_id, dst_table_id=tgt_id,
                                             statement_id=stmt.id))
    return StatementLineage(target=(tschema, tname), table_edges=table_edges,
                            column_edges=column_edges, output_columns=out_cols)
