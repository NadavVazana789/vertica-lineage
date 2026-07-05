# CSV Source-Columns Export — Design

Date: 2026-06-28
Branch: feat/spa-ux
Status: Approved (brainstorming), pending implementation plan

## Summary

Add a button to the lineage viewer that downloads a CSV describing, for the
currently selected table, which columns cross the lineage boundary between it
and each related table. The button is **direction-aware**: it follows the
toolbar's existing `lineage:` dropdown (`#dir-toggle`).

- **upstream** selected → download one CSV of the selected table's *source* tables.
- **downstream** selected → download one CSV of the selected table's *consumer* tables.
- **both** selected → download two CSVs (one upstream, one downstream).

This is a **frontend-only** feature. No backend, API, repository, or model
changes. It reuses the existing `GET /api/tables/{table_id}/column-graph`
endpoint (exposed in JS as `api.tableColumnGraph(tableId, direction)`).

## Semantics

Each CSV row is one related table. Both files use the identical header:

```
schema,table,columns_used
```

The meaning of `columns_used` mirrors across direction — in both cases it is
the **provider** table's columns that flow into the consuming relationship:

- **Upstream CSV** — `(schema, table)` is a source table; `columns_used` is that
  **source table's** columns used in creating the selected table.
- **Downstream CSV** — `(schema, table)` is a consumer table; `columns_used` is the
  **selected table's** columns used by that consumer.

Common rules for both directions:

- Rows ordered by `schema`, then `table`.
- The focus (selected) table is never a row.
- Staging tables (`*_stg`, node `is_staging === true`) are **never a row**, but
  reach still passes **through** them: the walk is transitive, so a non-staging
  ancestor/descendant sitting behind a staging hop still appears as a row with its
  real columns. Only the staging table itself is omitted.
- `columns_used` is the sorted, de-duplicated set of column names for that row,
  joined by `, ` into a single CSV field.

## Aggregation

The two directions need different mechanics, both computed client-side from a
single graph fetch.

### Upstream — group-by

`api.tableColumnGraph(tableId, "upstream")` returns all column nodes upstream of
the selected table (plus the selected table's own columns) and the column→column
edges among them. By construction every node whose `table_id !== focus` is an
ancestor that feeds the selected table.

1. Drop nodes whose `table_id === focus`.
2. Drop nodes whose `is_staging === true` (staging is never a row; its non-staging
   ancestors are already separate nodes in the transitive graph).
3. Group remaining nodes by `table_id`; collect their `name`s.
4. Emit one row per group.

### Downstream — reachability

`api.tableColumnGraph(tableId, "downstream")` returns all column nodes downstream
of the selected table and the edges among them. Here we must report the
*selected* table's columns, attributed per consumer table, so a plain group-by is
wrong — reachability is required.

1. Build a forward adjacency map `src_column_id -> [dst_column_id, ...]` from the
   edges.
2. For each focus-table column `f` (a node whose `table_id === focus`), BFS
   forward over **all** edges (traversal passes through staging nodes). Every
   reached column node `d` belongs to some table `Y`; record `Y -> f.name` only
   when `Y !== focus` **and** `d.is_staging === false`. Staging nodes are still
   traversed so consumers behind them are reached — they are just not recorded.
3. Group the recorded pairs by `Y`; collect the focus column names.
4. Emit one row per consumer table `Y`.

This attributes the selected table's columns to transitive consumers reached
through staging, without listing the staging tables themselves.

## Frontend changes

### `index.html`
- Add a `Download sources CSV` button to `#toolbar`, `disabled` by default.

### New module `js/csv.js`
Small, independently testable helpers:
- `csvEscape(field)` — wrap in quotes when the field contains a comma, quote, or
  newline; double any internal quotes (RFC-4180 style).
- `toCsv(header, rows)` — join a header array and array-of-arrays into CSV text.
- `downloadCsv(filename, text)` — create a `Blob`, a temporary
  `<a download=…>`, click it, and revoke the object URL.

### New aggregation functions (in `csv.js` or a sibling module)
- `upstreamRows(colGraph, focusTableId)` → `[[schema, table, columns_used], …]`
- `downstreamRows(colGraph, focusTableId)` → `[[schema, table, columns_used], …]`

Each row's `schema`/`table` derive from the node `table_id` (`schema.table`),
matching how the rest of the SPA splits ids.

### Wiring (`main.js` / `tableview.js`)
- Track the currently selected `tableId`; enable the button on selection, disable
  it when nothing is selected.
- On click, read `#dir-toggle`:
  - `upstream`: fetch `tableColumnGraph(tableId, "upstream")`, build rows,
    `downloadCsv("<schema>.<table>_sources.csv", …)`.
  - `downstream`: fetch `tableColumnGraph(tableId, "downstream")`, build rows,
    `downloadCsv("<schema>.<table>_consumers.csv", …)`.
  - `both`: do both fetches and downloads.

### Caveat
When direction is `both`, two downloads fire in quick succession; some browsers
show a one-time "allow multiple downloads" prompt. Acceptable for a local,
single-user tool.

## Testing

Playwright e2e (runs at home where chromium is installed; auto-skips in the
air-gapped org suite, consistent with all other SPA tests). Use a fixture
artifact with a known multi-hop chain including a staging table and at least one
column name containing a comma or quote (to exercise escaping).

- **upstream**: select a table, set dropdown to upstream, click button, capture
  the download; assert the source tables and their `columns_used`, that the
  non-staging grandparent **behind** a staging hop appears while the staging table
  itself does **not**, exclusion of the focus table, and correct escaping of the
  comma/quote name.
- **downstream**: set dropdown to downstream, click; assert the consumer tables
  and that `columns_used` lists the **selected** table's columns, that a consumer
  reached **through** a staging table is included while the staging table itself
  is absent.
- **both**: set dropdown to both, click; assert two files are produced and each
  is correct.
- **button state**: disabled before any table is selected, enabled after.

## Out of scope

- No server-side CSV endpoint.
- No export of SQL, data types, or transform kinds — columns only.
- No configuration of delimiter/encoding; UTF-8 CSV with `, `-joined column lists.
