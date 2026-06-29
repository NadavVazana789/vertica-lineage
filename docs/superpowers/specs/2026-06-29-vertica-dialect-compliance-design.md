# Vertica Dialect Compliance — Design

Date: 2026-06-29
Branch: feat/spa-ux (compiler work; same branch as current iteration)
Status: Approved (brainstorming), pending implementation plan

## Summary

The compiler must parse, faithfully regenerate, and extract correct column
lineage for **the full data-flow surface of the Vertica SQL dialect**, not just
the handful of constructs currently exercised. Today the parser is `sqlglot`
with a Vertica dialect built on the Postgres base plus a single custom node
(`AnalyticLimit` for `LIMIT n OVER (...)`), and dialect coverage is literally two
tests. Real org ETL SQL uses far more: Vertica-exclusive clauses (`TIMESERIES`,
`MATCH`, event-series-join `INTERPOLATE`, analytic `LIMIT…OVER`, `SELECT…INTO`),
the full analytic/aggregate function set, and Vertica scalar functions and types.
Any construct that fails to parse, regenerates as invalid/Postgres-flavored SQL,
or yields wrong column edges is a correctness defect: the viewer shows
*regenerated* SQL (`recreate.py`) and a *column-lineage graph*, so both the
round-trip and the lineage must be right.

This design establishes a **data-driven compliance corpus** (`tests/corpus/`) as
the contract, and an incremental, category-by-category hardening of `dialect.py`
(parser + generator) and `lineage.py` (column-edge extraction) until every
category in the documented data-flow taxonomy has representative passing cases.

### Deployment context (why this shape)

`vcl` runs **in the org on OpenShift**, building against the **live Vertica
catalog** on a schedule (≈daily) plus on-demand, and serves the lineage website.
The SQL it ingests is whatever the org's Airflow DAGs actually run — arbitrary
Vertica. A construct the compiler mishandles silently degrades or breaks lineage
for a real production table. The corpus is offline/pure (no DB, no catalog) so it
runs in the org suite, fast and deterministic.

### Reuse-first

Per project principle, this is **not** a new parser. We extend the existing
`sqlglot` Vertica dialect (Postgres base) — the same seam already used for
`AnalyticLimit`. Custom work is confined to: (a) new `exp.Expression` nodes +
Parser/Generator methods in `dialect.py` for clauses sqlglot's Postgres base
cannot model, and (b) lineage rules in `lineage.py` for those custom nodes.
Everything sqlglot already handles is verified, not reimplemented.

## Goals / Non-goals

### Goals
- A `tests/corpus/` compliance corpus: each case is `{ sql, expected_columns,
  expected_edges }`, driven by one parametrized pytest.
- For every case, the harness asserts **parse** (`read=vertica`) → **round-trip**
  (`.sql(vertica)` is valid Vertica) → **re-parse stability** (the regenerated
  SQL parses to the same tree) → **lineage** (exact expected column edges).
- Cover every category in the data-flow taxonomy (below) with representative
  cases; extend `dialect.py` / `lineage.py` for each gap, test-first.
- Plumbing/admin statements (`COPY`, `CREATE PROJECTION`, `GRANT`, etc.) classify
  as `plumbing` and never crash the build.
- Full suite stays green after every phase (baseline `101 passed`).

### Non-goals
- No literal proof of "every byte Vertica accepts." "100%" is operationalized as
  *every taxonomy category has representative passing cases tracked in the
  corpus*; new idioms found later become new corpus rows (the seam stays open).
- No lineage for plumbing statements (they carry no column data flow).
- No changes to the viewer, collector, catalog, or build pipeline beyond what a
  dialect/lineage fix strictly requires.
- No semantic execution / query results — purely static parse + lineage.

## The compliance taxonomy (definition of "100%")

Derived from the Vertica SQL Reference (SELECT clause order:
`WITH → SELECT → INTO → FROM → WHERE → TIMESERIES → GROUP BY → HAVING → MATCH →
set-ops → ORDER BY → OFFSET → LIMIT(OVER) → FOR UPDATE`). Each category must have
representative passing corpus cases.

| Group | Categories |
|---|---|
| **Expressions** | casts (`::`, `CAST`), Vertica scalar fns (`DECODE`, `NVL`/`NVL2`, `ZEROIFNULL`/`NULLIFZERO`, `SPLIT_PART`, `REGEXP_*`, `DATEDIFF`/`TIMESTAMPADD`/`ADD_MONTHS`, `GREATEST`/`LEAST`, `INSTR`, …), `CASE`, `\|\|` concat, Vertica data types/literals, `INTERVAL` |
| **Aggregates / analytics** | window fns (`LAG`/`LEAD`/`FIRST_VALUE`/`NTILE`/`RANK`/`PERCENTILE_*`/`RATIO_TO_REPORT`), frames (`ROWS`/`RANGE BETWEEN`), named `WINDOW` clause, `LISTAGG`, `APPROXIMATE_*`, `MEDIAN`, `GROUPING SETS`/`ROLLUP`/`CUBE` |
| **Query shape** | CTEs + `WITH RECURSIVE`, set ops (`UNION`/`INTERSECT`/`EXCEPT`), all JOIN types incl. `NATURAL`/`CROSS`, correlated/scalar/`IN`/`EXISTS` subqueries, `DISTINCT ON`, derived tables |
| **Vertica-exclusive clauses** | analytic `LIMIT…OVER` (✅ done), `TIMESERIES … OVER (…)` (+ `TS_FIRST_VALUE`/`TS_LAST_VALUE`), `MATCH` (PARTITION/ORDER/DEFINE/PATTERN), event-series-join `INTERPOLATE PREVIOUS/NEXT VALUE`, `SELECT…INTO` |
| **Statement types** | `CTAS` (+ segmentation / temp variants), `CREATE VIEW AS`, `INSERT…SELECT`, `MERGE`, `UPDATE…FROM` |
| **Plumbing (no-crash only)** | `COPY`, `CREATE PROJECTION`, `GRANT`, admin DDL — classify `plumbing`, never crash |

## Architecture

### Components

- **`tests/corpus/`** — the compliance corpus. Cases live as structured Python
  data (a list of case records) grouped by category, importable by the runner.
  Each record: `id` (stable string), `sql` (Vertica SQL), `target` (the table the
  statement builds, when applicable), `expected_columns` (output column names),
  `expected_edges` (set of `(src_col_id, dst_col_id)`), and an optional
  `schema`/catalog stub when lineage needs column resolution. Plumbing cases set
  `expected_kind="plumbing"` and assert no-crash only.
- **`tests/test_corpus.py`** — one parametrized test over all corpus cases. Pure:
  no DuckDB, no live catalog. Uses a small in-memory schema stub fed to
  `sqlglot` qualification where a case requires column resolution.
- **`src/vcl/sql/dialect.py`** — extended per category: new `exp.Expression`
  nodes + `Parser`/`Generator` methods for clauses Postgres base cannot model
  (the existing `AnalyticLimit` is the template).
- **`src/vcl/lineage.py`** — extended with rules that extract source columns from
  the new custom nodes (e.g. `TIMESERIES` `time-expr`, `MATCH`
  `PARTITION BY`/`DEFINE` columns, analytic `LIMIT…OVER` partition/order cols),
  since `sqlglot.lineage` does not understand custom nodes.

### Data flow (per corpus case)

```
case.sql
   │  sqlglot.parse_one(read="vertica")          ── assert: no ParseError
   ▼
 <tree>
   │  .sql(dialect="vertica")                    ── assert: valid Vertica text
   ▼
 regenerated_sql
   │  sqlglot.parse_one(regenerated, read="vertica")
   ▼
 <tree2>                                          ── assert: tree2 == tree (re-parse stable)
   │  build_statement_lineage(stmt, qualified)
   ▼
 StatementLineage                                ── assert: column_edges == case.expected_edges
```

### The fix-loop (three failure modes)

1. **Parse fails** — construct absent from Postgres base. Add a custom node +
   extend `Parser` in `dialect.py`.
2. **Round-trip fails** — parses but regenerates wrong/invalid SQL. Add the
   matching `Generator` method so `.sql(vertica)` emits valid Vertica that
   re-parses to the same tree.
3. **Lineage wrong/empty** — parses + round-trips but `sqlglot.lineage` can't see
   the custom node. Add a lineage rule in `lineage.py` to pull source columns
   from the node's args. This is the substantive work for the exclusive clauses.

Every case is added **test-first**: write the corpus row → red → fix
dialect/lineage → green.

## Phasing (each phase = one reviewed SDD task)

- **Phase 0 — harness:** build `tests/corpus/` + `tests/test_corpus.py` with ~5
  seed cases (incl. the existing `LIMIT…OVER`, a plain SELECT, a CTE). Establishes
  the contract and the re-parse-stability assertion.
- **Phase 1 — expressions & types:** verify-and-fill; mostly handled by Postgres
  base, flushes out function-mapping gaps cheaply.
- **Phase 2 — query shape:** CTEs/recursive, set ops, joins, subqueries, grouping
  sets, window frames / named windows.
- **Phase 3 — Vertica-exclusive clauses:** `TIMESERIES`, `MATCH`, event-series
  `INTERPOLATE` join, `SELECT…INTO`. The hard parser + generator + lineage work.
- **Phase 4 — statement types & plumbing guard:** `MERGE`, `UPDATE…FROM`, CTAS
  variants; assert plumbing classifies safely and never crashes.

Exact grammar for each category is researched from the Vertica SQL Reference
during its phase.

## Error handling
- A case that should parse but raises is a hard test failure (caught by the
  parse assertion).
- Plumbing cases assert `_classify` returns `plumbing` and that no exception
  escapes — they do **not** assert lineage.
- Round-trip corruption is caught by the re-parse-stability assertion, not by
  fragile string equality on the regenerated SQL.

## Testing
- The corpus runner is pure/offline (no catalog, no DuckDB) — fast, deterministic,
  runs unconditionally in the org suite.
- Lineage assertions use **exact expected edge sets**, never "non-empty."
- Tree equality for re-parse stability uses sqlglot's structural comparison.
- Full suite must remain green (`101 passed` baseline) after every phase; the
  corpus adds parametrized cases on top.

## Open questions / risks
- **Tree-equality granularity:** sqlglot tree equality may be stricter than
  semantic equality (e.g. incidental arg ordering). If a faithful round-trip
  trips it, the harness compares the canonicalized regenerated SQL string instead
  for that case, documented inline. Decide per-case during Phase 0.
- **Lineage through custom nodes:** `sqlglot.lineage` walks the standard tree;
  custom clause columns (TIMESERIES/MATCH) need explicit extraction. Phase 3
  carries the most uncertainty and may split into sub-tasks per clause.
- **Function mapping:** some Vertica scalar functions map to different sqlglot
  expression classes than the Postgres default; round-trip may rename them.
  Phase 1 surfaces these; fixes are Generator overrides.
