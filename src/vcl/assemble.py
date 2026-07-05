from __future__ import annotations
from sqlglot import exp
from vcl.collector import collect
from vcl.sql.parse import parse_unit
from vcl.expand import qualify_expression, StarUnresolved
from vcl.lineage import build_statement_lineage
from vcl.recreate import hop_sql, inline_sql, Hop
from vcl.stg import is_rename_swap, parse_swap, swap_edges, validate_swaps
from vcl.schema import SchemaResolver
from vcl.model import (
    Graph, BuildReport, Table, Column, ColumnEdge, table_id, column_id,
    is_staging_name, is_source_schema,
)

def _ensure_table(graph: Graph, tid: str):
    if tid in graph.tables:
        return
    schema, name = tid.split(".", 1)
    graph.tables[tid] = Table(id=tid, schema=schema, name=name,
                              is_staging=is_staging_name(name),
                              is_source=is_source_schema(schema))

def _ensure_column(graph: Graph, cid: str):
    if cid in graph.columns:
        return
    if cid.count(".") < 2:
        raise ValueError(f"_ensure_column: malformed column id {cid!r}")
    schema, name, col = cid.split(".", 2)
    tid = f"{schema}.{name}"
    _ensure_table(graph, tid)
    graph.columns[cid] = Column(id=cid, table_id=tid, name=col, ordinal=0)

def assemble(repo_root: str, resolver: SchemaResolver):
    graph = Graph(tables={}, columns={}, table_edges=[], column_edges=[])
    report = BuildReport()
    units = collect(repo_root)
    swap_pairs: list[tuple[str, str]] = []
    stg_targets: set[str] = set()
    hops: dict[str, Hop] = {}

    for unit in units:
        p = parse_unit(unit)
        st = p.statement
        if st.parse_status == "unresolved":
            report.unresolved.append({"origin": st.origin.__dict__, "error": st.error, "sql": st.raw_sql})
            continue
        if st.kind == "plumbing":
            if is_rename_swap(st.raw_sql):
                swap_pairs.extend(parse_swap(st.raw_sql))
            continue
        # data statement
        try:
            qualified = qualify_expression(p.expression, resolver)
        except StarUnresolved as ex:
            report.unresolved_star.append({"origin": st.origin.__dict__, "table": ex.table})
            continue
        lin = build_statement_lineage(st, qualified)
        tgt_id = table_id(*lin.target)
        _ensure_table(graph, tgt_id)
        if is_staging_name(lin.target[1]):
            stg_targets.add(tgt_id)
        # self_ref: the producing data statement reads from its own target table.
        select_part = qualified.this if isinstance(qualified, exp.Insert) else qualified
        if select_part is not None:
            for src_tbl in select_part.find_all(exp.Table):
                if table_id(src_tbl.db, src_tbl.name) == tgt_id:
                    graph.tables[tgt_id].self_ref = True
                    break
        # Pre-compute hop_sql for all output columns to avoid duplicate computation.
        # MERGE / UPDATE...FROM carry no Select for hop_sql to slice, so their
        # lineage builder supplies the recreate SQL directly (output_hop_sql).
        out_hop = {col: (lin.output_hop_sql[col] if col in lin.output_hop_sql
                         else hop_sql(qualified, col))
                   for col in lin.output_columns}
        for te in lin.table_edges:
            _ensure_table(graph, te.src_table_id)
            graph.table_edges.append(te)
        for ce in lin.column_edges:
            _ensure_column(graph, ce.src_column_id)
            _ensure_column(graph, ce.dst_column_id)
            ce.hop_sql = out_hop[ce.dst_column_id.rsplit(".", 1)[-1]]
            graph.column_edges.append(ce)
        for out_col in lin.output_columns:
            cid = column_id(lin.target[0], lin.target[1], out_col)
            _ensure_column(graph, cid)
            parents = [ce.src_column_id for ce in lin.column_edges
                       if ce.dst_column_id == cid]
            hops[cid] = Hop(table_id=tgt_id,
                            hop_sql=out_hop[out_col],
                            parent_columns=parents)

    # swap edges + validation
    for se in swap_edges(swap_pairs):
        _ensure_table(graph, se.src_table_id)
        _ensure_table(graph, se.dst_table_id)
        graph.table_edges.append(se)
    report.no_swap = validate_swaps(stg_targets, swap_pairs)

    # Column-level swap: the real table's columns ARE the staging table's columns
    # (swap renames the table; names identical). Add swap column edges + synthetic
    # pass-through hops so inline recreate follows real -> stg -> src (spec §7.1).
    for from_id, to_id in swap_pairs:
        if not is_staging_name(from_id.split(".")[-1]):
            continue
        real_schema, real_name = to_id.split(".", 1)
        for c in [col for col in graph.columns.values() if col.table_id == from_id]:
            real_cid = column_id(real_schema, real_name, c.name)
            _ensure_column(graph, real_cid)
            graph.column_edges.append(ColumnEdge(
                src_column_id=c.id, dst_column_id=real_cid,
                statement_id="swap", transform_kind="swap"))
            hops[real_cid] = Hop(table_id=to_id,
                                 hop_sql=f"SELECT {c.name} FROM {from_id}",
                                 parent_columns=[c.id])

    # full inline recreate per column
    def producer(col): return hops.get(col)
    def is_leaf(col):
        tid = col.rsplit(".", 1)[0]
        return tid in graph.tables and graph.tables[tid].is_source
    cycles_seen: list[str] = []
    for cid, col in graph.columns.items():
        if cid in hops:
            col.recreate_sql = inline_sql(cid, producer, is_leaf, cycles_out=cycles_seen)
    report.cycles = sorted(set(cycles_seen))

    # Enrich columns with declared data types + ordinals from the catalog (DDL or
    # Vertica). Columns with no catalog entry (e.g. ad-hoc derived names) keep
    # data_type=None and ordinal=0.
    by_table: dict[str, list[Column]] = {}
    for col in graph.columns.values():
        by_table.setdefault(col.table_id, []).append(col)
    for tbl in graph.tables.values():
        defs = resolver.resolve(tbl.schema, tbl.name)
        if not defs:
            continue
        by_name = {d.name.lower(): d for d in defs}
        for col in by_table.get(tbl.id, ()):
            d = by_name.get(col.name.lower())
            if d is not None:
                col.data_type = d.data_type
                if col.ordinal == 0:
                    col.ordinal = d.ordinal

    return graph, report
