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
    # dst column name -> recreate SQL, populated for MERGE/UPDATE which have no
    # Select for hop_sql to slice (see _build_merge_update_lineage). Empty for
    # Select-based statements, where assemble derives hop_sql from the Select.
    output_hop_sql: dict = field(default_factory=dict)

def _target_table(stmt_expr: exp.Expression) -> tuple:
    if isinstance(stmt_expr, exp.Insert):
        tbl = stmt_expr.this.find(exp.Table)
    elif isinstance(stmt_expr, (exp.Merge, exp.Update, exp.Create)):
        # MERGE/UPDATE/CREATE all carry the write target as `this` (a Table, possibly
        # aliased / wrapped in a Schema for column lists).
        tbl = stmt_expr.this if isinstance(stmt_expr.this, exp.Table) else stmt_expr.this.find(exp.Table)
    elif isinstance(stmt_expr, exp.Select) and stmt_expr.args.get("into") is not None:
        # Vertica SELECT ... INTO <newtable>: the target lives in the `into` clause.
        tbl = stmt_expr.args["into"].find(exp.Table)
    else:
        tbl = stmt_expr.find(exp.Table)
    return (tbl.db, tbl.name)

def _merge_update_sources(stmt_expr: exp.Expression) -> list:
    """Tables a MERGE/UPDATE assignment may reference as lineage sources.

    For MERGE that is the target (``this``) plus the ``USING`` relation; for UPDATE it is
    the target plus the ``FROM`` + ``JOIN`` relations. The target is included so an
    alias-qualified reference resolves, but edges into the target from itself are dropped
    by the caller (``s_id == tgt_id``).
    """
    tables: list = []
    if isinstance(stmt_expr, exp.Merge):
        candidates = [stmt_expr.this, stmt_expr.args.get("using")]
    else:  # exp.Update
        candidates = [stmt_expr.this]
        frm = stmt_expr.args.get("from")
        if frm is not None:
            # JOINed tables nest INSIDE the from node (from.this.joins) for the
            # Vertica UPDATE...FROM shape, not in top-level args["joins"]; pass the
            # whole from node so find_all() picks up every source table.
            candidates.append(frm)
        candidates.extend(stmt_expr.args.get("joins") or [])
    for c in candidates:
        if isinstance(c, exp.Table):
            tables.append(c)
        elif c is not None:
            tables.extend(c.find_all(exp.Table))
    return tables

def _resolve_ref(table_ref: str, col_name: str, sources: list) -> tuple | None:
    """Resolve an (alias/table, column) reference against MERGE/UPDATE source tables."""
    for t in sources:
        if not table_ref or t.alias == table_ref or t.name == table_ref:
            return (t.db, t.name, col_name)
    return None


def _find_source(sdb: str, sname: str, sources: list):
    """The source Table expr for a resolved (db, name), for FROM-clause synthesis."""
    for t in sources:
        if t.db == sdb and t.name == sname:
            return t
    return None


def _synth_hop_sql(dst_col: str, value_expr: exp.Expression, tables: list) -> str:
    """Recreate SQL for a MERGE/UPDATE output column: project the assigned value
    expression from the source tables it reads. MERGE/UPDATE carry no Select, so
    this is what hop_sql would have produced for a Select-based statement.

    Guarantees no dangling alias: any qualifier that did not resolve to a source in
    ``tables`` (e.g. the target self-ref, or a subquery-source MERGE alias that
    ``_resolve_ref`` cannot map to base tables) is stripped from the projection,
    while resolved sources keep their qualifier and appear in FROM. So a mixed
    ``t.amount + s.amount`` keeps ``s.amount`` + ``FROM ... AS s`` and drops only ``t``.
    """
    from_aliases = {(t.alias or t.name) for t in tables}
    proj_expr = value_expr.copy()
    for c in proj_expr.find_all(exp.Column):
        if c.table and c.table not in from_aliases:
            c.set("table", None)   # unresolved qualifier -> strip so it can't dangle

    alias = exp.to_identifier(dst_col).sql(dialect="vertica")
    sql = f"SELECT {proj_expr.sql(dialect='vertica')} AS {alias}"
    if tables:
        from_parts = []
        for t in tables:
            fq = f"{t.db}.{t.name}" if t.db else t.name
            from_parts.append(f"{fq} AS {t.alias}" if t.alias else fq)
        sql += " FROM " + ", ".join(from_parts)
    return sql

def _build_merge_update_lineage(stmt: Statement, stmt_expr: exp.Expression,
                                tschema: str, tname: str, tgt_id: str) -> StatementLineage:
    """Column lineage for MERGE / UPDATE...FROM (no Select to feed sqlglot.lineage).

    Each assignment (UPDATE SET ``col = expr`` and MERGE INSERT ``(cols) VALUES (exprs)``)
    attributes the destination target column to every source column referenced in the
    value expression.
    """
    sources = _merge_update_sources(stmt_expr)
    column_edges, table_edges, seen_tables, out_cols = [], [], set(), []
    output_hop_sql: dict = {}

    def add(dst_col_name: str, value_expr: exp.Expression) -> None:
        out_cols.append(dst_col_name)
        dst_col = column_id(tschema, tname, dst_col_name)
        referenced: dict = {}   # (db, name) -> source Table expr read by this value
        for col in value_expr.find_all(exp.Column):
            resolved = _resolve_ref(col.table, col.name, sources)
            if resolved is None:
                continue
            sdb, sname, scol = resolved
            s_id = table_id(sdb, sname)
            if s_id == tgt_id:
                continue
            column_edges.append(ColumnEdge(
                src_column_id=column_id(sdb, sname, scol),
                dst_column_id=dst_col, statement_id=stmt.id))
            if s_id not in seen_tables:
                seen_tables.add(s_id)
                table_edges.append(TableEdge(src_table_id=s_id, dst_table_id=tgt_id,
                                             statement_id=stmt.id))
            src_tbl = _find_source(sdb, sname, sources)
            if src_tbl is not None:
                referenced[(sdb, sname)] = src_tbl
        # A MERGE that sets the same dst col in both WHEN MATCHED UPDATE and
        # WHEN NOT MATCHED INSERT calls add() twice for it; last write wins here
        # (edges from both branches are still recorded). Fine when the two value
        # exprs agree, which is the normal upsert shape.
        output_hop_sql[dst_col_name] = _synth_hop_sql(
            dst_col_name, value_expr, list(referenced.values()))

    def process_set(eqs) -> None:
        for eq in eqs:
            if isinstance(eq, exp.EQ) and isinstance(eq.this, exp.Column):
                add(eq.this.name, eq.expression)

    if isinstance(stmt_expr, exp.Update):
        process_set(stmt_expr.args.get("expressions") or [])
    else:  # exp.Merge — walk each WHEN's THEN action
        for when in stmt_expr.args.get("expressions") or []:
            then = when.args.get("then")
            if isinstance(then, exp.Update):
                process_set(then.args.get("expressions") or [])
            elif isinstance(then, exp.Insert):
                cols = then.this
                vals = then.expression
                col_list = cols.expressions if isinstance(cols, exp.Tuple) else []
                val_list = vals.expressions if isinstance(vals, exp.Tuple) else []
                for c, v in zip(col_list, val_list):
                    if isinstance(c, exp.Column):
                        add(c.name, v)
    return StatementLineage(target=(tschema, tname), table_edges=table_edges,
                            column_edges=column_edges, output_columns=out_cols,
                            output_hop_sql=output_hop_sql)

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
    # MERGE / UPDATE...FROM have no Select to feed sqlglot.lineage; handle them directly.
    if isinstance(qualified, (exp.Merge, exp.Update)):
        return _build_merge_update_lineage(stmt, qualified, tschema, tname, tgt_id)
    # For UNION / UNION ALL the body is a Union node, not a Select. sqlglot_lineage accepts
    # a Union directly and walks all branches. We still need a Select to enumerate output
    # column names, so grab the first branch. This applies to BOTH the INSERT...SELECT and
    # the CTAS / CREATE VIEW (Create) paths — hence both are unwrapped to their body here.
    select = _select_of(qualified)
    inner = (qualified.args.get("expression")
             if isinstance(qualified, (exp.Insert, exp.Create)) else qualified)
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
