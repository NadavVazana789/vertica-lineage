# Airflow Param Resolution & DAG-Driven Collection — Design

Date: 2026-06-29
Branch: feat/spa-ux (compiler work; same branch as current iteration)
Status: Approved (brainstorming), pending implementation plan

## Summary

The compiler must resolve Airflow Jinja parameters when reconstructing SQL.
Real ETL SQL lives in `.sql` files executed by `SQLExecuteQueryOperator`s whose
`params={...}` supply values like `{{params.table}}`. Two kinds of placeholder
appear:

- `{{params.X}}` — Jinja, resolved from the operator's `params` dict.
- `:bind` (e.g. `insert_time > :date`) — a DB bind; **kept verbatim** in the
  reconstructed SQL.

Because a `.sql` file's meaning depends on the operator that runs it, **SQL
collection becomes DAG-driven**: we walk the DAGs, and for each operator load
its `.sql` (or inline SQL), render `{{params.X}}` from that operator's params,
keep `:binds`, and emit statements. A file run by two operators with different
params becomes **two independent SQLs**.

This removes the current standalone `.sql` filesystem walk. Schema/catalog in
prod already comes from the live Vertica catalog (`--catalog`); the DDL-from-
`.sql` fallback (only ever a test convenience, not prod-faithful) is removed. To
let tests and offline builds supply schema without a live Vertica, a small
**offline catalog snapshot** reader is added behind the existing `CatalogReader`
seam.

### Deployment context (why this shape)

`vcl` runs **in the org on OpenShift**, building against the **live Vertica
catalog** on a schedule (≈daily) plus on-demand, and serves the lineage website.
There is no home/offline production build. The offline snapshot is therefore a
**test-only** schema source, not a product workflow — there is no export
command and no dual production path beyond `--catalog` accepting a snapshot file.

## Goals / Non-goals

**Goals**
- Resolve `{{params.X}}` per operator from statically-readable literal `params`.
- Keep `:binds` verbatim.
- Treat one `.sql` run by N operators (different params) as N SQLs.
- DAG-driven collection; drop the standalone `.sql` walk and DDL-from-`.sql`.
- Provide an offline catalog snapshot reader so tests/fixtures build without
  live Vertica.
- Flag anything unresolvable (missing param key, missing file) in
  `BuildReport.unresolved`; the build still succeeds.

**Non-goals**
- Full Jinja: only `{{params.X}}` (dot form) is supported. No filters,
  conditionals, `{{ ds }}`, `var.value`, bracket form. (Confirmed: the org uses
  no other Jinja.)
- No catalog **export** command (prod connects live).
- No change to lineage/recreate algorithms beyond feeding them resolved SQL.
- Non-literal `params` values (computed, variables, function calls) are out of
  scope — only literal `str` values are read.

## Architecture

```
DAGs (.py) ──walk──> operators ──load+render──> RawSqlUnit[] ──parse──> Statement
                          │                          │
                  params (literal dict)     unresolved_reason?
                          │                          │
                  render_params() ─ missing keys ───┘ (flagged, build still ok)

schema: --catalog ──> load_catalog() ──> VerticaCatalog (conn config)   [prod]
                                    └──> SnapshotCatalog (snapshot .json) [tests/offline]
```

## Components

### 1. Renderer — `src/vcl/render.py` (new)

Pure function, no IO:

```
PARAM_RE = re.compile(r"\{\{\s*params\.(\w+)\s*\}\}")

def render_params(text: str, params: dict[str, str]) -> tuple[str, list[str]]:
    """Substitute {{ params.KEY }} from `params`. Returns (rendered_text,
    missing_keys). A KEY not in params is left in place verbatim and reported
    in missing_keys (deduped, in first-seen order). :binds and all other text
    are untouched."""
```

- Only the dot form `{{ params.KEY }}` (optional inner whitespace) is matched.
- `missing_keys` empty ⇒ fully resolved.
- Idempotent on text with no `{{params.…}}`.

### 2. Collector — `src/vcl/collector.py` (rewrite of file walking)

`RawSqlUnit` gains one field:

```
@dataclass
class RawSqlUnit:
    sql: str
    origin: Origin
    seq: int
    unresolved_reason: Optional[str] = None   # new; set => parse short-circuits
```

`collect(repo_root)` walks **only** `*.py` DAG files (no `*.sql` walk). For each
`SQLExecuteQueryOperator` call:

1. AST-extract `sql` (literal `str`), `dag_id`, `task_id`, and `params`.
   `params` is read from an `ast.Dict` literal: keys and values that are string
   `ast.Constant`s become `{key: value}`. Non-literal entries are skipped (their
   keys will read as missing if referenced).
2. **Resolve the SQL source:**
   - `sql` value ends with `.sql` ⇒ **path relative to repo root**. Load
     `<repo_root>/<sql>`. If absent ⇒ emit a single unit with
     `unresolved_reason="sql file not found: <path> (dag=<id>, task=<id>)"` and
     `origin(file=<path>, dag_id, task_id)`.
   - otherwise ⇒ **inline** SQL (rare); the literal string is the SQL text;
     `origin(file=<dag .py path>, dag_id, task_id)`.
3. **Render:** `rendered, missing = render_params(text, params)`.
4. **Split** `rendered` into statements (existing `_split_statements`). For each
   statement, emit a `RawSqlUnit(sql=stmt, origin=…, seq=…)`. If the statement
   still contains an unrendered `{{` (i.e. it carried a missing key), set
   `unresolved_reason="unresolved param(s) {{params.K}}… (file=<f>, dag=<id>,
   task=<id>)"` naming the keys from `missing` present in that statement.

Origins distinguish the two-operators-one-file case: each operator yields its
own units (own `task_id`, own rendered text), and the global `seq` counter makes
statement ids unique downstream — so the same file run twice with different
params produces two independent statement sets. No dedup.

### 3. Parser — `src/vcl/sql/parse.py`

`parse_unit` gains a short-circuit at the top:

```
if unit.unresolved_reason:
    st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql,
                   kind="plumbing", parse_status="unresolved",
                   error=unit.unresolved_reason)
    return ParsedStatement(statement=st, expression=None)
```

The existing sqlglot try/except is unchanged. `assemble` already appends
`parse_status=="unresolved"` statements to `report.unresolved` — no change there.

### 4. Offline catalog snapshot — `src/vcl/schema.py` + `src/vcl/catalog_config.py`

New reader in `schema.py`, mirroring `FakeCatalog` but file-loaded:

```
class SnapshotCatalog:
    def __init__(self, data: dict[str, list[ColumnDef]]): ...   # keyed by table_id
    @classmethod
    def from_obj(cls, obj: dict) -> "SnapshotCatalog": ...      # parse snapshot JSON
    def columns(self, schema: str, name: str) -> Optional[list[ColumnDef]]:
        return self._data.get(table_id(schema, name))
```

Snapshot JSON format (disambiguated from a connection config by the top-level
`catalog_snapshot` key):

```json
{
  "catalog_snapshot": {
    "version": 1,
    "tables": {
      "src_sales.orders_raw": [
        {"name": "order_id", "data_type": "INT", "ordinal": 1},
        {"name": "amount",   "data_type": "INT", "ordinal": 2}
      ]
    }
  }
}
```

`catalog_config.py` gains `load_catalog(path) -> CatalogReader`:

```
def load_catalog(path):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if "catalog_snapshot" in obj:
        return SnapshotCatalog.from_obj(obj)
    import vertica_python                 # prod-only; only on the live path
    return VerticaCatalog(lambda: vertica_python.connect(**obj))
```

`load_vertica_catalog` is folded into / replaced by `load_catalog`.

### 5. CLI — `src/vcl/cli.py`

`cmd_build` no longer builds a DDL catalog from `collect()`:

```
from vcl.catalog_config import load_catalog
catalog = load_catalog(args.catalog) if args.catalog else None
resolver = SchemaResolver(primary=catalog, fallback=None)
graph, report = assemble(str(repo), resolver)
```

The `_looks_like_ddl` helper and `DdlCatalog.from_sql_texts(collect(...))` wiring
are removed from the CLI. `DdlCatalog` itself stays in `schema.py` (used by unit
tests that pass DDL text directly). Prod always passes `--catalog`; a build with
no `--catalog` resolves no schema (columns get no types; star-selects become
`unresolved_star`) — acceptable since prod never runs that way.

## Data flow (end to end)

1. `collect(repo)` → rendered `RawSqlUnit[]` (some flagged `unresolved_reason`).
2. `parse_unit` → `Statement` (+ expression) or unresolved.
3. `assemble` → graph + report; `--catalog` (snapshot or live) supplies column
   types/ordinals; unresolved units land in `report.unresolved`.
4. `write_artifact` → duckdb; viewer serves it (unchanged).

## Error handling / edge cases

- **Missing param key** → statement unresolved, named in report; build succeeds.
- **Missing `.sql` file** → one unresolved unit naming the path/dag/task.
- **`:binds`** → preserved (sqlglot parses them; verified `WHERE ts > :date`
  round-trips under the vertica dialect).
- **Non-literal `params` entry** → skipped; if its key is referenced it reads as
  missing → unresolved (never crashes the AST walk).
- **Same file, two operators, different params** → two SQLs (by design).
- **Inline SQL** (rare) → still rendered through `render_params`.

## Migration (breaking: every `vcl build` input changes)

Dropping the `.sql` walk means all repos consumed by `vcl build` must become
DAG-driven + carry a snapshot for offline schema:

- **`tests/fixtures/repo_min`**: add `catalog.snapshot.json` (the 5 tables'
  columns/types previously in `ddl/all.sql`); add DAG operator(s) referencing
  `sql/build_orders.sql` (the orders INSERT + swap); keep `build_report.py`
  inline. Remove `ddl/all.sql`. The same SQL still runs, so the resulting graph
  (and existing viewer/e2e assertions on `dw.orders`, `src_sales.orders_raw`,
  `dw.orders_stg`, types `INT`) is unchanged.
- **`tests/conftest.py` `built_artifact`**: pass
  `--catalog tests/fixtures/repo_min/catalog.snapshot.json`.
- **`tests/test_collector.py`**: rewrite for DAG-driven collection (operator-
  referenced `.sql` is loaded + rendered; inline operator SQL collected;
  standalone `.sql` is NOT collected).
- **`tests/test_cli_build.py`**: pass `--catalog <snapshot>`; assertions
  otherwise unchanged.
- **`tests/test_scale.py` `_gen_repo`**: generate DAG operators referencing the
  generated build `.sql` and emit a `catalog.snapshot.json` for all `t` tables
  (instead of `ddl/all.sql` + standalone `sql/build.sql`); build with
  `--catalog`.
- **Example repos `examples/warehouse_demo`, `examples/stress_demo`**: migrate to
  DAG operators + snapshot so `vcl serve`/manual UI still works. (Lower priority;
  may be a trailing task — they are demo data, not tests.)

## New test fixture — `tests/fixtures/repo_params`

A prod-faithful param repo + `catalog.snapshot.json`:
- A DAG operator running `sql/build_a.sql` with `params={"target":"dw.a",
  "src":"src_x.raw"}` where the SQL is
  `INSERT INTO {{params.target}} SELECT id, ts FROM {{params.src}} WHERE ts > :date;`
- The **same** `sql/build_a.sql` referenced by a **second** operator with
  `params={"target":"dw.b","src":"src_y.raw"}` → two SQLs into `dw.a` and `dw.b`.
- A third operator referencing a SQL with `{{params.missing}}` not in its params
  → appears in `report.unresolved`.

## Testing

- **Renderer unit** (`tests/test_render.py`): substitutes present keys (repeated,
  whitespace variants); preserves `:binds` and other text; reports missing keys
  in order; idempotent when no params.
- **Collector** (`tests/test_collector.py`, rewritten): operator→`.sql` path
  loaded + rendered with right `origin`; inline operator SQL rendered; the two-
  operators-one-file case yields two unit sets with different rendered SQL +
  distinct origins; missing file → `unresolved_reason`; standalone `.sql` not
  collected.
- **Parse** (`tests/test_parse.py` add): a unit with `unresolved_reason`
  short-circuits to an unresolved `Statement` carrying that reason, no sqlglot.
- **Snapshot catalog** (`tests/test_schema.py` add): `SnapshotCatalog.from_obj`
  resolves columns; `load_catalog` returns `SnapshotCatalog` for a snapshot file
  and (without connecting) selects the live path for a connection config.
- **Integration** (`tests/test_cli_build.py` + a param build test): build
  `repo_params` with `--catalog`; assert lineage into `dw.a`/`dw.b` (two-operator
  split), `:date` preserved in the recreate SQL, and the missing-param statement
  present in `report.unresolved`. Existing `repo_min`/scale/e2e suites stay green
  post-migration.

## Out of scope
- Catalog export command; any home/offline production build.
- General Jinja, bracket-form params, computed param values.
- Resolving `:binds` to values (intentionally preserved).
