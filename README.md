# vcl — Vertica Column-Lineage

`vcl` reads a repository of **Airflow DAGs** (each runs SQL against Vertica), parses every
statement with a **Vertica-aware SQL dialect**, resolves schemas from the **Vertica catalog**
(live or an offline snapshot), computes **table- and column-level data lineage**, and writes
it to a self-contained **DuckDB artifact**. A read-only web app then lets you browse tables,
walk upstream/downstream lineage at table *and* column granularity, see the exact SQL that
produces any column, highlight a column's full ancestry, and export source/consumer columns
to CSV.

Two design guarantees: the build **never crashes on bad input** and **never invents
lineage** — anything it can't resolve is recorded in a build report and the build still exits
`0`.

```
repo (DAG .py + .sql) ─┐
                       ├─▶  vcl build  ─▶  lineage.duckdb  ─▶  vcl serve  ─▶  web UI + JSON API
Vertica catalog ───────┘
```

## Quick start

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"          # Windows: .\.venv\Scripts\pip install -e ".[dev]"

# Build the artifact from a repo of DAGs, resolving schemas from a catalog
vcl build --repo <repo-dir> --out lineage.duckdb --catalog <catalog.json> --report report.json

# Serve the lineage website + read-only API
vcl serve --artifact lineage.duckdb        # http://127.0.0.1:8000
```

`--catalog` is either a live Vertica connection config or an offline snapshot JSON (a JSON
with a top-level `catalog_snapshot` key). Building without `--catalog` works but can't expand
`SELECT *` or attach declared types.

## Try the demo

The `examples/dialect_demo/` showcase generates 26 Airflow DAGs, one Vertica construct each
(TIMESERIES, MATCH, INTERPOLATE, analytic `LIMIT … OVER`, MERGE, `UPDATE … FROM`, CTAS,
CTAS+UNION, `SELECT … INTO`, window functions, staging rename-swaps, and more):

```powershell
# Windows / PowerShell (delete the old artifact first — build won't overwrite it)
Remove-Item examples\dialect_demo\lineage.duckdb -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe examples\dialect_demo\generate.py
.\.venv\Scripts\vcl.exe build --repo examples\dialect_demo --out examples\dialect_demo\lineage.duckdb --catalog examples\dialect_demo\catalog.snapshot.json
.\.venv\Scripts\vcl.exe serve --artifact examples\dialect_demo\lineage.duckdb
```

Then open <http://127.0.0.1:8000>. (Staging `_stg` tables are hidden from the Browse list by
design — open a live table like `sales.customers` to see its staging node badged in the
graph.)

## Testing

```bash
.venv/bin/python -m pytest -q     # Windows: .\.venv\Scripts\python.exe -m pytest -q
```

Unit tests per module, a data-driven **Vertica dialect compliance corpus**
(`tests/corpus/` — parse → round-trip → re-parse-stable → exact lineage), and Playwright
browser tests that **auto-skip** when a browser isn't installed. ~190s (includes a scale
test).

## How it works (the short version)

`collect` (walk DAG `.py`, extract `SQLExecuteQueryOperator`, render `{{params}}`) →
`parse` (Vertica dialect, classify data vs plumbing) → `qualify` (expand `SELECT *`, stamp
columns) → `lineage` (table + column edges, incl. MERGE/UPDATE/TIMESERIES/UNION) →
`assemble` (apply `_stg` rename-swaps, compose recreate SQL, enrich with catalog types) →
`artifact` (DuckDB) → `viewer` (FastAPI API + vanilla-JS SPA, Cytoscape.js graphs).

## Documentation

- **[PROJECT_GUIDE.md](PROJECT_GUIDE.md)** — full architecture and developer reference:
  every file, the data model, the lineage engine, the Vertica dialect internals, the
  recreate-SQL composer, the viewer, and how to make common changes. Enough to fix or extend
  anything yourself.
- **[DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)** — deploying in the org: build/serve roles,
  catalog configuration, OpenShift templates (CronJob + Deployment), artifact publishing,
  monitoring via `/api/health`, and a troubleshooting runbook.

## Requirements & pins

Python ≥ 3.11. Core deps are version-pinned; **`sqlglot` is hard-pinned to `25.24.0`** —
the Vertica dialect mirrors that version's internals and asserts it at import, so bumping
sqlglot is a deliberate, re-verified code change, not a routine upgrade. Optional extras:
`vertica` (live catalog), `viewer` (FastAPI/uvicorn), `dev` (tests), `e2e` (Playwright).

## Layout

```
src/vcl/            compiler (collect→parse→lineage→assemble→artifact) + viewer (API + SPA)
tests/              unit + corpus + e2e; fixtures
examples/           dialect_demo (generated showcase), warehouse_demo, stress_demo
docs/               design specs + plans
PROJECT_GUIDE.md    full architecture/developer reference
DEPLOYMENT_GUIDE.md org deployment runbook
```
