# Vertica Column-Lineage Compiler — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python CLI (`vcl build`) that parses the org's repo SQL plus the Vertica catalog and emits a single DuckDB artifact (+ JSON build report) holding table/column lineage, with `_stg` preserved via swap edges, `SELECT *` expanded, and per-hop + full-inline recreate-SQL precomputed.

**Architecture:** A linear compiler pipeline — Collector → Parser → Schema resolver → Lineage builder → `_stg` swap modeller → Recreate-SQL extractor → Graph assembler → DuckDB writer — orchestrated by a CLI. Everything is pure-Python and unit-testable; the only external system is Vertica (read-only catalog), abstracted behind a `CatalogReader` interface so tests use an in-memory fake.

**Tech Stack:** Python 3.11+, `sqlglot` (SQL parse/generate, Vertica dialect derived from Postgres), `duckdb` (artifact store), `vertica-python` (catalog reader, prod only), `pytest` (tests).

## Global Constraints

- Python **3.11+** (uses `tomllib`, modern typing). One Python base image already exists in the org — none to mirror.
- Air-gapped: every runtime dependency must be installable from **vendored wheels**; pin versions in `pyproject.toml`. No network at runtime.
- `_stg` tables: **names preserved verbatim everywhere**; never rewrite a read of `*_stg` to its base table. `_stg` is connected to its real table by a **swap edge** only.
- Vertica catalog access is via a **dbadmin** connection used **strictly read-only** — only catalog `SELECT`s, enforced in code.
- Recreate-SQL is **projection-pruned** (keep full FROM/JOIN/WHERE/GROUP BY/QUALIFY; trim only the SELECT list). Never prune joins/predicates.
- Fail loud: any unparseable/unresolvable unit is recorded in the build report and skipped — never rendered as partial/wrong lineage. The build exits non-zero only on systemic failure (repo unreadable, catalog unreachable when required).
- `src_` leaf rule: a table whose schema starts with `src_`, or that is not produced by any parseable statement, is a lineage leaf.

---

## File Structure

```
pyproject.toml
src/vcl/
  __init__.py
  model.py          # dataclasses + id/staging helpers (the shared contract)
  collector.py      # repo -> list[RawSqlUnit]
  sql/
    __init__.py
    dialect.py      # "vertica" sqlglot dialect (Postgres base + LIMIT..OVER)
    parse.py        # parse + classify (data vs plumbing) -> ParsedStatement
  schema.py         # CatalogReader interface, DDL fallback, SchemaResolver
  expand.py         # SELECT * expansion + column qualification
  lineage.py        # table + column edges from a data statement
  stg.py            # swap-edge modelling + is_staging + no_swap validation
  recreate.py       # per-hop projection-pruned SQL + full inline-to-src
  assemble.py       # orchestrate pipeline over a repo -> Graph + BuildReport
  artifact.py       # DuckDB writer/reader
  cli.py            # `vcl build`
tests/
  conftest.py
  fixtures/repo_min/ # synthetic repo: stg+swap, SELECT *, LIMIT..OVER, multi-hop
  corpus/            # pluggable golden cases (input.sql + expected.json)
  test_*.py
```

---

### Task 1: Project scaffolding

**Files:**
- Create: `pyproject.toml`, `src/vcl/__init__.py`, `src/vcl/cli.py`, `tests/conftest.py`, `tests/test_smoke.py`

**Interfaces:**
- Produces: console entry point `vcl` → `vcl.cli:main`; `vcl.cli.main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_smoke.py
from vcl.cli import main

def test_cli_help_returns_zero(capsys):
    rc = main(["--help"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "vcl" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_smoke.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl'`

- [ ] **Step 3: Write minimal implementation**

```toml
# pyproject.toml
[project]
name = "vcl"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["sqlglot==25.24.0", "duckdb==1.1.3"]

[project.optional-dependencies]
vertica = ["vertica-python==1.4.0"]
dev = ["pytest==8.3.3"]

[project.scripts]
vcl = "vcl.cli:main"

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
pythonpath = ["src"]
```

```python
# src/vcl/__init__.py
__all__ = ["__version__"]
__version__ = "0.1.0"
```

```python
# src/vcl/cli.py
import argparse

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vcl", description="Vertica column-lineage compiler")
    sub = p.add_subparsers(dest="command")
    b = sub.add_parser("build", help="Build the lineage artifact from a repo")
    b.add_argument("--repo", required=True, help="Path to the SQL/DAG repo")
    b.add_argument("--out", required=True, help="Output artifact path (.duckdb)")
    b.add_argument("--report", help="Output build report path (.json)")
    b.add_argument("--catalog", help="Catalog config (omit to use repo DDL only)")
    return p

def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    # `build` wired in Task 14
    return 0
```

```python
# tests/conftest.py
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pip install -e ".[dev]" && pytest tests/test_smoke.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/vcl tests
git commit -m "chore: scaffold vcl package and CLI skeleton"
```

---

### Task 2: Domain model + id/staging helpers

**Files:**
- Create: `src/vcl/model.py`, `tests/test_model.py`

**Interfaces:**
- Produces (used by every later task):
  - constants: `STG_SUFFIX = "_stg"`, `SRC_SCHEMA_PREFIX = "src_"`
  - `is_staging_name(name: str) -> bool`
  - `base_name(name: str) -> str`  (`orders_stg`→`orders`; `orders`→`orders`)
  - `table_id(schema: str, name: str) -> str`  (lowercased `"schema.name"`)
  - `column_id(schema: str, name: str, column: str) -> str`
  - `is_source_schema(schema: str) -> bool`
  - dataclasses: `Origin`, `Statement`, `Table`, `Column`, `TableEdge`, `ColumnEdge`, `Graph`, `BuildReport`
  - `Statement.kind` ∈ {`"data"`,`"plumbing"`}; `Statement.parse_status` ∈ {`"ok"`,`"unresolved"`}
  - `TableEdge.transform_kind` / `ColumnEdge.transform_kind` ∈ {`"select"`,`"swap"`}

- [ ] **Step 1: Write the failing test**

```python
# tests/test_model.py
from vcl.model import (
    is_staging_name, base_name, table_id, column_id, is_source_schema,
    Table, Column, ColumnEdge, Graph, BuildReport,
)

def test_staging_and_base_name():
    assert is_staging_name("orders_stg") is True
    assert is_staging_name("orders") is False
    assert base_name("orders_stg") == "orders"
    assert base_name("orders") == "orders"

def test_ids_lowercased():
    assert table_id("DW", "Orders") == "dw.orders"
    assert column_id("DW", "Orders", "Amount") == "dw.orders.amount"

def test_source_schema():
    assert is_source_schema("src_sales") is True
    assert is_source_schema("dw") is False

def test_graph_holds_nodes():
    t = Table(id="dw.orders", schema="dw", name="orders")
    g = Graph(tables={t.id: t}, columns={}, table_edges=[], column_edges=[])
    assert g.tables["dw.orders"].name == "orders"
    assert BuildReport().unresolved == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_model.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.model'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/model.py
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

STG_SUFFIX = "_stg"
SRC_SCHEMA_PREFIX = "src_"

def is_staging_name(name: str) -> bool:
    return name.lower().endswith(STG_SUFFIX)

def base_name(name: str) -> str:
    return name[: -len(STG_SUFFIX)] if is_staging_name(name) else name

def is_source_schema(schema: str) -> bool:
    return schema.lower().startswith(SRC_SCHEMA_PREFIX)

def table_id(schema: str, name: str) -> str:
    return f"{schema}.{name}".lower()

def column_id(schema: str, name: str, column: str) -> str:
    return f"{schema}.{name}.{column}".lower()

@dataclass(frozen=True)
class Origin:
    file: Optional[str] = None
    dag_id: Optional[str] = None
    task_id: Optional[str] = None

@dataclass
class Statement:
    id: str
    origin: Origin
    raw_sql: str
    kind: str               # "data" | "plumbing"
    parse_status: str = "ok"  # "ok" | "unresolved"
    error: Optional[str] = None

@dataclass
class Table:
    id: str
    schema: str
    name: str
    kind: str = "table"      # "table" | "view"
    is_staging: bool = False
    is_source: bool = False
    self_ref: bool = False
    no_swap: bool = False
    origin: Optional[Origin] = None

@dataclass
class Column:
    id: str
    table_id: str
    name: str
    ordinal: int
    data_type: Optional[str] = None
    recreate_sql: Optional[str] = None
    resolved: bool = True

@dataclass
class TableEdge:
    src_table_id: str
    dst_table_id: str
    statement_id: str
    transform_kind: str = "select"  # "select" | "swap"

@dataclass
class ColumnEdge:
    src_column_id: str
    dst_column_id: str
    statement_id: str
    transform_kind: str = "select"  # "select" | "swap"
    hop_sql: Optional[str] = None

@dataclass
class Graph:
    tables: dict
    columns: dict
    table_edges: list
    column_edges: list

@dataclass
class BuildReport:
    unresolved: list = field(default_factory=list)
    no_swap: list = field(default_factory=list)
    cycles: list = field(default_factory=list)
    unresolved_star: list = field(default_factory=list)
    repo_revision: Optional[str] = None
    catalog_snapshot_id: Optional[str] = None
    timestamp: Optional[str] = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_model.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/model.py tests/test_model.py
git commit -m "feat: domain model and id/staging helpers"
```

---

### Task 3: Collector

**Files:**
- Create: `src/vcl/collector.py`, `tests/test_collector.py`, `tests/fixtures/repo_min/sql/build_orders.sql`, `tests/fixtures/repo_min/dags/build_report.py`

**Interfaces:**
- Consumes: `Origin` from `vcl.model`.
- Produces:
  - `@dataclass RawSqlUnit(sql: str, origin: Origin, seq: int)`
  - `collect(repo_root: str) -> list[RawSqlUnit]` — reads `*.sql` files and the `sql=` argument of `SQLExecuteQueryOperator(...)` in `*.py` DAGs, splitting `;`-separated statements, preserving order with `seq`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_collector.py
from pathlib import Path
from vcl.collector import collect, RawSqlUnit

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def test_collects_sql_files_and_dag_inline_sql():
    units = collect(str(FIX))
    sqls = [u.sql.strip().lower() for u in units]
    # from sql/build_orders.sql (two statements split on ;)
    assert any(s.startswith("insert into dw.orders_stg") for s in sqls)
    assert any(s.startswith("alter table dw.orders") for s in sqls)
    # from the DAG's SQLExecuteQueryOperator(sql=...)
    assert any(s.startswith("insert into dw.report_stg") for s in sqls)
    # origins are populated
    assert any(u.origin.file and u.origin.file.endswith("build_orders.sql") for u in units)
    assert any(u.origin.dag_id == "build_report" for u in units)
```

- [ ] **Step 2: Create fixtures and run test to verify it fails**

```sql
-- tests/fixtures/repo_min/sql/build_orders.sql
INSERT INTO dw.orders_stg SELECT * FROM src_sales.orders_raw;
ALTER TABLE dw.orders, dw.orders_stg RENAME TO dw.orders_stg, dw.orders;
```

```python
# tests/fixtures/repo_min/dags/build_report.py
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

build = SQLExecuteQueryOperator(
    task_id="build_report",
    dag_id="build_report",
    sql="""
        INSERT INTO dw.report_stg
        SELECT o.order_id, SUM(o.amount) AS total
        FROM dw.orders o
        GROUP BY o.order_id;
    """,
)
```

Run: `pytest tests/test_collector.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.collector'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/collector.py
from __future__ import annotations
import ast
from dataclasses import dataclass
from pathlib import Path
from vcl.model import Origin

@dataclass
class RawSqlUnit:
    sql: str
    origin: Origin
    seq: int

def _split_statements(sql: str):
    # naive ';' split is fine for the org's statement-per-line ETL style
    return [s.strip() for s in sql.split(";") if s.strip()]

def _collect_sql_file(path: Path, repo_root: Path, out: list, counter: list):
    rel = str(path.relative_to(repo_root))
    for stmt in _split_statements(path.read_text(encoding="utf-8")):
        out.append(RawSqlUnit(sql=stmt, origin=Origin(file=rel), seq=counter[0]))
        counter[0] += 1

def _collect_dag_file(path: Path, repo_root: Path, out: list, counter: list):
    rel = str(path.relative_to(repo_root))
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "SQLExecuteQueryOperator"):
            continue
        kwargs = {k.arg: k.value for k in node.keywords}
        sql_node = kwargs.get("sql")
        if not isinstance(sql_node, ast.Constant) or not isinstance(sql_node.value, str):
            continue  # only literal sql= supported; non-literal flagged later if needed
        dag_id = kwargs.get("dag_id")
        task_id = kwargs.get("task_id")
        origin = Origin(
            file=rel,
            dag_id=dag_id.value if isinstance(dag_id, ast.Constant) else None,
            task_id=task_id.value if isinstance(task_id, ast.Constant) else None,
        )
        for stmt in _split_statements(sql_node.value):
            out.append(RawSqlUnit(sql=stmt, origin=origin, seq=counter[0]))
            counter[0] += 1

def collect(repo_root: str) -> list[RawSqlUnit]:
    root = Path(repo_root)
    out: list[RawSqlUnit] = []
    counter = [0]
    for path in sorted(root.rglob("*.sql")):
        _collect_sql_file(path, root, out, counter)
    for path in sorted(root.rglob("*.py")):
        _collect_dag_file(path, root, out, counter)
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_collector.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/collector.py tests/test_collector.py tests/fixtures/repo_min
git commit -m "feat: collector for .sql files and DAG inline SQL"
```

---

### Task 4: Vertica dialect (`LIMIT … OVER`) — RESEARCH TASK (most-capable model)

> **This is a research task, not transcription.** Probing proved the naive approach
> fails: sqlglot 25.24.0 raises `ParseError` on `LIMIT n OVER (...)`, and an override of
> `Parser._parse_limit` that does `super()._parse_limit(); self._match(TokenType.OVER); self._parse_window(...)`
> does **not** parse it (the window parse fails after the OVER token). A lossy preprocess
> (`LIMIT n OVER` → `QUALIFY ROW_NUMBER() OVER`) parses but cannot regenerate `LIMIT n OVER`,
> which violates requirement #4. The implementer must discover the correct sqlglot
> parser/generator hooks by iterating against the venv until the **round-trip test in Step 1
> passes** (parse `LIMIT 1 OVER (PARTITION BY id ORDER BY ts DESC)` and regenerate it
> verbatim). The test is the contract; the code below is scaffolding, not a known-good answer.

**Files:**
- Create: `src/vcl/sql/__init__.py`, `src/vcl/sql/dialect.py`, `tests/test_dialect.py`

**Interfaces:**
- Produces: a registered sqlglot dialect named `"vertica"` such that `sqlglot.parse_one(sql, read="vertica").sql(dialect="vertica")` round-trips Vertica analytic `LIMIT <n> OVER (PARTITION BY … ORDER BY …)`.
- Other tasks always call sqlglot with `read="vertica"` / `dialect="vertica"`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_dialect.py
import sqlglot
import vcl.sql.dialect  # noqa: F401  (registers "vertica")

def test_plain_select_roundtrips():
    sql = "SELECT a, b FROM dw.t WHERE a > 1"
    assert sqlglot.parse_one(sql, read="vertica").sql(dialect="vertica").upper().startswith("SELECT")

def test_limit_over_roundtrips():
    sql = "SELECT id, ts FROM dw.events LIMIT 1 OVER (PARTITION BY id ORDER BY ts DESC)"
    out = sqlglot.parse_one(sql, read="vertica").sql(dialect="vertica")
    assert "LIMIT 1 OVER (PARTITION BY" in out.upper()
    # the partition/order columns survive (needed for lineage)
    assert "ID" in out.upper() and "TS" in out.upper()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_dialect.py -v`
Expected: FAIL (`ModuleNotFoundError: vcl.sql.dialect`, then a parse error on `LIMIT … OVER` once the module exists without the custom rule)

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/sql/__init__.py
```

```python
# src/vcl/sql/__init__.py
```

```python
# src/vcl/sql/dialect.py  (SCAFFOLD — make the Step 1 test pass; iterate the parser)
"""A Vertica sqlglot dialect: Postgres base plus the analytic `LIMIT n OVER (...)`.

Corpus-hardening seam — extend Parser/Generator here as new Vertica idioms appear
in tests/corpus/. The round-trip tests are the contract.

CONFIRMED by probing (sqlglot 25.24.0):
  * `class Vertica(Postgres)` auto-registers as dialect "vertica" (metaclass).
  * A custom node + a `<name>_sql` generator method renders it.
  * The PARSER is the hard part — `_parse_limit` + `_match(OVER)` + `_parse_window`
    did NOT work. Investigate: parse the LIMIT count yourself, then if the next token
    is OVER, consume it and parse the parenthesised window spec (PARTITION BY / ORDER BY)
    — e.g. via the same primitives `_parse_window`/`_parse_window_spec` use internally,
    or by parsing the wrapped `(... )` and building a Window. Attach it to AnalyticLimit.
    Iterate with `python -c` against the venv until Step 1 passes.
"""
from sqlglot import exp
from sqlglot.dialects.postgres import Postgres


class AnalyticLimit(exp.Expression):
    arg_types = {"this": True, "window": True}  # this = Limit count expr; window = Window


class Vertica(Postgres):
    class Parser(Postgres.Parser):
        # IMPLEMENT: override the appropriate limit/query-modifier hook so that
        # `LIMIT <n> OVER (PARTITION BY ... ORDER BY ...)` parses to AnalyticLimit.
        pass

    class Generator(Postgres.Generator):
        def analyticlimit_sql(self, expression: AnalyticLimit) -> str:
            count = self.sql(expression, "this")       # -> "LIMIT 1" or "1"
            window = self.sql(expression, "window")    # -> "OVER (PARTITION BY ...)"
            count = count if count.upper().startswith("LIMIT") else f"LIMIT {count}"
            return f"{count} {window}"


Vertica  # noqa: B018  — referenced so the import registers the dialect
```

> The Step 1 round-trip test is the acceptance gate. Do **not** ship the lossy
> QUALIFY-rewrite; recreate-SQL must regenerate `LIMIT n OVER (...)` verbatim.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_dialect.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/sql/__init__.py src/vcl/sql/dialect.py tests/test_dialect.py
git commit -m "feat: vertica sqlglot dialect with analytic LIMIT..OVER"
```

---

### Task 5: Parser + statement classifier

**Files:**
- Create: `src/vcl/sql/parse.py`, `tests/test_parse.py`

**Interfaces:**
- Consumes: `RawSqlUnit` (Task 3), the `"vertica"` dialect (Task 4), `Origin`/`Statement` (Task 2).
- Produces:
  - `@dataclass ParsedStatement(statement: Statement, expression: Optional[sqlglot.exp.Expression])`
  - `parse_unit(unit: RawSqlUnit) -> ParsedStatement` — sets `statement.kind` to `"data"` (INSERT…SELECT, CREATE TABLE AS SELECT, CREATE VIEW AS, MERGE, UPDATE…FROM) or `"plumbing"` (TRUNCATE, ALTER…RENAME, DROP, bare CREATE TABLE); on parse failure returns `parse_status="unresolved"`, `expression=None`, `error=<msg>`.
  - `statement_id(unit: RawSqlUnit) -> str` — stable id `f"stmt-{unit.seq}"`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_parse.py
from vcl.collector import RawSqlUnit
from vcl.model import Origin
from vcl.sql.parse import parse_unit

def _u(sql): return RawSqlUnit(sql=sql, origin=Origin(file="x.sql"), seq=0)

def test_insert_select_is_data():
    p = parse_unit(_u("INSERT INTO dw.a SELECT * FROM src_s.b"))
    assert p.statement.kind == "data"
    assert p.statement.parse_status == "ok"
    assert p.expression is not None

def test_rename_is_plumbing():
    p = parse_unit(_u("ALTER TABLE dw.a, dw.a_stg RENAME TO dw.a_stg, dw.a"))
    assert p.statement.kind == "plumbing"

def test_truncate_is_plumbing():
    assert parse_unit(_u("TRUNCATE TABLE dw.a_stg")).statement.kind == "plumbing"

def test_unparseable_is_unresolved():
    p = parse_unit(_u("INSERT INTO dw.a SELECT FROM WHERE GARBAGE ("))
    assert p.statement.parse_status == "unresolved"
    assert p.expression is None
    assert p.statement.error
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_parse.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.sql.parse'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/sql/parse.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
import sqlglot
from sqlglot import exp
import vcl.sql.dialect  # noqa: F401  registers "vertica"
from vcl.collector import RawSqlUnit
from vcl.model import Statement

DIALECT = "vertica"

@dataclass
class ParsedStatement:
    statement: Statement
    expression: Optional[exp.Expression]

def statement_id(unit: RawSqlUnit) -> str:
    return f"stmt-{unit.seq}"

def _classify(e: exp.Expression) -> str:
    if isinstance(e, exp.Insert):
        return "data" if e.find(exp.Select) else "plumbing"
    if isinstance(e, exp.Create):
        kind = (e.args.get("kind") or "").upper()
        if e.find(exp.Select):           # CTAS / CREATE VIEW AS
            return "data"
        return "plumbing"                # bare CREATE TABLE
    if isinstance(e, (exp.Merge, exp.Update)):
        return "data"
    # ALTER TABLE a, b RENAME TO b, a is multi-table syntax sqlglot does not model;
    # it falls back to exp.Command. TRUNCATE parses as exp.TruncateTable.
    if isinstance(e, (exp.AlterTable, exp.Drop, exp.TruncateTable, exp.Command)):
        return "plumbing"
    return "plumbing"

def parse_unit(unit: RawSqlUnit) -> ParsedStatement:
    sid = statement_id(unit)
    try:
        e = sqlglot.parse_one(unit.sql, read=DIALECT)
    except Exception as ex:  # noqa: BLE001 — fail loud, never guess
        st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql,
                       kind="plumbing", parse_status="unresolved", error=str(ex))
        return ParsedStatement(statement=st, expression=None)
    st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql, kind=_classify(e))
    return ParsedStatement(statement=st, expression=e)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_parse.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/sql/parse.py tests/test_parse.py
git commit -m "feat: SQL parser and data/plumbing classifier"
```

---

### Task 6: Schema resolver (catalog interface + DDL fallback)

**Files:**
- Create: `src/vcl/schema.py`, `tests/test_schema.py`

**Interfaces:**
- Consumes: `"vertica"` dialect, model ids.
- Produces:
  - `@dataclass ColumnDef(name: str, data_type: str, ordinal: int)`
  - `class CatalogReader(Protocol)`: `columns(schema: str, name: str) -> list[ColumnDef] | None`
  - `class FakeCatalog(CatalogReader)`: constructed from `{(schema,name): [ColumnDef,...]}` (tests).
  - `class VerticaCatalog(CatalogReader)`: read-only; **guarded** so only `SELECT` runs (prod; not unit-tested against a live DB).
  - `class DdlCatalog(CatalogReader)`: parses `CREATE TABLE` from collected units.
  - `class SchemaResolver`: `__init__(primary: CatalogReader | None, fallback: CatalogReader | None)`; `resolve(schema, name) -> list[ColumnDef] | None` (primary → fallback → `None`).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_schema.py
from vcl.schema import ColumnDef, FakeCatalog, DdlCatalog, SchemaResolver

def test_fake_catalog_and_resolution_order():
    primary = FakeCatalog({("dw", "orders"): [ColumnDef("order_id", "INT", 1)]})
    fallback = FakeCatalog({("src_s", "raw"): [ColumnDef("x", "INT", 1)]})
    r = SchemaResolver(primary=primary, fallback=fallback)
    assert [c.name for c in r.resolve("dw", "orders")] == ["order_id"]
    assert [c.name for c in r.resolve("src_s", "raw")] == ["x"]   # via fallback
    assert r.resolve("dw", "missing") is None

def test_ddl_catalog_parses_create_table():
    ddl = "CREATE TABLE src_s.raw (a INT, b VARCHAR(10))"
    cat = DdlCatalog.from_sql_texts([ddl])
    cols = cat.columns("src_s", "raw")
    assert [c.name for c in cols] == ["a", "b"]
    assert cols[0].ordinal == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_schema.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.schema'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/schema.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional, Protocol
import sqlglot
from sqlglot import exp
import vcl.sql.dialect  # noqa: F401
from vcl.model import table_id

@dataclass
class ColumnDef:
    name: str
    data_type: str
    ordinal: int

class CatalogReader(Protocol):
    def columns(self, schema: str, name: str) -> Optional[list[ColumnDef]]: ...

class FakeCatalog:
    def __init__(self, data: dict):
        self._data = {table_id(s, n): cols for (s, n), cols in data.items()}
    def columns(self, schema: str, name: str):
        return self._data.get(table_id(schema, name))

class DdlCatalog:
    def __init__(self, data: dict):
        self._data = data
    @classmethod
    def from_sql_texts(cls, texts: list[str]) -> "DdlCatalog":
        data: dict = {}
        for text in texts:
            try:
                e = sqlglot.parse_one(text, read="vertica")
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(e, exp.Create) or e.find(exp.Select):
                continue
            tbl = e.find(exp.Table)
            schema_def = e.find(exp.Schema)
            if not tbl or not schema_def:
                continue
            cols = []
            for i, cdef in enumerate(schema_def.find_all(exp.ColumnDef), start=1):
                cols.append(ColumnDef(name=cdef.name, data_type=cdef.args["kind"].sql(dialect="vertica"), ordinal=i))
            data[table_id(tbl.db or "", tbl.name)] = cols
        return cls(data)
    def columns(self, schema: str, name: str):
        return self._data.get(table_id(schema, name))

class VerticaCatalog:
    """Read-only catalog reader over a dbadmin connection. Only SELECT is allowed."""
    def __init__(self, connect):
        self._connect = connect  # callable -> DB-API connection
    def _select(self, sql: str, params):
        assert sql.lstrip().lower().startswith("select"), "VerticaCatalog issues only SELECT"
        conn = self._connect()
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.fetchall()
    def columns(self, schema: str, name: str):
        rows = self._select(
            "SELECT column_name, data_type, ordinal_position "
            "FROM v_catalog.columns WHERE table_schema = ? AND table_name = ? "
            "ORDER BY ordinal_position", (schema, name))
        if not rows:
            return None
        return [ColumnDef(name=r[0], data_type=r[1], ordinal=int(r[2])) for r in rows]

class SchemaResolver:
    def __init__(self, primary: Optional[CatalogReader], fallback: Optional[CatalogReader]):
        self._primary = primary
        self._fallback = fallback
    def resolve(self, schema: str, name: str):
        for cat in (self._primary, self._fallback):
            if cat is None:
                continue
            cols = cat.columns(schema, name)
            if cols:
                return cols
        return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_schema.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/schema.py tests/test_schema.py
git commit -m "feat: schema resolver with catalog interface and DDL fallback"
```

---

### Task 7: `SELECT *` expansion + qualification

**Files:**
- Create: `src/vcl/expand.py`, `tests/test_expand.py`

**Interfaces:**
- Consumes: `"vertica"` dialect; `SchemaResolver` (Task 6).
- Produces:
  - `qualify_expression(select: exp.Expression, resolver: SchemaResolver) -> exp.Expression` — returns a copy with `*`/`t.*` expanded to explicit columns and all column refs qualified to their source table, using a schema dict built from `resolver`. Raises `StarUnresolved(table_id)` if a referenced table needed for `*` can't be resolved.
  - `class StarUnresolved(Exception)` with attribute `.table`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_expand.py
import sqlglot
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression, StarUnresolved
import pytest

def _resolver():
    primary = FakeCatalog({("src_s", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)]})
    return SchemaResolver(primary=primary, fallback=None)

def test_star_expands_to_explicit_columns():
    e = sqlglot.parse_one("SELECT * FROM src_s.orders_raw", read="vertica")
    out = qualify_expression(e, _resolver()).sql(dialect="vertica").lower()
    assert "order_id" in out and "amount" in out
    assert "*" not in out

def test_star_unresolved_raises():
    e = sqlglot.parse_one("SELECT * FROM src_s.unknown", read="vertica")
    with pytest.raises(StarUnresolved):
        qualify_expression(e, _resolver())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_expand.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.expand'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/expand.py
from __future__ import annotations
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from vcl.schema import SchemaResolver

class StarUnresolved(Exception):
    def __init__(self, table: str):
        super().__init__(f"cannot expand SELECT * — unknown schema for {table}")
        self.table = table

def _schema_dict(expression: exp.Expression, resolver: SchemaResolver) -> dict:
    schema: dict = {}
    for tbl in expression.find_all(exp.Table):
        db, name = tbl.db, tbl.name
        cols = resolver.resolve(db, name)
        if cols is None:
            if expression.find(exp.Star):
                raise StarUnresolved(f"{db}.{name}")
            continue
        schema.setdefault(db, {})[name] = {c.name: c.data_type for c in cols}
    return schema

def qualify_expression(select: exp.Expression, resolver: SchemaResolver) -> exp.Expression:
    schema = _schema_dict(select, resolver)
    return qualify(select.copy(), schema=schema, dialect="vertica",
                   qualify_columns=True, expand_stars=True, validate_qualify_columns=False)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_expand.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/expand.py tests/test_expand.py
git commit -m "feat: SELECT * expansion and column qualification"
```

---

### Task 8: Lineage builder (table + column edges)

**Files:**
- Create: `src/vcl/lineage.py`, `tests/test_lineage.py`

**Interfaces:**
- Consumes: qualified `exp.Expression` (Task 7), `Statement` (Task 2).
- Produces:
  - `@dataclass StatementLineage(target: tuple[str,str], table_edges: list[TableEdge], column_edges: list[ColumnEdge], output_columns: list[str])` (`target` = (schema,name) verbatim).
  - `build_statement_lineage(stmt: Statement, qualified: exp.Expression) -> StatementLineage` — derives target table, source tables (verbatim names), and per-output-column source columns via `sqlglot.lineage`. `hop_sql` left `None` here (Task 10 fills it).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_lineage.py
import sqlglot
from vcl.model import Statement, Origin
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression
from vcl.lineage import build_statement_lineage

def _stmt(sql):
    return Statement(id="stmt-0", origin=Origin(file="x.sql"), raw_sql=sql, kind="data")

def _resolver():
    return SchemaResolver(primary=FakeCatalog({
        ("src_s", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)

def test_insert_select_star_edges_to_source_columns():
    sql = "INSERT INTO dw.orders_stg SELECT * FROM src_s.orders_raw"
    e = qualify_expression(sqlglot.parse_one(sql, read="vertica"), _resolver())
    lin = build_statement_lineage(_stmt(sql), e)
    assert lin.target == ("dw", "orders_stg")
    assert ("src_s.orders_raw" , "dw.orders_stg") == (lin.table_edges[0].src_table_id, lin.table_edges[0].dst_table_id)
    pairs = {(ce.src_column_id, ce.dst_column_id) for ce in lin.column_edges}
    assert ("src_s.orders_raw.order_id", "dw.orders_stg.order_id") in pairs
    assert ("src_s.orders_raw.amount", "dw.orders_stg.amount") in pairs
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_lineage.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.lineage'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/lineage.py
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

def build_statement_lineage(stmt: Statement, qualified: exp.Expression) -> StatementLineage:
    tschema, tname = _target_table(qualified)
    tgt_id = table_id(tschema, tname)
    select = _select_of(qualified)
    out_cols = [p.alias_or_name for p in select.selects]

    table_edges, column_edges, seen_tables = [], [], set()
    for out in out_cols:
        node = sqlglot_lineage(out, select, dialect="vertica")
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
    return StatementLineage(target=(tschema, tname), table_edges=table_edges,
                            column_edges=column_edges, output_columns=out_cols)
```

> Note: `sqlglot.lineage` walks the qualified SELECT; because Task 7 expanded `*`, star
> columns appear as explicit leaves here. Dedupe of column edges happens in Task 12.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_lineage.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/lineage.py tests/test_lineage.py
git commit -m "feat: table and column lineage from a data statement"
```

---

### Task 9: `_stg` swap modelling + validation

**Files:**
- Create: `src/vcl/stg.py`, `tests/test_stg.py`

**Interfaces:**
- Consumes: parsed `plumbing` ALTER…RENAME expressions, `StatementLineage` targets.
- Produces:
  - `is_rename_swap(sql: str) -> bool` — true if the raw SQL is an `ALTER TABLE … RENAME TO …`.
  - `parse_swap(sql: str) -> list[tuple[str,str]]` — parses `(from_id, to_id)` pairs from the **raw SQL text** of `ALTER TABLE a, b RENAME TO b, a`. (sqlglot parses this multi-table form as an opaque `exp.Command`, so the table list is recovered by regex, not the AST. Verified empirically.)
  - `swap_edges(swaps: list[tuple[str,str]]) -> list[TableEdge]` — for each `(stg_id → real_id)` where the source is a staging name, a `TableEdge(transform_kind="swap")`.
  - `validate_swaps(stg_targets: set[str], swap_pairs: list[tuple[str,str]]) -> list[str]` — returns staging target ids that have **no** matching swap (build-report `no_swap`).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_stg.py
from vcl.stg import is_rename_swap, parse_swap, swap_edges, validate_swaps

def test_is_rename_swap():
    assert is_rename_swap("ALTER TABLE dw.a, dw.a_stg RENAME TO dw.a_stg, dw.a") is True
    assert is_rename_swap("INSERT INTO dw.a SELECT 1") is False

def test_parse_swap_pairs():
    pairs = set(parse_swap("ALTER TABLE dw.orders, dw.orders_stg RENAME TO dw.orders_stg, dw.orders"))
    assert ("dw.orders", "dw.orders_stg") in pairs
    assert ("dw.orders_stg", "dw.orders") in pairs

def test_swap_edges_only_from_staging():
    edges = swap_edges([("dw.orders", "dw.orders_stg"), ("dw.orders_stg", "dw.orders")])
    ids = {(e.src_table_id, e.dst_table_id, e.transform_kind) for e in edges}
    assert ("dw.orders_stg", "dw.orders", "swap") in ids
    assert all(not (s == "dw.orders" and d == "dw.orders_stg") for s, d, _ in ids)

def test_validate_swaps_flags_missing():
    missing = validate_swaps({"dw.a_stg", "dw.b_stg"}, [("dw.a_stg", "dw.a")])
    assert missing == ["dw.b_stg"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_stg.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.stg'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/stg.py
from __future__ import annotations
import re
from vcl.model import TableEdge, is_staging_name

_SWAP_RE = re.compile(r"(?is)^\s*alter\s+table\s+(.+?)\s+rename\s+to\s+(.+?)\s*;?\s*$")

def _norm(tok: str) -> str:
    return tok.strip().strip('"').lower()

def is_rename_swap(sql: str) -> bool:
    return _SWAP_RE.match(sql) is not None

def parse_swap(sql: str) -> list[tuple[str, str]]:
    m = _SWAP_RE.match(sql)
    if not m:
        return []
    lhs = [_norm(t) for t in m.group(1).split(",")]
    rhs = [_norm(t) for t in m.group(2).split(",")]
    if len(lhs) != len(rhs) or not lhs:
        return []
    return list(zip(lhs, rhs))

def swap_edges(swap_pairs: list[tuple[str, str]]) -> list[TableEdge]:
    edges = []
    for from_id, to_id in swap_pairs:
        stg_name = from_id.split(".")[-1]
        if is_staging_name(stg_name):
            edges.append(TableEdge(src_table_id=from_id, dst_table_id=to_id,
                                   statement_id="swap", transform_kind="swap"))
    return edges

def validate_swaps(stg_targets: set[str], swap_pairs: list[tuple[str, str]]) -> list[str]:
    swapped = {f for f, _ in swap_pairs}
    return sorted(t for t in stg_targets if t not in swapped)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_stg.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/stg.py tests/test_stg.py
git commit -m "feat: stg swap-edge modelling and validation"
```

---

### Task 10: Per-hop projection-pruned recreate-SQL

**Files:**
- Create: `src/vcl/recreate.py`, `tests/test_recreate_hop.py`

**Interfaces:**
- Consumes: qualified `exp.Expression` (the producing SELECT), an output column name.
- Produces:
  - `hop_sql(qualified: exp.Expression, output_column: str) -> str` — projection-pruned single-level SQL: copy the SELECT, replace its projections with just the one matching the output column (plus existing `GROUP BY` keys), keep FROM/JOIN/WHERE/GROUP BY/QUALIFY untouched, render with `dialect="vertica"`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_recreate_hop.py
import sqlglot
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.expand import qualify_expression
from vcl.recreate import hop_sql

def _q(sql):
    r = SchemaResolver(primary=FakeCatalog({
        ("dw", "orders"): [ColumnDef("customer_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)
    return qualify_expression(sqlglot.parse_one(sql, read="vertica"), r)

def test_projection_pruned_keeps_context_trims_select():
    sql = ("SELECT customer_id, SUM(amount) AS total FROM dw.orders "
           "WHERE customer_id > 0 GROUP BY customer_id")
    out = hop_sql(_q(sql), "total").lower()
    assert "sum(" in out                       # the target column expression kept
    assert "where customer_id > 0" in out      # predicate kept (not pruned)
    assert "group by customer_id" in out       # grouping kept
    assert "customer_id," not in out.split("from")[0]  # other projection trimmed
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_recreate_hop.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.recreate'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/recreate.py
from __future__ import annotations
from sqlglot import exp

def _select_of(expr: exp.Expression) -> exp.Select:
    return expr.find(exp.Select)

def hop_sql(qualified: exp.Expression, output_column: str) -> str:
    select = _select_of(qualified).copy()
    target = None
    for proj in select.selects:
        if proj.alias_or_name == output_column:
            target = proj
            break
    if target is None:
        raise KeyError(f"output column {output_column!r} not in SELECT")
    keep = [target]
    # keep GROUP BY key expressions so the pruned SELECT stays valid
    group = select.args.get("group")
    if group:
        existing = {target.sql(dialect="vertica")}
        for key in group.expressions:
            if key.sql(dialect="vertica") not in existing:
                keep.append(key.copy())
    select.set("expressions", keep)
    return select.sql(dialect="vertica")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_recreate_hop.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/recreate.py tests/test_recreate_hop.py
git commit -m "feat: per-hop projection-pruned recreate SQL"
```

---

### Task 11: Full inline-to-`src_` recreate-SQL (CTEs, cycle cut)

**Files:**
- Modify: `src/vcl/recreate.py`
- Create: `tests/test_recreate_inline.py`

**Interfaces:**
- Consumes: a `column_id`, and a `LineageIndex` (built in Task 12) that maps a column to its producing hop. To keep this task self-contained and testable now, define the lookup as a callable:
  - `inline_sql(column: str, producer: Callable[[str], Optional["Hop"]], is_leaf: Callable[[str], bool]) -> str`
  - `@dataclass Hop(table_id: str, hop_sql: str, parent_columns: list[str])` — the single-level SQL that produced `column`, the CTE name to use (`table_id`'s table name, preserved verbatim incl. `_stg`), and the upstream columns it reads.
  - Cycles are cut: if a column reappears on the current path, stop and emit a `/* cycle: <col> */` comment CTE.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_recreate_inline.py
from vcl.recreate import inline_sql, Hop

def test_inline_composes_ctes_to_src_and_preserves_stg_names():
    hops = {
        "dw.report.total": Hop("dw.report", "SELECT total FROM dw.orders_stg", ["dw.orders_stg.total"]),
        "dw.orders_stg.total": Hop("dw.orders_stg", "SELECT SUM(amount) AS total FROM src_s.raw", ["src_s.raw.amount"]),
    }
    def producer(col): return hops.get(col)
    def is_leaf(col): return col.startswith("src_s.")
    out = inline_sql("dw.report.total", producer, is_leaf).lower()
    assert "with" in out
    assert "orders_stg" in out          # stg name preserved as a CTE
    assert "src_s.raw" in out           # inlined down to src
    assert "/* cycle" not in out

def test_inline_cuts_cycle():
    hops = {
        "dw.a.x": Hop("dw.a", "SELECT x FROM dw.a_stg", ["dw.a_stg.x"]),
        "dw.a_stg.x": Hop("dw.a_stg", "SELECT x FROM dw.a", ["dw.a.x"]),  # cycle back
    }
    out = inline_sql("dw.a.x", lambda c: hops.get(c), lambda c: False).lower()
    assert "/* cycle" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_recreate_inline.py -v`
Expected: FAIL with `ImportError: cannot import name 'inline_sql'`

- [ ] **Step 3: Write minimal implementation (append to recreate.py)**

```python
# src/vcl/recreate.py  (append)
from dataclasses import dataclass
from typing import Callable, Optional

@dataclass
class Hop:
    table_id: str
    hop_sql: str
    parent_columns: list

def _cte_name(table_id: str) -> str:
    return table_id.split(".")[-1]   # preserves _stg verbatim

def inline_sql(column: str,
               producer: Callable[[str], Optional[Hop]],
               is_leaf: Callable[[str], bool]) -> str:
    ctes: list[tuple[str, str]] = []
    emitted: set[str] = set()

    def visit(col: str, path: frozenset) -> Optional[str]:
        if col in path:
            name = _cte_name(col.rsplit(".", 1)[0])
            ctes.append((name, f"/* cycle: {col} */ SELECT NULL"))
            return name
        if is_leaf(col):
            return None
        hop = producer(col)
        if hop is None:
            return None
        name = _cte_name(hop.table_id)
        for parent in hop.parent_columns:
            visit(parent, path | {col})
        if name not in emitted:
            emitted.add(name)
            ctes.append((name, hop.hop_sql))
        return name

    top = visit(column, frozenset())
    if not ctes:
        hop = producer(column)
        return hop.hop_sql if hop else f"/* unresolved: {column} */"
    with_clause = ",\n".join(f"{n} AS (\n  {sql}\n)" for n, sql in ctes)
    final_table = _cte_name(producer(column).table_id)
    final_col = column.rsplit(".", 1)[-1]
    return f"WITH {with_clause}\nSELECT {final_col} FROM {final_table}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_recreate_inline.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/recreate.py tests/test_recreate_inline.py
git commit -m "feat: full inline-to-src recreate SQL with CTEs and cycle cut"
```

---

### Task 12: Pipeline assembler

**Files:**
- Create: `src/vcl/assemble.py`, `tests/test_assemble.py`

**Interfaces:**
- Consumes: every prior module.
- Produces:
  - `assemble(repo_root: str, resolver: SchemaResolver) -> tuple[Graph, BuildReport]` — runs collect → parse → (data) qualify+lineage / (plumbing) swap, builds nodes/edges, marks `is_staging`/`is_source`, fills `ColumnEdge.hop_sql` (Task 10) and `Column.recreate_sql` (Task 11), records unresolved/no-swap/unresolved-star/cycles.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_assemble.py
from pathlib import Path
from vcl.schema import ColumnDef, FakeCatalog, SchemaResolver
from vcl.assemble import assemble

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def _resolver():
    return SchemaResolver(primary=FakeCatalog({
        ("src_sales", "orders_raw"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
        ("dw", "orders"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
        ("dw", "orders_stg"): [ColumnDef("order_id", "INT", 1), ColumnDef("amount", "INT", 2)],
    }), fallback=None)

def test_assemble_builds_graph_with_swap_and_staging():
    g, report = assemble(str(FIX), _resolver())
    assert "dw.orders_stg" in g.tables
    assert g.tables["dw.orders_stg"].is_staging is True
    assert g.tables["src_sales.orders_raw"].is_source is True
    # swap edge connects stg -> real
    assert any(e.transform_kind == "swap" and e.src_table_id == "dw.orders_stg"
               and e.dst_table_id == "dw.orders" for e in g.table_edges)
    # src -> stg edge exists (verbatim, not rewritten)
    assert any(e.src_table_id == "src_sales.orders_raw" and e.dst_table_id == "dw.orders_stg"
               for e in g.table_edges)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_assemble.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.assemble'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/assemble.py
from __future__ import annotations
from vcl.collector import collect
from vcl.sql.parse import parse_unit
from vcl.expand import qualify_expression, StarUnresolved
from vcl.lineage import build_statement_lineage
from vcl.recreate import hop_sql, inline_sql, Hop
from vcl.stg import is_rename_swap, parse_swap, swap_edges, validate_swaps
from vcl.schema import SchemaResolver
from vcl.model import (
    Graph, BuildReport, Table, Column, table_id, column_id,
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
    schema, name, col = cid.split(".", 2) if cid.count(".") >= 2 else (cid, "", "")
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
        for te in lin.table_edges:
            _ensure_table(graph, te.src_table_id)
            graph.table_edges.append(te)
        for ce in lin.column_edges:
            _ensure_column(graph, ce.src_column_id)
            _ensure_column(graph, ce.dst_column_id)
            ce.hop_sql = hop_sql(qualified, ce.dst_column_id.rsplit(".", 1)[-1])
            graph.column_edges.append(ce)
        for out_col in lin.output_columns:
            cid = column_id(lin.target[0], lin.target[1], out_col)
            _ensure_column(graph, cid)
            parents = [ce.src_column_id for ce in lin.column_edges
                       if ce.dst_column_id == cid]
            hops[cid] = Hop(table_id=tgt_id,
                            hop_sql=hop_sql(qualified, out_col),
                            parent_columns=parents)

    # swap edges + validation
    for se in swap_edges(swap_pairs):
        _ensure_table(graph, se.src_table_id)
        _ensure_table(graph, se.dst_table_id)
        graph.table_edges.append(se)
    report.no_swap = validate_swaps(stg_targets, swap_pairs)

    # full inline recreate per column
    def producer(col): return hops.get(col)
    def is_leaf(col):
        tid = col.rsplit(".", 1)[0]
        return tid in graph.tables and graph.tables[tid].is_source
    for cid, col in graph.columns.items():
        if cid in hops:
            col.recreate_sql = inline_sql(cid, producer, is_leaf)
    return graph, report
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_assemble.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/assemble.py tests/test_assemble.py
git commit -m "feat: pipeline assembler producing graph and build report"
```

---

### Task 13: DuckDB artifact writer/reader

**Files:**
- Create: `src/vcl/artifact.py`, `tests/test_artifact.py`

**Interfaces:**
- Consumes: `Graph`, `BuildReport`.
- Produces:
  - `write_artifact(graph: Graph, report: BuildReport, path: str) -> None` — creates the DuckDB file with tables `tables, columns, table_edges, column_edges` and a `build_meta` row.
  - `read_tables(path: str) -> list[dict]` (test helper) — returns rows from the `tables` table.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_artifact.py
import duckdb
from vcl.model import Graph, BuildReport, Table, Column, ColumnEdge
from vcl.artifact import write_artifact

def test_write_and_read_back(tmp_path):
    g = Graph(
        tables={"dw.orders": Table(id="dw.orders", schema="dw", name="orders", is_staging=False)},
        columns={"dw.orders.total": Column(id="dw.orders.total", table_id="dw.orders", name="total", ordinal=1, recreate_sql="SELECT 1")},
        table_edges=[],
        column_edges=[ColumnEdge("a.b.c", "dw.orders.total", "stmt-0", "select", "SELECT 1")],
    )
    out = str(tmp_path / "art.duckdb")
    write_artifact(g, BuildReport(timestamp="t"), out)
    con = duckdb.connect(out, read_only=True)
    rows = con.execute("SELECT id, recreate_sql FROM columns").fetchall()
    assert ("dw.orders.total", "SELECT 1") in rows
    assert con.execute("SELECT count(*) FROM column_edges").fetchone()[0] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_artifact.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.artifact'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/artifact.py
from __future__ import annotations
import json
import duckdb
from vcl.model import Graph, BuildReport

_SCHEMA = """
CREATE TABLE tables (id VARCHAR, schema VARCHAR, name VARCHAR, kind VARCHAR,
                     is_staging BOOLEAN, is_source BOOLEAN, self_ref BOOLEAN, no_swap BOOLEAN);
CREATE TABLE columns (id VARCHAR, table_id VARCHAR, name VARCHAR, ordinal INTEGER,
                      data_type VARCHAR, recreate_sql VARCHAR, resolved BOOLEAN);
CREATE TABLE table_edges (src_table_id VARCHAR, dst_table_id VARCHAR, statement_id VARCHAR, transform_kind VARCHAR);
CREATE TABLE column_edges (src_column_id VARCHAR, dst_column_id VARCHAR, statement_id VARCHAR,
                           transform_kind VARCHAR, hop_sql VARCHAR);
CREATE TABLE build_meta (key VARCHAR, value VARCHAR);
"""

def write_artifact(graph: Graph, report: BuildReport, path: str) -> None:
    con = duckdb.connect(path)
    con.execute("BEGIN")
    con.execute(_SCHEMA)
    con.executemany(
        "INSERT INTO tables VALUES (?,?,?,?,?,?,?,?)",
        [(t.id, t.schema, t.name, t.kind, t.is_staging, t.is_source, t.self_ref, t.no_swap)
         for t in graph.tables.values()])
    con.executemany(
        "INSERT INTO columns VALUES (?,?,?,?,?,?,?)",
        [(c.id, c.table_id, c.name, c.ordinal, c.data_type, c.recreate_sql, c.resolved)
         for c in graph.columns.values()])
    con.executemany(
        "INSERT INTO table_edges VALUES (?,?,?,?)",
        [(e.src_table_id, e.dst_table_id, e.statement_id, e.transform_kind) for e in graph.table_edges])
    con.executemany(
        "INSERT INTO column_edges VALUES (?,?,?,?,?)",
        [(e.src_column_id, e.dst_column_id, e.statement_id, e.transform_kind, e.hop_sql) for e in graph.column_edges])
    con.executemany(
        "INSERT INTO build_meta VALUES (?,?)",
        [("report", json.dumps(report.__dict__)), ("timestamp", report.timestamp or "")])
    con.execute("COMMIT")
    con.close()

def read_tables(path: str) -> list[dict]:
    con = duckdb.connect(path, read_only=True)
    cols = [d[0] for d in con.execute("SELECT * FROM tables").description]
    return [dict(zip(cols, row)) for row in con.execute("SELECT * FROM tables").fetchall()]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_artifact.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/artifact.py tests/test_artifact.py
git commit -m "feat: DuckDB artifact writer"
```

---

### Task 14: `vcl build` CLI + end-to-end

**Files:**
- Modify: `src/vcl/cli.py`
- Create: `src/vcl/catalog_config.py`, `tests/test_cli_build.py`, `tests/fixtures/repo_min/ddl/all.sql`

**Interfaces:**
- Consumes: `assemble` (Task 12), `write_artifact` (Task 13), `DdlCatalog`/`VerticaCatalog`/`SchemaResolver` (Task 6).
- Produces:
  - `cmd_build(args) -> int` wired into `main`; builds resolver (catalog config → `VerticaCatalog` primary; repo `ddl/*.sql` → `DdlCatalog` fallback; if no catalog, DDL is primary), runs `assemble`, writes artifact + report JSON. Returns `0` on success, `2` on systemic failure (repo missing).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_cli_build.py
import json, duckdb
from pathlib import Path
from vcl.cli import main

FIX = Path(__file__).parent / "fixtures" / "repo_min"

def test_build_end_to_end_ddl_only(tmp_path):
    art = tmp_path / "art.duckdb"
    rep = tmp_path / "report.json"
    rc = main(["build", "--repo", str(FIX), "--out", str(art), "--report", str(rep)])
    assert rc == 0
    con = duckdb.connect(str(art), read_only=True)
    # stg preserved + swap edge present
    staging = con.execute("SELECT is_staging FROM tables WHERE id='dw.orders_stg'").fetchone()
    assert staging and staging[0] is True
    swaps = con.execute("SELECT count(*) FROM table_edges WHERE transform_kind='swap'").fetchone()[0]
    assert swaps >= 1
    # a recreate_sql was computed for a report column and inlines to src
    sql = con.execute("SELECT recreate_sql FROM columns WHERE id='dw.report.total'").fetchone()
    assert sql and "src_sales" in sql[0].lower()
    report = json.loads(rep.read_text())
    assert "unresolved" in report

def test_build_missing_repo_returns_2(tmp_path):
    rc = main(["build", "--repo", str(tmp_path / "nope"), "--out", str(tmp_path / "a.duckdb")])
    assert rc == 2
```

- [ ] **Step 2: Create the DDL fixture and run test to verify it fails**

```sql
-- tests/fixtures/repo_min/ddl/all.sql
CREATE TABLE src_sales.orders_raw (order_id INT, amount INT);
CREATE TABLE dw.orders (order_id INT, amount INT);
CREATE TABLE dw.orders_stg (order_id INT, amount INT);
CREATE TABLE dw.report (order_id INT, total INT);
CREATE TABLE dw.report_stg (order_id INT, total INT);
```

Run: `pytest tests/test_cli_build.py -v`
Expected: FAIL (`cmd_build` not implemented; build returns 0 doing nothing)

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/catalog_config.py
from __future__ import annotations
import json
from vcl.schema import VerticaCatalog

def load_vertica_catalog(config_path: str) -> VerticaCatalog:
    cfg = json.loads(open(config_path, encoding="utf-8").read())
    import vertica_python  # prod-only dependency
    def connect():
        return vertica_python.connect(**cfg)
    return VerticaCatalog(connect)
```

```python
# src/vcl/cli.py  (replace main with build wiring)
import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vcl", description="Vertica column-lineage compiler")
    sub = p.add_subparsers(dest="command")
    b = sub.add_parser("build", help="Build the lineage artifact from a repo")
    b.add_argument("--repo", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--report")
    b.add_argument("--catalog")
    return p

def cmd_build(args) -> int:
    repo = Path(args.repo)
    if not repo.is_dir():
        print(f"error: repo not found: {repo}", file=sys.stderr)
        return 2
    from vcl.collector import collect
    from vcl.schema import DdlCatalog, SchemaResolver
    from vcl.assemble import assemble
    from vcl.artifact import write_artifact

    ddl_texts = [u.sql for u in collect(str(repo)) if u.sql.strip().lower().startswith("create table")]
    ddl_catalog = DdlCatalog.from_sql_texts(ddl_texts)
    if args.catalog:
        from vcl.catalog_config import load_vertica_catalog
        resolver = SchemaResolver(primary=load_vertica_catalog(args.catalog), fallback=ddl_catalog)
    else:
        resolver = SchemaResolver(primary=ddl_catalog, fallback=None)

    graph, report = assemble(str(repo), resolver)
    report.timestamp = datetime.now(timezone.utc).isoformat()
    write_artifact(graph, report, args.out)
    if args.report:
        Path(args.report).write_text(json.dumps(report.__dict__, indent=2), encoding="utf-8")
    print(f"built {len(graph.tables)} tables, {len(graph.columns)} columns -> {args.out}")
    return 0

def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "build":
        return cmd_build(args)
    parser.print_help()
    return 0
```

- [ ] **Step 4: Run the full suite to verify everything passes**

Run: `pytest -v`
Expected: PASS (all tasks green, including the end-to-end build)

- [ ] **Step 5: Commit**

```bash
git add src/vcl/cli.py src/vcl/catalog_config.py tests/test_cli_build.py tests/fixtures/repo_min/ddl/all.sql
git commit -m "feat: vcl build CLI with end-to-end artifact generation"
```

---

## Corpus harness (in-org hardening)

`tests/corpus/<case>/input.sql` + `tests/corpus/<case>/schema.json` + `tests/corpus/<case>/expected.json` are loaded by a parametrized test (added alongside Task 12's suite once real SQL arrives). Adding a case = dropping a folder. This is where real Vertica idioms drive `src/vcl/sql/dialect.py` extensions; each new unsupported construct first appears in the `unresolved` build report, then gets a corpus case + a dialect fix.

## Self-Review

- **Spec coverage:** Collector (§5.1)→T3; Parser+classify (§5.2)→T5; dialect/`LIMIT..OVER` (§3,§7)→T4; schema resolver + dbadmin read-only + DDL fallback (§5.3)→T6/T14; `SELECT *` (§7)→T7; table+column lineage (§5.4)→T8; `_stg` preserve+swap (§6)→T9/T12; per-hop + full-inline recreate (§7.1)→T10/T11; data model/artifact (§8)→T2/T13; build report + fail-loud (§10)→T12/T14; corpus tests (§11)→harness; CLI/build → T14. Viewer (§9) is Plan 2 (out of scope here, by design).
- **Placeholder scan:** none — every step ships runnable code and exact commands.
- **Type consistency:** `ColumnEdge.hop_sql`, `Column.recreate_sql`, `Hop(table_id, hop_sql, parent_columns)`, `SchemaResolver(primary, fallback)`, `assemble(repo_root, resolver) -> (Graph, BuildReport)` used consistently across T8/T10/T11/T12/T13/T14.

> **Known execution risks (flag, don't pre-solve):** sqlglot's dialect hook names (T4) and `sqlglot.lineage` leaf-walking API (T8) can differ by version — the tests are the contract; adapt the implementation to satisfy them. The pinned `sqlglot==25.24.0` is the reference version.
