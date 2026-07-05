# vcl — Vertica Column-Lineage: Full Project Guide

This is the single reference for understanding, maintaining, and extending the project.
It explains the architecture, every source file, the data model, the SQL-parsing/lineage
engine, the Vertica dialect extensions, the recreate-SQL composer, the viewer, the input
format, and how to make common changes. Read it top-to-bottom once; after that use the
file map and the "How to change X" section as a lookup.

For **deploying** the project in the org, see `DEPLOYMENT_GUIDE.md`.

---

## 1. What it does (one paragraph)

`vcl` reads a repository of **Airflow DAG files** (each defines a `SQLExecuteQueryOperator`
that runs one SQL file or inline SQL against Vertica), parses every SQL statement with a
**Vertica-aware sqlglot dialect**, resolves table/column schemas from a **catalog** (live
Vertica or an offline JSON snapshot), computes **table-level and column-level data
lineage**, and writes it all to a self-contained **DuckDB artifact**. A read-only FastAPI
service (`vcl serve`) then serves that artifact to a vanilla-JS single-page app that lets
users browse tables, walk upstream/downstream lineage graphs at table and column
granularity, see the exact "recreate SQL" that produces any column, highlight a column's
full ancestry, and export source/consumer columns to CSV.

The build **never crashes on bad input** and **never invents lineage**: anything it cannot
resolve (unparseable file, missing SQL, unresolved `{{params}}`, unknown schema for
`SELECT *`) is recorded in a build report and the build still exits `0`.

---

## 2. The pipeline (data flow)

```
repo/ (DAG .py + .sql)            catalog (live Vertica or snapshot.json)
        │                                     │
        ▼                                     │
 collector.collect()  ── RawSqlUnit[] ──┐     │
   (walk *.py, extract SQLExecute…       │     │
    operators, render {{params}},        │     │
    split ";", flag unresolved)          │     │
        │                                 ▼     ▼
        ▼                          schema.SchemaResolver
 sql/parse.parse_unit()  ── ParsedStatement (Statement + sqlglot AST)
   (parse with "vertica" dialect, classify data vs plumbing)
        │
        ▼
 expand.qualify_expression()  ── fully-qualified AST
   (sqlglot qualify: expand SELECT *, stamp every column with its table)
        │
        ▼
 lineage.build_statement_lineage()  ── StatementLineage
   (table edges + column edges + per-column recreate hop)
        │
        ▼
 assemble.assemble()  ── (Graph, BuildReport)
   (loop all statements, add nodes/edges, apply _stg rename-swaps,
    compose full recreate SQL per column, enrich with catalog types)
        │
        ▼
 artifact.write_artifact()  ── lineage.duckdb  (5 tables)
        │
        ▼
 viewer (serve.run → app.create_app → ArtifactRepository)  ── HTTP API + SPA
```

Everything left of the artifact is the **compiler** (`vcl build`). Everything right is the
**viewer** (`vcl serve`). They share only the DuckDB file — the viewer never imports the
compiler.

---

## 3. Core conventions (memorise these)

These are defined in `src/vcl/model.py` and assumed everywhere:

- **Identifiers are lowercased.** `table_id(schema, name)` → `"schema.name"`, and
  `column_id(schema, name, col)` → `"schema.name.col"`, both lowercased. All lookups,
  edges, and API paths use these ids.
- **Staging tables** are any table whose name ends in `_stg` (`STG_SUFFIX`,
  `is_staging_name()`). They are the target of a **rename-swap** (`ALTER TABLE live, live_stg
  RENAME TO live_stg, live`) and are **hidden from the viewer's Browse list** but shown
  (badged) inside lineage graphs. `base_name()` strips the `_stg`.
- **Source schemas** are any schema starting with `src_` (`SRC_SCHEMA_PREFIX`,
  `is_source_schema()`). These are treated as lineage leaves (the recreate composer stops
  inlining at a source table).
- **"data" vs "plumbing" statements.** Only statements that move data (INSERT…SELECT, CTAS,
  CREATE VIEW AS, MERGE, UPDATE…FROM, SELECT…INTO) produce lineage. DDL/GRANT/TRUNCATE/bare
  CREATE TABLE/rename-swaps are "plumbing" — parsed for no-crash but produce no column edges
  (the rename-swap is the one plumbing form that still contributes a table/column edge).
- **rc=0 discipline.** A build always returns 0. Unresolvable things go into the
  `BuildReport`, never an exception out of `assemble()`.

---

## 4. Directory & file map

```
pyproject.toml                 package metadata, pinned deps, `vcl` entry point, pytest config
.gitignore                     ignores *.duckdb, generated demo trees, .superpowers/
PROJECT_GUIDE.md               this file
DEPLOYMENT_GUIDE.md            org deployment runbook

src/vcl/                       the compiler + viewer package (installed as `vcl`)
  cli.py                       argparse CLI: `vcl build` and `vcl serve`; entry point main()
  model.py                     dataclasses + id helpers + naming conventions (no logic)
  collector.py                 walk repo *.py, extract SQLExecuteQueryOperator, render params
  render.py                    {{ params.KEY }} substitution + missing-key tracking
  sql/
    __init__.py                (empty)
    parse.py                   parse a RawSqlUnit → Statement + AST; classify data/plumbing
    dialect.py                 the "vertica" sqlglot dialect (Postgres base + extensions)
  expand.py                    qualify(): expand SELECT *, stamp columns with their table
  schema.py                    catalog readers (Fake/Snapshot/Vertica) + SchemaResolver
  catalog_config.py            load_catalog(): snapshot JSON vs live Vertica connection
  lineage.py                   per-statement table + column lineage (incl MERGE/UPDATE/TIMESERIES)
  recreate.py                  hop_sql() (one hop) + inline_sql() (full CTE recreate)
  stg.py                       rename-swap detection/parse + swap edges + validation
  assemble.py                  orchestrates the whole build → (Graph, BuildReport)
  artifact.py                  write the DuckDB artifact (5 tables) / read tables back
  viewer/
    __init__.py                (empty)
    serve.py                   build_app()/run(): resolve artifact, launch uvicorn
    app.py                     FastAPI app: /api/* routes + mounts the SPA at /
    repository.py              ArtifactRepository: read-only DuckDB queries + graph walks
    models.py                  pydantic response models (API contract)
    static/                    the vanilla-JS SPA (no build step)
      index.html               shell: sidebar (search+list), graph canvas, detail panel
      css/styles.css           all styling incl. light/dark theme
      js/                      ES modules (see §9)
      vendor/                  cytoscape.js + dagre + cytoscape-dagre (vendored, no CDN)

tests/                         pytest suite (unit + corpus + e2e)
  conftest.py                  shared fixtures (builds repo_min, etc.)
  corpus/cases.py              data-driven Vertica dialect compliance corpus
  test_corpus.py               runs every corpus Case: parse→roundtrip→reparse→exact edges
  test_*.py                    unit tests per module
  e2e/                         Playwright browser tests (auto-skip without chromium)
  fixtures/                    repo_min, repo_params + catalog snapshots

examples/
  dialect_demo/                the generated Vertica-dialect showcase (26 DAGs) — see §11
    generate.py                the generator (single source of truth for the demo tree)
    .gitattributes             forces LF on generated files so the drift guard holds cross-OS
    dags/, sql/, catalog.snapshot.json   generated, committed, drift-guarded
  warehouse_demo/              small hand-authored demo (DDL + DAGs + SQL)
  stress_demo/                 generator for a large (3000-col) scale demo (git-ignored output)

docs/superpowers/              specs + plans from the SDD process (design history)
```

---

## 5. Stage-by-stage deep dive

### 5.1 Collection — `collector.py`

`collect(repo_root)` walks `**/*.py` (sorted for determinism) and, for each file,
`ast.parse`s it and finds every call to `SQLExecuteQueryOperator(...)`. This is **static
analysis** — the DAGs are never executed. From each operator call it reads the **literal**
keyword args `sql=`, `dag_id=`, `task_id=`, `params=` (non-literal values are skipped —
only literal strings/dicts are understood).

- If `sql=` ends in `.sql`, the referenced file (relative to repo root) is read; if missing,
  a `RawSqlUnit` flagged `unresolved_reason="sql file not found: …"` is emitted.
- Otherwise `sql=` is treated as inline SQL.
- The SQL text goes through `render.render_params()` which substitutes `{{ params.KEY }}`
  from the operator's `params` dict. Any key **not** in `params` is left verbatim and
  recorded; statements that still contain `{{` after rendering are flagged unresolved.
- The rendered SQL is split on `;` (`_split_statements`, naive split is fine for the org's
  one-statement-per-line ETL style) into individual `RawSqlUnit`s with a global sequence
  number (`seq`, used to make statement ids `stmt-<seq>`).

**Hardening (important):** a single unparseable/undecodable `.py` (py2 leftover, stray edit,
non-UTF-8 bytes) must not crash the whole build now that DAG `.py` is the *only* collection
source. `_collect_dag_file` wraps read+`ast.parse` in `try/except (SyntaxError, ValueError)`
and emits a `RawSqlUnit(unresolved_reason="unparseable Python file: …")` instead, then keeps
going. This is exercised by the demo's `broken_dag.py` / `bad_encoding_dag.py`.

`RawSqlUnit` fields: `sql`, `origin` (`Origin(file, dag_id, task_id)`), `seq`,
`unresolved_reason`.

> `:bind` variables and any non-`{{params.X}}` text are left untouched by `render_params` —
> only the dot form `{{ params.KEY }}` is a substitution target.

### 5.2 Parsing & classification — `sql/parse.py`

`parse_unit(unit)` → `ParsedStatement(statement, expression)`.

- If the unit was already flagged unresolved, it becomes a `plumbing`/`unresolved`
  `Statement` with no AST.
- Otherwise `sqlglot.parse_one(sql, read="vertica")`. A parse error is caught and turned into
  an `unresolved` statement (fail loud into the report — never guess).
- `_classify(ast)` decides `data` vs `plumbing`:
  - `Insert` with a `Select` inside → data; bare `INSERT … VALUES` → plumbing.
  - `Create` with a `Select` (CTAS / CREATE VIEW AS) → data; bare `CREATE TABLE` → plumbing.
  - `Merge`, `Update` → data.
  - `Select` **with an `into` arg** (Vertica `SELECT … INTO newtable`) → data; a bare
    `SELECT` → plumbing.
  - `Alter`/`Drop`/`TruncateTable`/`Command` (multi-table `ALTER … RENAME` falls back to
    `Command`) → plumbing.

### 5.3 Qualification — `expand.py`

`qualify_expression(ast, resolver)` builds a `{db: {table: {col: type}}}` schema dict from
the resolver for every non-target table referenced, then calls sqlglot's
`qualify(..., expand_stars=True, qualify_columns=True)`. This:

- **expands `SELECT *`** into explicit columns (needs the catalog; if a starred table has no
  catalog entry, raises `StarUnresolved`, which `assemble` catches → `unresolved_star`
  report entry, statement skipped).
- **stamps every column** with the table/alias it belongs to, which is what makes precise
  column lineage possible downstream.

Write targets (INSERT/MERGE `Into`) are skipped when building the schema dict — they are
destinations, not sources.

### 5.4 Lineage — `lineage.py`

`build_statement_lineage(stmt, qualified)` → `StatementLineage(target, table_edges,
column_edges, output_columns, output_hop_sql)`.

- `_target_table()` finds the write destination for each statement shape (Insert `this`,
  Merge/Update/Create `this`, Select `into`).
- **Select-based statements** (INSERT…SELECT, CTAS, CREATE VIEW, SELECT…INTO): for each
  output column, call sqlglot's `lineage()` and walk the result to leaf source columns,
  emitting a `ColumnEdge` per (source col → dst col) and a `TableEdge` per source table.
  - **UNION / UNION ALL:** the body is a `Union`, not a `Select`. sqlglot's `lineage()`
    accepts a `Union` directly and walks **all** branches, so every branch contributes edges.
    Output column *names* come from the first branch. This unwrap (`inner = args["expression"]
    if Insert/Create`) applies to both the INSERT and the CTAS/CREATE-VIEW paths.
  - **TIMESERIES rule:** the custom `TimeSeries` node is invisible to sqlglot's lineage, and
    `qualify()` optimistically stamps the slice alias (`slice_ts`) onto the source table,
    producing a spurious edge. The code drops edges whose **destination** references the slice
    alias and re-points them to the `OVER (ORDER BY <time_col>)` time column (resolved through
    derived tables by `_resolve_column_origin`). TSA functions like `TS_FIRST_VALUE(val)`
    reference real columns and are handled by the normal walk.

- **MERGE / UPDATE…FROM** have no `Select` for sqlglot's lineage, so `_build_merge_update_lineage`
  hand-builds it:
  - `_merge_update_sources` gathers candidate source tables — for MERGE the target + `USING`
    relation; for UPDATE the target + `FROM` (JOINed tables nest **inside** the `from` node
    for the Vertica `UPDATE…FROM` shape, so the whole `from` node is passed to `find_all`).
  - Each assignment (`SET col = expr`, and `MERGE … WHEN NOT MATCHED INSERT (cols) VALUES
    (exprs)`) attributes the destination column to every source column in the value
    expression (`_resolve_ref` maps an alias/table + column to `(db, name, col)`). Edges into
    the target from itself are dropped (`s_id == tgt_id`).
  - `_synth_hop_sql` synthesises the per-column recreate SQL (`SELECT <value_expr> AS <col>
    FROM <resolved sources>`), because there is no Select to slice later. **No-dangling-alias
    guarantee:** qualifiers that did not resolve to a collected source (the target self-ref,
    or a subquery-source MERGE alias) are stripped from the projection, while resolved sources
    keep their qualifier and appear in `FROM`. A MERGE that sets the same column in both the
    matched-UPDATE and not-matched-INSERT branches records edges from both; the recreate is
    last-write-wins (fine for the normal upsert shape where both agree).

### 5.5 Assembly — `assemble.py`

`assemble(repo_root, resolver)` is the orchestrator that ties it all together into
`(Graph, BuildReport)`:

1. `collect` → for each unit `parse_unit`.
2. Unresolved → append to `report.unresolved`. Plumbing rename-swaps → collect swap pairs.
   Other plumbing → skipped.
3. Data statements → `qualify_expression` (catching `StarUnresolved` → `report.unresolved_star`).
4. `build_statement_lineage` → register the target table, mark `is_staging`/`self_ref`,
   compute `out_hop[col]` (the per-column hop SQL: `output_hop_sql[col]` for MERGE/UPDATE,
   else `hop_sql(qualified, col)` sliced from the Select), add table/column edges (stamping
   each column edge's `hop_sql`), and record a `Hop(table_id, hop_sql, parent_columns)` per
   output column for the recreate composer.
5. **Rename-swap column plumbing:** for each `live_stg → live` swap, the live table's columns
   *are* the staging table's columns (the swap just renames). Add swap column edges + a
   synthetic pass-through hop so the inline recreate follows `live → live_stg → src`.
   `validate_swaps` records staging targets that were built but never swapped
   (`report.no_swap`).
6. **Full inline recreate:** for every column with a hop, `inline_sql` composes the complete
   recreate query (see §7). Cut cycles are recorded in `report.cycles`.
7. **Catalog enrichment:** each column gets its declared `data_type` + `ordinal` from the
   resolver (columns with no catalog entry keep `data_type=None`, `ordinal=0`).

### 5.6 Artifact — `artifact.py`

`write_artifact(graph, report, path)` creates a DuckDB database with five tables:

| Table          | Columns |
|----------------|---------|
| `tables`       | id, schema, name, kind, is_staging, is_source, self_ref, no_swap |
| `columns`      | id, table_id, name, ordinal, data_type, recreate_sql, resolved |
| `table_edges`  | src_table_id, dst_table_id, statement_id, transform_kind |
| `column_edges` | src_column_id, dst_column_id, statement_id, transform_kind, hop_sql |
| `build_meta`   | key, value  (`report` = full JSON report; `timestamp`) |

The whole write is one transaction. The artifact is fully self-contained — the viewer needs
nothing else.

---

## 6. The Vertica dialect — `sql/dialect.py`

A sqlglot dialect built on **Postgres** (Vertica is Postgres-derived) plus Vertica-only
constructs. **It is hard-pinned to sqlglot 25.24.0** — the generator mirrors sqlglot's
internal `query_modifiers` assembly byte-for-byte, so a module-load `assert
sqlglot.__version__ == "25.24.0"` fails loud if the pin drifts. **Do not bump sqlglot
without re-verifying this file against the new version's `Generator.query_modifiers`.**

The contract for every construct: **parse → round-trip render → re-parse stable → exact
column lineage**. The `tests/corpus/` cases are that contract.

Constructs handled (Parser + Generator pairs):

- **Analytic `LIMIT n OVER (…)`** — Vertica top-k. Modeled as `AnalyticLimit(this=Limit,
  window=Window)`. Gotcha: `_parse_window` consumes the `OVER` token itself, so the parser
  must *not* consume `OVER` first (it hands a throwaway sentinel `this` to `_parse_window`).
- **`TIMESERIES <alias> AS '<interval>' OVER (…)`** — gap-fill/interpolation. Custom
  `TimeSeries` node; tokenises as a bare `VAR`, so `_parse_table_alias` refuses it (else it's
  eaten as a FROM alias) and `_parse_query_modifiers` claims it between WHERE and GROUP BY.
- **`MATCH ( [PARTITION BY] ORDER BY … DEFINE … PATTERN name AS (regex) )`** — event-series
  pattern matching, stored under the arg name **`vmatch`** to avoid colliding with sqlglot's
  native Select `match` arg. The PATTERN body is captured **verbatim** by slicing the raw SQL
  between parens (a naive token join would turn `(start mid+ fin*)` into `(start mid + fin *)`
  — reparse-stable but invalid Vertica).
- **`a.t INTERPOLATE PREVIOUS|NEXT VALUE b.t`** — event-series join predicate inside `ON`.
  Custom `Interpolate` binary node.
- **`DATEDIFF(part, start, end)`** — Postgres would render `DateDiff` as `AGE(...)` (invalid
  Vertica); a `TRANSFORMS` override renders it as Vertica's `DATEDIFF(...)`.

The **`query_modifiers` override** is the delicate part: when a Select carries `timeseries`
or `vmatch`, it reproduces sqlglot 25.24.0's modifier assembly exactly and inserts the
TIMESERIES line (after WHERE, before GROUP BY) and the MATCH line (after HAVING). Rendering
each clause from its own AST node — instead of substring-splicing the finished SQL — means a
subquery/derived-table/string-literal containing `GROUP BY`/`LIMIT` can never capture the
splice. When no custom clause is attached it defers entirely to the base impl (byte-for-byte
unchanged for all existing shapes).

The trailing bare `Vertica` reference at the bottom of the file registers the dialect on
import; every module that parses does `import vcl.sql.dialect  # noqa: F401`.

---

## 7. Recreate SQL — `recreate.py`

Two levels:

- **`hop_sql(qualified, output_column)`** — the SQL for **one hop**: the single-column
  projection that produces `output_column` at this statement. It slices the matching
  projection out of the Select (keeping GROUP BY intact). **UNION-aware:** if the query body
  is a `Union`, it unwraps like the lineage builder does and slices **each branch** to the
  output column's position, preserving the UNION — so the per-edge SQL shows every branch's
  source, consistent with the column edges. Used both for `column_edges.hop_sql` (the
  per-edge panel) and as the building block for the full recreate.

- **`inline_sql(column, producer, is_leaf)`** — the **full recreate**: a `WITH … SELECT`
  that inlines every hop back to source (`src_`) tables, one CTE per intermediate table.
  It does a post-order walk of the column's ancestry (`producer(col)` yields the `Hop`),
  builds one CTE per table (bare table name as alias, schema-qualified only on name
  collisions), rewrites references to upstream CTEs to their aliases, preserves `_stg` names
  verbatim, and cuts cycles with a `/* cycle: … */ SELECT NULL` sentinel.
  - **Multi-column UNION composition:** a UNION table can't merge projections into one
    Select (each branch has its own column expressions). `inline_sql` keeps each referenced
    column's per-branch single-column union and `_compose_union_body` **zips** them back
    together so every arm projects the same columns (matched arms) — otherwise a downstream
    table reading ≥2 columns from a union target would produce invalid mismatched-arm SQL.

The recreate for a column is stored in `columns.recreate_sql` and shown in the viewer's SQL
panel.

---

## 8. Schema & catalog — `schema.py`, `catalog_config.py`

`SchemaResolver(primary, fallback).resolve(schema, name)` returns a list of `ColumnDef(name,
data_type, ordinal)` or `None`, trying primary then fallback. Catalog readers:

- **`SnapshotCatalog`** — offline JSON (`{"catalog_snapshot": {"tables": {"schema.name":
  [{name,data_type,ordinal}, …]}}}`). Used by tests and offline builds. Keys must be
  `schema.name` (dot-checked).
- **`VerticaCatalog`** — live, over a `vertica_python` connection. **SELECT-only** (guards
  that every issued statement starts with `select`); reads `v_catalog.columns`.
- **`FakeCatalog`** — in-memory, for unit tests.

`catalog_config.load_catalog(path)` picks the reader from the file: a JSON object with a
top-level `catalog_snapshot` key → `SnapshotCatalog`; anything else is treated as a
`vertica_python` connection config and connects live (`vertica_python` is imported only on
that path, so offline builds don't need it). `load_vertica_catalog` is a back-compat alias.

Building **without `--catalog`** is allowed: the resolver returns `None` for everything, so
`SELECT *` can't be expanded (→ `unresolved_star`) and columns have no declared types, but
lineage for explicit columns still works and the build is rc=0.

---

## 9. The viewer

### 9.1 API — `viewer/app.py`, `viewer/repository.py`, `viewer/models.py`, `viewer/serve.py`

`serve.build_app(path)` opens the artifact read-only via `ArtifactRepository` and builds a
FastAPI app; `run()` launches uvicorn. `create_app` mounts the SPA at `/` **last** so
`/api/*` wins. Endpoints (all read-only):

| Method + path | Returns |
|---|---|
| `GET /api/health` | timestamp + full build report |
| `GET /api/schemas` | distinct non-staging schemas |
| `GET /api/tables?schema=&q=` | non-staging tables (optional schema filter + `id LIKE` search) |
| `GET /api/tables/{id}` | one table summary |
| `GET /api/tables/{id}/columns` | that table's columns |
| `GET /api/tables/{id}/graph?direction=` | table-level lineage subgraph |
| `GET /api/columns/{id}/graph?direction=` | column-level lineage subgraph |
| `GET /api/tables/{id}/column-graph?direction=` | all columns of a table + their lineage |
| `GET /api/columns/{id}/recreate` | the column's full recreate SQL |
| `GET /api/column-edges/hop?src=&dst=` | one edge's hop SQL |

`direction` ∈ `upstream|downstream|both`. Graph walks (`_walk_tables`/`_walk_columns`) are
BFS with a visited-set (cycle-safe) and an edge-dedup set. **`ArtifactRepository` is
read-only and SELECT-only**; it shares one DuckDB connection and runs each query on its own
`cursor()` (DuckDB's documented thread-safe pattern). Response shapes are the pydantic
models in `models.py` (note `TableSummary.schema_` is aliased to `schema` on the wire since
`schema` is a pydantic-reserved name).

> **`tables()`/`schemas()` deliberately exclude `is_staging` rows** (`WHERE NOT is_staging`).
> Staging tables never appear in Browse; they only appear inside a graph, badged. This is by
> design, not a bug.

### 9.2 SPA — `viewer/static/`

Vanilla ES modules, **no build step**, Cytoscape.js + dagre vendored under `static/vendor/`
(no CDN — CSP/offline friendly). `index.html` is the shell (sidebar search + table list, a
`#cy` graph canvas, a detail panel for columns/SQL/health, a right-click context menu).
`js/main.js` is the controller (state = current table, direction, expanded-staging set;
navigation history/Back; render-token guard so a slow fetch can't clobber a newer graph;
theme toggle persisted in localStorage). Module responsibilities:

- `api.js` — thin fetch wrapper for the endpoints above.
- `browse.js` — sidebar: schema list, search, table selection.
- `tableview.js` / `graph.js` / `compound.js` — render the Cytoscape lineage graph
  (dagre layout, staging shown as compound/expandable nodes).
- `tableinfo.js` — the table's column list in the detail panel.
- `sqlpanel.js` — shows a column's recreate SQL / an edge's hop SQL + Copy button.
- `highlight.js` — click a column/edge → highlight its full upstream ancestry, dim the rest
  (client-side via Cytoscape `.predecessors()`); click background to clear.
- `contextmenu.js` — right-click a table → open/recenter it.
- `csvexport.js` / `csv.js` — build + download the source-columns / consumer-columns CSV.
- `health.js` — the build-health panel (renders the report).

After editing any static JS, **hard-refresh (Ctrl+Shift+R)** — ES modules cache.

---

## 10. Input format (how the org's ETL is represented)

A **repo** passed to `vcl build --repo` is a directory of Airflow DAG files. Each relevant
DAG constructs a `SQLExecuteQueryOperator`:

```python
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

op = SQLExecuteQueryOperator(
    task_id='sensor_gap_fill', dag_id='sensor_gap_fill',
    sql='sql/04_sensor_gap_fill.sql',           # or inline SQL text
    params={'tgt': 'metrics.sensor_gap_filled', 'src': 'iot.readings_raw'})
```

The referenced SQL uses `{{ params.KEY }}` for every table reference:

```sql
INSERT INTO {{params.tgt}}
SELECT slice_ts, TS_FIRST_VALUE(reading_val) AS reading_val
FROM {{params.src}}
TIMESERIES slice_ts AS '1 minute' OVER (ORDER BY reading_ts);
```

Only **literal** `sql=`/`params=` are understood (static analysis, no DAG execution). The
**catalog** supplies column names/types/ordinals — either a live Vertica connection config
or an offline snapshot JSON (§8). Column lineage for explicitly-named columns works without a
catalog; `SELECT *` expansion and declared types require one.

---

## 11. The dialect demo — `examples/dialect_demo/`

A generated showcase: `generate.py` emits 26 themed Airflow DAGs (`dags/`), their SQL
(`sql/`), and a catalog snapshot — one Vertica construct each (TIMESERIES, INTERPOLATE,
MATCH + quantified pattern, analytic LIMIT OVER, MERGE, UPDATE…FROM, CTAS, CTAS+UNION,
SELECT INTO, UNION, RANK/NTILE/ROW_NUMBER/LAG, DATEDIFF, two `_stg` rename-swaps, plumbing
CREATE PROJECTION/GRANT). Every table reference is parameterised via `{{params.*}}`. Stray
files (`_helpers.py`, `config.py`, `__init__.py` + intentionally `broken_dag.py` /
`bad_encoding_dag.py`) exercise the collector hardening (build stays rc=0, broken files
flagged unresolved).

**It is generator-sourced.** After editing `generate.py`, re-run it to regenerate
`dags/`, `sql/`, `catalog.snapshot.json` — a drift-guard test (`test_examples_dialect_demo.py
::test_committed_tree_matches_generator`) compares the committed tree to a fresh regeneration
**byte-for-byte**. `generate.py` writes **LF** (`newline="\n"`) and
`examples/dialect_demo/.gitattributes` forces `eol=lf` so `core.autocrlf` can't rewrite the
files to CRLF on Windows checkouts and break the guard. `lineage.duckdb`, `report.json`,
`build_report.json` are git-ignored.

Build + serve the demo (PowerShell; **delete the old `.duckdb` first** — build won't
overwrite it, and `serve` holds a Windows file lock while running):

```powershell
Remove-Item examples\dialect_demo\lineage.duckdb -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe examples\dialect_demo\generate.py
.\.venv\Scripts\vcl.exe build --repo examples\dialect_demo --out examples\dialect_demo\lineage.duckdb --catalog examples\dialect_demo\catalog.snapshot.json
.\.venv\Scripts\vcl.exe serve --artifact examples\dialect_demo\lineage.duckdb    # http://127.0.0.1:8000
```

---

## 12. Developer workflow

### Setup (home / Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"          # compiler + viewer + tests
# optional: .\.venv\Scripts\python.exe -m pip install -e ".[e2e]"; .\.venv\Scripts\python.exe -m playwright install chromium
```

Extras (`pyproject.toml`): `vertica` (vertica-python, prod live catalog), `viewer`
(fastapi+uvicorn), `dev` (pytest+viewer+httpx), `e2e` (pytest-playwright).

### Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q          # ~190s; includes a ~65-75s scale test
```

- **Unit** tests cover each module. **`tests/corpus/`** is the data-driven Vertica dialect
  compliance suite (`test_corpus.py` runs every `Case`: parse → round-trip render →
  re-parse-stable → exact edge set, plus `expected_sql_contains` to catch "reparses cleanly
  but invalid Vertica"). **`tests/e2e/`** are Playwright browser tests that **auto-skip**
  when chromium/playwright is absent, so the org CI stays green without a browser.
- `test_examples_dialect_demo.py` builds the demo and asserts the drift guard + real lineage.

### Windows gotchas (from hard experience)

- **Use the PowerShell tool for the venv**, not the Bash tool: Bash mangles
  `.\.venv\Scripts\python.exe` into `..venvScriptspython.exe: command not found`. Bash is
  fine for `git`/`grep`/`ls`.
- **`vcl build` won't overwrite an existing `.duckdb`** (`Table "tables" already exists`) —
  delete it first.
- **`vcl serve` holds a Windows file lock** on the `.duckdb` for its whole lifetime — stop
  it before rebuilding, and restart it after (it loads the artifact once at startup).
- Commit messages: end with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. A
  PowerShell here-string piped to `git commit -F -` prepends a UTF-8 BOM to the subject —
  write the message to a temp file and `git commit -F file` instead.

---

## 13. How to change common things

- **Add a Vertica SQL construct** (new function/clause): extend `sql/dialect.py`
  (Parser hook + Generator method or a `TRANSFORMS` entry). Add a `Case` to
  `tests/corpus/cases.py` (parse+roundtrip+expected edges). If it needs bespoke lineage
  (like TIMESERIES), add a rule in `lineage.py`. Keep sqlglot pinned; if you must bump it,
  re-verify the `query_modifiers` mirror.
- **Add a new statement type to lineage**: extend `_classify` (`sql/parse.py`),
  `_target_table` (`lineage.py`), and route it in `build_statement_lineage`.
- **Add an API endpoint**: add a `repository.py` method (SELECT-only) + a route in `app.py`
  + a response model in `models.py`; add a test in `test_viewer_api.py`.
- **Change the artifact schema**: edit `_SCHEMA` + the insert rows in `artifact.py` and the
  matching reads in `repository.py` (they must stay in lock-step).
- **Change how tables/columns are identified as staging/source**: `model.py`
  (`STG_SUFFIX`/`SRC_SCHEMA_PREFIX`), which flows everywhere via `is_staging_name`/
  `is_source_schema`.
- **Change the recreate output**: `recreate.py` (`hop_sql` for one hop, `inline_sql` for the
  full CTE). Tests in `test_recreate_hop.py` / `test_recreate_inline.py` / `test_swap_inline.py`.

Always follow TDD (write the failing test first) — the corpus and recreate tests are precise
enough that a red test tells you exactly what "correct" means.

---

## 14. Known limitations / deferred items (all safe-failing — never fabricate lineage)

- **MERGE INSERT** assumes a `Tuple` shape for its `(cols) VALUES (exprs)`; a sqlglot AST
  shape change would silently drop those INSERT edges (not crash) — version-coupled to the
  25.x pin.
- **`_resolve_ref`** resolves an *unqualified* MERGE/UPDATE column to the first source
  (which includes the target) → it can under-attribute unqualified source refs.
- **`_emit`** applies the file-level missing-`{{params}}`-keys union to every statement still
  carrying `{{` (cosmetic for the org's one-statement-per-file style).
- **MERGE/UPDATE recreate** does not force-quote a reserved-word column alias (e.g. a column
  literally named `order`) — matches the existing recreate convention.
- **`collect()`** `ast.parse`s every `*.py` in the repo (broad sweep); non-DAG helpers just
  yield no operators and parse failures are caught. Fine at the org's scale.

None of these crash the build or invent edges; they only ever under-report in exotic shapes.
```
