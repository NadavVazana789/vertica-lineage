# Vertica Column Lineage — Design Spec

- **Date:** 2026-06-21
- **Status:** Approved (design); pending spec review → implementation plan
- **Approach:** A — focused custom SQL-lineage compiler + lightweight read-only viewer

## 1. Goal

Give engineers a tool to browse the Vertica DW and, for any non-`_stg` table, see its full table lineage (to `src_` and downstream), per-column lineage for every column (including columns produced by `SELECT *`), and the exact Vertica SQL to recreate any column — inlined all the way back to the `src_` tables — for debugging.

## 2. Requirements

| # | Requirement |
|---|-------------|
| 1 | Select any schema and any table within it, **excluding `*_stg` tables**. |
| 2 | For a selected table, see all tables it is built from up to `src_`, and all tables it feeds. |
| 3 | See column lineage for **every** column, **including when the producing SQL uses `SELECT *`**. |
| 4 | For each column, see the exact Vertica SQL to recreate it (debugging), inlined to `src_`, valid for Vertica syntax (e.g. `LIMIT 1 OVER (...)`). |

## 3. Key decisions (settled during brainstorming)

| Decision | Choice |
|---|---|
| SQL source of truth | Static, version-controlled **Airflow DAGs + `.sql` repo** (no query-history ingestion). |
| Schema source (for `SELECT *`) | **Live Vertica catalog** (`v_catalog.columns` / `information_schema`) via the available **dbadmin** connection — **used strictly read-only** (catalog `SELECT`s only); **falling back to repo `CREATE TABLE` DDL**; unresolved tables flagged. |
| Tool shape | Custom compiler (build time) + read-only viewer (runtime); they share only a versioned artifact file. |
| `_stg` handling | **Preserve** the `_stg` node and every `FROM *_stg` reference **verbatim** (vital for debugging); connect real tables to their sources via an explicit **swap edge** (`X_stg → X`); exclude `_stg` **only** from the browse/select list. No read rewriting. |
| Swap mechanism | `ALTER TABLE … RENAME TO` run via `SQLExecuteQueryOperator` — **visible to the parser**, so swap validation is enabled. |
| #4 recreate-SQL semantics | **Projection-pruned** (keep full FROM/JOIN/WHERE/GROUP BY, trim SELECT list). Two views: **full inline-to-`src_` via CTEs** on **column (node) select**; **per-hop** projection-pruned SQL on **clicking a column-edge line**. (Per-hop slices are the building blocks of the inline, so both are computed together.) |
| Refresh model | Batch: builder writes an artifact on a schedule; viewer is stateless. |
| Parser | `sqlglot` with a Vertica dialect, **extended** for org idioms; **fail-loud** on unparseable units. |
| Corpus | Synthetic cases authored at home; real `.sql` dropped into a pluggable `tests/corpus/` dir in the org. |
| Deployment | Builder = Airflow DAG / OpenShift CronJob; Viewer = one unprivileged container behind a Route. **Reuse the org's existing Python image** (no base image to mirror). |

## 4. Architecture

```
BUILDER (Airflow DAG / CronJob, in org)
  repo (.sql + DAGs) ─┐
                      ├─► Collector ─► Parser ─► Schema resolver ─► Lineage builder
  Vertica catalog ────┘                                                    │
                              ┌──────────────────────────────────────────────┘
                              ▼
                       _stg collapser ─► Per-column SQL extractor ─► Writer ─► artifact (DuckDB/SQLite + report JSON)
                                                                                   │
VIEWER (one unprivileged container on OpenShift)  ◄── reads artifact (read-only) ──┘
  FastAPI (graph lookups + precomputed SQL)  +  static SPA (browse / table graph / column grid)
```

Hard boundary: builder and viewer communicate **only** through the artifact file (a frozen, versioned contract). The viewer never parses SQL and never touches Vertica; the builder never serves HTTP. Each side is testable in isolation.

## 5. Components

| # | Component | Input → Output | Depends on |
|---|-----------|----------------|-----------|
| 1 | Collector | repo files → normalized SQL units (with origin: file or DAG/task) | filesystem |
| 2 | Parser | SQL text → sqlglot AST | sqlglot Vertica dialect (extended) |
| 3 | Schema resolver | table ref → ordered column list (name, type, ordinal) | Vertica catalog, repo DDL |
| 4 | Lineage builder | AST + schemas → table edges + column edges | 2, 3 |
| 5 | `_stg` collapser | raw graph → collapsed graph (canonical names) | naming convention + swap detection |
| 6 | Per-column SQL extractor | column node → full inline-to-`src_` Vertica SQL | sqlglot generator |
| 7 | Writer | graph → artifact file | DuckDB/SQLite |
| 8 | Viewer API + SPA | artifact → HTTP | FastAPI, static frontend, graph lib |

### 5.1 Collector
- Reads standalone `.sql` files and the `sql=` argument of `SQLExecuteQueryOperator` tasks in DAG Python (inline strings or file references).
- Splits `;`-separated statements (DAGs use `split_statements=True`).
- Each emitted unit records origin (file path, or dag_id/task_id) for traceability in the build report.

### 5.2 Parser
- `sqlglot` parse with the Vertica dialect, extended with custom parse/generate rules for org idioms (`LIMIT … OVER (PARTITION BY … ORDER BY …)`, windowed analytics, `MERGE`, etc.).
- Unparseable statement → recorded `UNRESOLVED` with origin and error; **skipped, never guessed**.

### 5.3 Schema resolver
- Primary: live Vertica catalog (`v_catalog.columns` / `information_schema.columns`), captured as a **snapshot** at build start.
- Connection: the org provides a **dbadmin** (superuser) connection. The builder uses it **strictly read-only** — it issues **only catalog `SELECT`s**, never DDL/DML. This is enforced in code (a guarded query helper that rejects non-`SELECT` statements) so a privileged credential can't be misused by a bug. As dbadmin, the catalog read sees **all** schemas with no grant gaps, so `SELECT *` resolution is complete across `src_` and `dw_` alike.
- Fallback: parse `CREATE TABLE` DDL from the repo (primarily the home/offline test path, or if the connection is unavailable at build time).
- Resolution order per table: catalog → repo DDL → `UNRESOLVED` (flagged; any `SELECT *` against it cannot expand).

### 5.4 Lineage builder
- For each data-producing statement, qualify columns and expand `*` against the resolved schema, then derive:
  - **table edges**: source table → target table.
  - **column edges**: source `(table, column)` → target `(table, column)`, with the transformation expression retained for #4.
- Table references are recorded with their **actual names, verbatim** — including `*_stg`. The only `_stg`-specific handling is the **swap edge** added by the collapser (§6); reads are never renamed.

Statement classification:

| Class | Examples | Produces edges? |
|-------|----------|-----------------|
| Data-producing | `INSERT … SELECT`, `CREATE TABLE AS SELECT`, `MERGE`, `UPDATE … FROM`, `CREATE VIEW AS` | yes |
| Physical plumbing | `TRUNCATE`, `ALTER TABLE … RENAME`, `DROP`, bare `CREATE TABLE` | no (recorded for validation) |

## 6. `_stg` handling: preserve, connect via swap

**Principle: the actual table named in the SQL is preserved everywhere. Reads from `*_stg` are never rewritten.** `_stg` tables are real nodes in the graph, in column edges, and in recreate-SQL; they are **excluded only from the browse/select list** (req 1). The one transformation added is recognizing the **rename swap** so real tables are not orphaned.

**Why no rewriting:** after the swap, the physical table named `orders_stg` holds the *previous* run's data, while `orders` holds the current. A downstream `… FROM orders_stg` and `… FROM orders` are therefore **different data paths**. Rewriting `orders_stg → orders` would erase that distinction — exactly the fact a debugger needs. So names are kept verbatim.

**Swap modeling.** The build pattern is:
```sql
TRUNCATE TABLE orders_stg;
INSERT INTO orders_stg SELECT … FROM src_a …;
ALTER TABLE orders, orders_stg RENAME TO orders_stg, orders;   -- the swap
```
- `INSERT INTO orders_stg SELECT … FROM src_a` → edge **`src_a → orders_stg`** (verbatim; `orders_stg` is a real node).
- The `ALTER … RENAME` swap is parsed into a **swap edge** `orders_stg → orders` (`transform_kind = swap`): the data built in `orders_stg` becomes the real table `orders`.
- Upstream traversal of `orders` therefore runs `orders → [swap] → orders_stg → src_a` — the real table reaches `src_` **without erasing the `_stg` hop** (req 2).

**Browse exclusion (req 1):** `*_stg` tables are filtered out of the schema/table picker, but remain present as source nodes in graphs and as CTEs in recreate-SQL wherever they are actually referenced.

**Edge cases:**
- **Incremental self-reference / cycle**: `INSERT INTO orders_stg SELECT … FROM orders …` is a real edge `orders → orders_stg`; combined with the swap edge `orders_stg → orders` it forms a legitimate cycle (new data built from the prior version). Graph traversal and recreate-SQL inlining (§7.1) **detect and cut** such cycles with a clear marker — never an infinite loop.
- **Swap validation**: an `INSERT INTO X_stg` with no matching `ALTER … RENAME` swap → real table `X` would be orphaned; flag it in the build report.

## 7. Column lineage, `SELECT *`, and per-column recreate-SQL

Per data-producing statement:
1. Parse → AST (Vertica dialect).
2. Qualify + expand stars via the sqlglot optimizer, fed the resolved catalog schema. `SELECT *` / `t.*` become explicit columns **before** lineage is derived → column lineage works for star selects. A column originating from `*` therefore appears explicitly by name (`SELECT column_name`).
3. Derive column edges + retain each output column's transformation expression.

### 7.1 Per-column recreate-SQL (#4)
- **Projection-pruned**: keep the producing statement's full `FROM`/`JOIN`/`WHERE`/`GROUP BY`/`QUALIFY`; reduce the `SELECT` list to the single target column (plus group-by keys required for validity). Identical row set → identical values. Aggressive pruning of joins/predicates is **not** used (it can change row multiplicity/filtering and yield wrong values — unacceptable for debugging).
- **Recursive inline to `src_`**: each intermediate table reference in that SQL is substituted with its own producing query as a **CTE**, level by level, until all references are `src_` tables. **Actual names are preserved** — an intermediate `orders_stg` becomes a CTE literally named `orders_stg`, so a `FROM orders_stg` in the chain stays visible as `orders_stg` (never silently rewritten to `orders`). Swap edges are followed transparently during inlining (recreating a real table's column inlines its `_stg` builder).
- **Leaf rule**: a table in a `src_` schema, or any table not produced by a parseable statement, is a stop point. (`_stg` tables are produced by a parseable statement, so inlining passes *through* them — preserving their names — down to `src_`.)
- **Cycle/self-ref**: the incremental `orders → orders_stg → orders` cycle (§6) and any other cycle are detected and cut with a clear marker rather than looping.
- **Two granularities, computed together:** the **single-level projection-pruned slice** for each derivation is stored on its `column_edges.hop_sql` (revealed on line-click in the UI); the **full inline-to-`src_`** query is the composition of those slices and is stored on `columns.recreate_sql` (revealed on column-select). Both precomputed at build time; the UI never generates SQL.
- Result: one runnable Vertica query reading only `src_` tables, rebuilding the column through every hop, rendered with CTEs, plus a per-hop slice on every column edge.

## 8. Artifact data model (DuckDB/SQLite)

| Entity | Key fields |
|--------|-----------|
| `statements` | id, origin (file or dag/task), raw_sql, class (data/plumbing), parse_status (ok/unresolved), error |
| `tables` | id (`schema.name`), schema, name, kind (table/view), **is_staging** (bool), origin, flags (self_ref, no_swap) |
| `columns` | id (`schema.name.col`), table_id, name, ordinal, data_type, **recreate_sql** (full inline-to-`src_`), resolved (bool) |
| `table_edges` | src_table_id, dst_table_id, statement_id, transform_kind (incl. `swap`) |
| `column_edges` | src_column_id, dst_column_id, statement_id, transform_kind (incl. `swap`), **hop_sql** (projection-pruned single-level SQL for this derivation) |
| `build_report` | unresolved units, no-swap flags, self-refs/cycle cuts, unresolved `SELECT *`, repo revision, catalog snapshot id, timestamp |
| `build_meta` | artifact version, build time, repo revision |

Upstream-to-`src_` and downstream are recursive traversals over `table_edges` (table view) and `column_edges` (column view).

## 9. Viewer (UI)

Three screens, all read-only over the FastAPI:

1. **Browse** — pick schema → table within it; list shows **canonical tables only** (`*_stg` never shown); free-text search over `schema.table`.
2. **Table view** — selected table centered; **upstream graph left toward `src_`**, **downstream graph right**; click a node to recenter. Graph lib vendored (Cytoscape.js / vis-network — bundled, no CDN). Backed by recursive `table_edges`. **`_stg` nodes are collapsed by default and expandable; whether collapsed or expanded they are clearly marked as staging** (distinct color + `stg` badge).
3. **Column view** — **same graph layout as the table view, but at column granularity.** The focus table's columns are nodes; from each column, **line(s) are drawn to the column(s) that produced it**, recursively across every hop toward `src_` (and downstream). Example: for `dw_b`, each `dw_b` column draws a line to its `dw_a` source column(s); those `dw_a` columns in turn draw lines to their `src_a` columns — the whole `src_a → dw_a → dw_b` column chain is visible at once.
   - **Clicking a line** (a column→column derivation) reveals the **SQL for that hop** — the projection-pruned single-level transformation that produced the downstream column at that step (`column_edges.hop_sql`).
   - **Selecting a column** (a node) reveals its **full inline-to-`src_` recreate-SQL** (`columns.recreate_sql`, §7.1) with a copy button.
   - **`_stg` columns/nodes follow the same rule as the table view**: collapsed by default, expandable, and clearly marked as staging (color + `stg` badge) even after expansion — so a path running through `orders_stg` is always visibly staging.

Runtime does only graph lookups + returns precomputed SQL — no parsing, no Vertica access.

## 10. Builder operations & error handling

Run model: Airflow DAG (or OpenShift CronJob), scheduled after the ETL window:
1. Resolve repo revision.
2. Snapshot Vertica catalog.
3. Run compiler.
4. Write a **new versioned artifact**; viewer **atomically switches** to it.

Error handling — **fail loud, never partial-wrong**:
- A single unparseable/unresolvable statement or column → `UNRESOLVED`, skipped, recorded with origin. Never rendered as half-right lineage.
- Build **fails hard only** on systemic errors (repo unreachable, catalog down).
- Every run emits the **build report** (§8) as JSON and a **"Build health" page** in the UI — also the in-org dialect-hardening worklist.

## 11. Testing

- **Unit tests** per component (collector, parser, schema resolver, lineage builder, `_stg` collapser, per-column SQL extractor).
- **Corpus-driven golden tests**: `tests/corpus/<case>/` = input SQL + catalog fixture + expected artifact slice. Adding a case = drop a folder. This is the pluggable directory real org SQL lands in later.
- **End-to-end** over a synthetic repo including: an `_stg` insert + `ALTER … RENAME` swap, a `SELECT *` transform, a multi-hop chain to `src_`, and a `LIMIT … OVER` construct.

## 12. Deployment & air-gapped transfer

- **Reuse the org's existing Python image** — no base image to mirror.
- Ship app code + **vendored Python wheels** (sqlglot, duckdb, fastapi, vertica client, etc.) + **bundled frontend assets** (graph lib included) + container/build files via `Docx-Pack` into the org; total well under the 2 GB cap.
- Builder runs on the existing Python image as an Airflow DAG / CronJob. Viewer runs as one unprivileged container behind a Route.

## 13. Out of scope (YAGNI)

- Query-history ingestion (input is static repo SQL).
- Off-the-shelf catalog (OpenMetadata/Marquez/DataHub) and its infra.
- Live/on-demand lineage (batch artifact only).
- Write/edit features in the viewer (read-only).
- Auth/SSO beyond the OpenShift Route default (revisit if required).

## 14. Assumptions

- `_stg` suffix reliably identifies staging tables (stripping it yields the real table name).
- The lineage build job has a Vertica **dbadmin** connection inside the org, which the builder uses strictly read-only (catalog `SELECT`s only, enforced in code).
- Transformation SQL lives in the repo (as `.sql` or `SQLExecuteQueryOperator` `sql=`), version-controlled.
- The viewer may run with the OpenShift Route's default access controls (no app-level auth in v1).
