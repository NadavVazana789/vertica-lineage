# Airflow Param Resolution & DAG-Driven Collection Implementation Plan (Plan B)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve `{{params.X}}` per Airflow operator from the DAGs when reconstructing SQL, keep `:binds` verbatim, treat one `.sql` run by two operators as two SQLs, and make SQL collection DAG-driven (no standalone `.sql` walk).

**Architecture:** A pure `render.py` substitutes `{{params.X}}` from an operator's literal `params`. The collector loads each operator's `.sql` (by repo-root path) or inline SQL, renders it, and emits units; missing files/keys flag `unresolved_reason`, which `parse_unit` turns into an unresolved `Statement` (build still succeeds). The param feature lands additively first (the `.sql` walk is retained, skipping operator-referenced files); a single cutover task then removes the walk and the DDL-from-`.sql` fallback and migrates `repo_min`/`test_scale` to DAG-operators + a catalog snapshot (Plan A). Examples migrate last.

**Tech Stack:** Python 3, `ast` (DAG parsing), `re` (rendering), sqlglot (unchanged), duckdb, pytest. Depends on Plan A (`SnapshotCatalog`, `load_catalog`), already merged on this branch.

## Global Constraints

- Only `{{params.X}}` (dot form, optional inner whitespace) is templating we resolve. No filters, conditionals, `{{ ds }}`, bracket form. Anything else left after substitution is reported unresolved.
- `:bind` placeholders (e.g. `ts > :date`) are kept verbatim (sqlglot parses them under the vertica dialect).
- An operator references SQL via `sql=`: a value ending in `.sql` is a **path relative to repo root**; anything else is **inline** SQL.
- `params` is read from a literal `ast.Dict` of string→string on the operator call; non-literal entries are skipped (a referenced-but-skipped key reads as missing).
- One `.sql` run by N operators (different params) ⇒ N independent SQLs (per-operator `origin` + global `seq` make statements distinct; no dedup of resulting statements).
- Unresolvable templating (missing key) or a missing `.sql` file ⇒ the affected unit gets `unresolved_reason`; `parse_unit` short-circuits it into `parse_status="unresolved"`; `assemble` already routes those to `report.unresolved`; **the build still succeeds**.
- Prod schema comes from the live Vertica catalog via `--catalog`; offline builds/tests use a snapshot (`--catalog <snapshot.json>`, Plan A). After cutover, a build with no `--catalog` resolves no schema.
- `RawSqlUnit` fields: `sql: str, origin: Origin, seq: int, unresolved_reason: Optional[str] = None`.
- `Origin` fields: `file, dag_id, task_id` (all `Optional[str]`).
- Run python via `.\.venv\Scripts\python.exe`; full suite `.\.venv\Scripts\python.exe -m pytest -q` (~3 min; includes a slow scale test). Use the PowerShell tool on Windows.
- Branch `feat/spa-ux`. Commit messages end with: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.

---

## File Structure

- Create `src/vcl/render.py` — `render_params(text, params) -> (rendered, missing_keys)`. Pure.
- Modify `src/vcl/collector.py` — DAG operator param/path handling, render, `unresolved_reason`; (Task 3) retain `.sql` walk skipping operator-referenced files; (Task 4) drop the `.sql` walk.
- Modify `src/vcl/sql/parse.py` — short-circuit on `unresolved_reason`.
- Modify `src/vcl/cli.py` — (Task 4) remove the DDL-from-`.sql` fallback wiring.
- Modify `src/vcl/schema.py` — (Task 1) one-line guard in `SnapshotCatalog.from_obj` for a dot-less table key (carried from Plan A review).
- Create `tests/fixtures/repo_params/` — DAG + DML `.sql` exercising params, `:bind`, two-operators-one-file, missing key + `catalog.snapshot.json`.
- Migrate `tests/fixtures/repo_min/` — add `dags/build_orders.py` + `catalog.snapshot.json`, remove `ddl/all.sql` (Task 4).
- Modify `tests/conftest.py`, `tests/test_collector.py`, `tests/test_cli_build.py`, `tests/test_scale.py` (Task 4).
- Migrate `examples/warehouse_demo`, `examples/stress_demo` (Task 5).
- Create `tests/test_render.py`; add to `tests/test_parse.py`.

---

### Task 1: `render.py` renderer (+ Plan-A `from_obj` guard)

**Files:**
- Create: `src/vcl/render.py`
- Modify: `src/vcl/schema.py` (one guard line in `SnapshotCatalog.from_obj`)
- Test: `tests/test_render.py`

**Interfaces:**
- Produces: `render_params(text: str, params: dict[str, str]) -> tuple[str, list[str]]` — substitutes `{{ params.KEY }}` (optional inner whitespace) when `KEY` in `params`; leaves unknown keys in place and returns them in `missing_keys` (deduped, first-seen order). `:binds` and all other text untouched.

- [ ] **Step 1: Write the failing test**

Create `tests/test_render.py`:

```python
from vcl.render import render_params


def test_substitutes_present_keys_and_preserves_binds():
    text = "INSERT INTO {{ params.target }} SELECT a FROM {{params.src}} WHERE ts > :date"
    out, missing = render_params(text, {"target": "dw.a", "src": "src_x.raw"})
    assert out == "INSERT INTO dw.a SELECT a FROM src_x.raw WHERE ts > :date"
    assert missing == []


def test_repeated_key_and_whitespace_variants():
    out, missing = render_params("{{params.t}} {{ params.t }} {{  params.t  }}", {"t": "X"})
    assert out == "X X X"
    assert missing == []


def test_missing_key_left_in_place_and_reported_once():
    out, missing = render_params("{{params.a}} {{params.b}} {{params.b}}", {"a": "A"})
    assert out == "A {{params.b}} {{params.b}}"
    assert missing == ["b"]


def test_no_params_is_identity():
    text = "SELECT 1 FROM t WHERE d > :date"
    out, missing = render_params(text, {})
    assert out == text
    assert missing == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_render.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'vcl.render'`.

- [ ] **Step 3: Write the implementation**

Create `src/vcl/render.py`:

```python
from __future__ import annotations
import re

# Only the dot form {{ params.KEY }} (optional inner whitespace) is supported.
_PARAM_RE = re.compile(r"\{\{\s*params\.(\w+)\s*\}\}")


def render_params(text: str, params: dict) -> tuple[str, list[str]]:
    """Substitute {{ params.KEY }} from `params`. A KEY absent from `params` is
    left verbatim and recorded in the returned missing-keys list (deduped,
    first-seen order). `:binds` and all other text are untouched."""
    missing: list[str] = []

    def repl(m: re.Match) -> str:
        key = m.group(1)
        if key in params:
            return str(params[key])
        if key not in missing:
            missing.append(key)
        return m.group(0)

    return _PARAM_RE.sub(repl, text), missing
```

- [ ] **Step 4: Add the `from_obj` guard**

In `src/vcl/schema.py`, inside `SnapshotCatalog.from_obj`, replace the loop line
`schema, name = key.split(".", 1)` with a guarded version:

```python
            if "." not in key:
                raise ValueError(
                    f"snapshot table key must be 'schema.name', got {key!r}")
            schema, name = key.split(".", 1)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_render.py tests/test_schema.py -q`
Expected: PASS (render tests + existing schema tests).

- [ ] **Step 6: Run the full suite + commit**

Run: `.\.venv\Scripts\python.exe -m pytest -q` → expect all pass (additive).

```bash
git add src/vcl/render.py src/vcl/schema.py tests/test_render.py
git commit -m "feat(render): {{params.X}} renderer; guard snapshot table keys"
```

---

### Task 2: `RawSqlUnit.unresolved_reason` + parse short-circuit

**Files:**
- Modify: `src/vcl/collector.py` (add the dataclass field only)
- Modify: `src/vcl/sql/parse.py`
- Test: `tests/test_parse.py`

**Interfaces:**
- Consumes: `RawSqlUnit` (gains `unresolved_reason: Optional[str] = None`).
- Produces: `parse_unit(unit)` returns an unresolved `Statement` (kind `plumbing`, `parse_status="unresolved"`, `error=unit.unresolved_reason`, expression `None`) when `unit.unresolved_reason` is set, without calling sqlglot.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_parse.py`:

```python
def test_parse_unit_short_circuits_on_unresolved_reason():
    from vcl.collector import RawSqlUnit
    from vcl.model import Origin
    from vcl.sql.parse import parse_unit
    unit = RawSqlUnit(sql="INSERT INTO {{params.x}} SELECT 1",
                      origin=Origin(file="sql/a.sql", dag_id="d", task_id="t"),
                      seq=0,
                      unresolved_reason="unresolved param(s) {{params.x}} (file=sql/a.sql, dag=d, task=t)")
    p = parse_unit(unit)
    assert p.expression is None
    assert p.statement.parse_status == "unresolved"
    assert p.statement.error == unit.unresolved_reason
    assert p.statement.kind == "plumbing"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_parse.py::test_parse_unit_short_circuits_on_unresolved_reason -q`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'unresolved_reason'` (field not added yet).

- [ ] **Step 3: Add the field**

In `src/vcl/collector.py`, change the `RawSqlUnit` dataclass to:

```python
from typing import Optional

@dataclass
class RawSqlUnit:
    sql: str
    origin: Origin
    seq: int
    unresolved_reason: Optional[str] = None
```

(Add the `from typing import Optional` import near the top if not present.)

- [ ] **Step 4: Add the short-circuit**

In `src/vcl/sql/parse.py`, at the very top of `parse_unit`, before the `try`:

```python
def parse_unit(unit: RawSqlUnit) -> ParsedStatement:
    sid = statement_id(unit)
    if unit.unresolved_reason:
        st = Statement(id=sid, origin=unit.origin, raw_sql=unit.sql,
                       kind="plumbing", parse_status="unresolved",
                       error=unit.unresolved_reason)
        return ParsedStatement(statement=st, expression=None)
    try:
        e = sqlglot.parse_one(unit.sql, read=DIALECT)
    ...
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_parse.py -q`
Expected: PASS.

- [ ] **Step 6: Run the full suite + commit**

Run: `.\.venv\Scripts\python.exe -m pytest -q` → all pass (additive; field defaults None, no behavior change for existing units).

```bash
git add src/vcl/collector.py src/vcl/sql/parse.py tests/test_parse.py
git commit -m "feat(parse): short-circuit units flagged with unresolved_reason"
```

---

### Task 3: DAG-driven param resolution (additive — `.sql` walk retained)

**Files:**
- Modify: `src/vcl/collector.py`
- Create: `tests/fixtures/repo_params/` (DAG + `.sql` + `catalog.snapshot.json`)
- Test: `tests/test_collector.py` (add param tests), `tests/test_cli_build.py` (add a param build test)

**Interfaces:**
- Consumes: `render_params` (Task 1); `RawSqlUnit.unresolved_reason` (Task 2); `load_catalog` (Plan A).
- Produces: `collect(repo_root)` resolves operator SQL: a `sql=` ending in `.sql` is loaded from `<repo_root>/<path>` and rendered with the operator's `params`; inline `sql=` is rendered in place; missing file/key → `unresolved_reason`. The `.sql` filesystem walk is retained but **skips files referenced by any operator** (so they aren't double-collected). Two operators referencing one file with different params yield two rendered unit sets.

- [ ] **Step 1: Create the param fixture**

Create `tests/fixtures/repo_params/dags/build_ab.py`:

```python
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

# Same .sql, two operators, different params -> two SQLs (dw.a and dw.b).
a = SQLExecuteQueryOperator(
    task_id="build_a", dag_id="ab",
    sql="sql/build.sql", params={"target": "dw.a", "src": "src_x.raw"})
b = SQLExecuteQueryOperator(
    task_id="build_b", dag_id="ab",
    sql="sql/build.sql", params={"target": "dw.b", "src": "src_y.raw"})

# References a param key it does not supply -> unresolved.
bad = SQLExecuteQueryOperator(
    task_id="build_bad", dag_id="ab",
    sql="sql/bad.sql", params={"target": "dw.c"})
```

Create `tests/fixtures/repo_params/sql/build.sql`:

```sql
INSERT INTO {{params.target}} SELECT id, ts FROM {{params.src}} WHERE ts > :date;
```

Create `tests/fixtures/repo_params/sql/bad.sql`:

```sql
INSERT INTO {{params.target}} SELECT id FROM {{params.missing}};
```

Create `tests/fixtures/repo_params/catalog.snapshot.json`:

```json
{
  "catalog_snapshot": {
    "version": 1,
    "tables": {
      "src_x.raw": [
        {"name": "id", "data_type": "INT", "ordinal": 1},
        {"name": "ts", "data_type": "TIMESTAMP", "ordinal": 2}
      ],
      "src_y.raw": [
        {"name": "id", "data_type": "INT", "ordinal": 1},
        {"name": "ts", "data_type": "TIMESTAMP", "ordinal": 2}
      ],
      "dw.a": [
        {"name": "id", "data_type": "INT", "ordinal": 1},
        {"name": "ts", "data_type": "TIMESTAMP", "ordinal": 2}
      ],
      "dw.b": [
        {"name": "id", "data_type": "INT", "ordinal": 1},
        {"name": "ts", "data_type": "TIMESTAMP", "ordinal": 2}
      ]
    }
  }
}
```

- [ ] **Step 2: Write the failing collector tests**

Add to `tests/test_collector.py`:

```python
from pathlib import Path
from vcl.collector import collect

PARAMS_FIX = Path(__file__).parent / "fixtures" / "repo_params"


def test_two_operators_one_file_render_to_two_sqls():
    units = collect(str(PARAMS_FIX))
    rendered = [u.sql for u in units if u.unresolved_reason is None]
    assert any("insert into dw.a" in s.lower() and "src_x.raw" in s.lower() for s in rendered)
    assert any("insert into dw.b" in s.lower() and "src_y.raw" in s.lower() for s in rendered)
    # :date bind preserved verbatim
    assert all(":date" in s for s in rendered if "insert into dw.a" in s.lower())


def test_missing_param_key_flags_unresolved():
    units = collect(str(PARAMS_FIX))
    bad = [u for u in units if u.unresolved_reason]
    assert any("{{params.missing}}" in (u.unresolved_reason or "") for u in bad)


def test_missing_sql_file_flags_unresolved(tmp_path):
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "d.py").write_text(
        "from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator\n"
        "op = SQLExecuteQueryOperator(task_id='t', dag_id='d', sql='sql/nope.sql', params={})\n",
        encoding="utf-8")
    units = collect(str(tmp_path))
    assert any("sql file not found" in (u.unresolved_reason or "") for u in units)
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_collector.py -k "two_operators or missing_param or missing_sql" -q`
Expected: FAIL — current collector treats `sql='sql/build.sql'` as inline SQL text (does not load/render the file), so `dw.a`/`dw.b` never appear and no `unresolved_reason` is set.

- [ ] **Step 4: Rewrite the collector (additive)**

Replace `src/vcl/collector.py` with:

```python
from __future__ import annotations
import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from vcl.model import Origin
from vcl.render import render_params


@dataclass
class RawSqlUnit:
    sql: str
    origin: Origin
    seq: int
    unresolved_reason: Optional[str] = None


def _split_statements(sql: str):
    # naive ';' split is fine for the org's statement-per-line ETL style
    return [s.strip() for s in sql.split(";") if s.strip()]


def _literal_str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _literal_params(node) -> dict:
    """Extract a literal {str: str} dict from an ast.Dict; skip non-literal entries."""
    out: dict = {}
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            ks, vs = _literal_str(k), _literal_str(v)
            if ks is not None and vs is not None:
                out[ks] = vs
    return out


def _emit(text: str, params: dict, origin: Origin, out: list, counter: list):
    rendered, missing = render_params(text, params)
    reason = None
    if missing:
        keys = ", ".join("{{params.%s}}" % m for m in missing)
        reason = (f"unresolved param(s) {keys} "
                  f"(file={origin.file}, dag={origin.dag_id}, task={origin.task_id})")
    for stmt in _split_statements(rendered):
        # only the statements that still carry an unrendered placeholder are unresolved
        out.append(RawSqlUnit(sql=stmt, origin=origin, seq=counter[0],
                              unresolved_reason=(reason if "{{" in stmt else None)))
        counter[0] += 1


def _collect_sql_file(path: Path, repo_root: Path, out: list, counter: list):
    rel = str(path.relative_to(repo_root))
    for stmt in _split_statements(path.read_text(encoding="utf-8")):
        out.append(RawSqlUnit(sql=stmt, origin=Origin(file=rel), seq=counter[0]))
        counter[0] += 1


def _collect_dag_file(path: Path, repo_root: Path, out: list, counter: list, referenced: set):
    rel = str(path.relative_to(repo_root))
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and getattr(node.func, "id", None) == "SQLExecuteQueryOperator"):
            continue
        kwargs = {k.arg: k.value for k in node.keywords}
        sql_val = _literal_str(kwargs.get("sql"))
        if sql_val is None:
            continue  # only literal sql= supported
        dag_id = _literal_str(kwargs.get("dag_id"))
        task_id = _literal_str(kwargs.get("task_id"))
        params = _literal_params(kwargs.get("params"))
        if sql_val.endswith(".sql"):
            referenced.add(sql_val.replace("\\", "/"))
            origin = Origin(file=sql_val, dag_id=dag_id, task_id=task_id)
            sql_path = repo_root / sql_val
            if not sql_path.is_file():
                out.append(RawSqlUnit(
                    sql="", origin=origin, seq=counter[0],
                    unresolved_reason=f"sql file not found: {sql_val} (dag={dag_id}, task={task_id})"))
                counter[0] += 1
                continue
            _emit(sql_path.read_text(encoding="utf-8"), params, origin, out, counter)
        else:
            _emit(sql_val, params, Origin(file=rel, dag_id=dag_id, task_id=task_id),
                  out, counter)


def collect(repo_root: str) -> list[RawSqlUnit]:
    root = Path(repo_root)
    out: list = []
    counter = [0]
    referenced: set = set()
    # DAGs first, so we know which .sql files an operator runs.
    for path in sorted(root.rglob("*.py")):
        _collect_dag_file(path, root, out, counter, referenced)
    # Standalone .sql NOT run by an operator (retained until the Task 4 cutover).
    for path in sorted(root.rglob("*.sql")):
        rel = str(path.relative_to(root)).replace("\\", "/")
        if rel in referenced:
            continue
        _collect_sql_file(path, root, out, counter)
    return out
```

- [ ] **Step 5: Run the collector tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_collector.py -q`
Expected: PASS (new param tests + the existing `test_collects_sql_files_and_dag_inline_sql`, which still holds: `repo_min`'s standalone `.sql` is unreferenced so still walked, and the inline `build_report` DAG SQL is still collected).

- [ ] **Step 6: Add a param end-to-end build test**

Add to `tests/test_cli_build.py`:

```python
def test_param_repo_builds_two_targets_and_flags_missing(tmp_path):
    art = tmp_path / "art.duckdb"
    rep = tmp_path / "report.json"
    repo = Path(__file__).parent / "fixtures" / "repo_params"
    snap = repo / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(repo), "--out", str(art),
               "--report", str(rep), "--catalog", str(snap)])
    assert rc == 0
    con = duckdb.connect(str(art), read_only=True)
    tables = {r[0] for r in con.execute("SELECT id FROM tables").fetchall()}
    assert "dw.a" in tables and "dw.b" in tables          # two-operator split resolved
    # :date bind preserved in the reconstructed SQL
    rec = con.execute("SELECT recreate_sql FROM columns WHERE id='dw.a.id'").fetchone()
    assert rec and rec[0] and ":date" in rec[0]
    con.close()
    report = json.loads(rep.read_text())
    assert any("{{params.missing}}" in u.get("error", "") for u in report["unresolved"])
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cli_build.py tests/test_collector.py -q`
Expected: PASS.

- [ ] **Step 8: Run the full suite + commit**

Run: `.\.venv\Scripts\python.exe -m pytest -q` → all pass. Existing fixtures (`repo_min`, scale, examples) have no operator that references a `.sql` path, so `referenced` stays empty for them and the `.sql` walk is unchanged — no regressions.

```bash
git add src/vcl/collector.py tests/fixtures/repo_params tests/test_collector.py tests/test_cli_build.py
git commit -m "feat(collector): DAG-driven {{params.X}} resolution (additive)"
```

---

### Task 4: Cutover — DAG-only collection, drop DDL fallback, migrate repo_min + scale

**Files:**
- Modify: `src/vcl/collector.py` (remove the `.sql` walk + `referenced` set)
- Modify: `src/vcl/cli.py` (remove DDL-from-`.sql` fallback)
- Create: `tests/fixtures/repo_min/dags/build_orders.py`, `tests/fixtures/repo_min/catalog.snapshot.json`
- Delete: `tests/fixtures/repo_min/ddl/all.sql`
- Modify: `tests/conftest.py`, `tests/test_collector.py`, `tests/test_cli_build.py`, `tests/test_scale.py`

**Interfaces:**
- Consumes: everything from Tasks 1–3; `load_catalog` (Plan A).
- Produces: `collect(repo_root)` walks **only** DAGs (no `.sql` walk). `cmd_build` builds schema solely from `--catalog` (snapshot or live); no DDL fallback.

- [ ] **Step 1: Migrate the `repo_min` fixture**

Create `tests/fixtures/repo_min/dags/build_orders.py`:

```python
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

# Runs the orders staging insert + the rename swap (DML/plumbing only — no DDL).
build = SQLExecuteQueryOperator(
    task_id="build_orders", dag_id="build_orders", sql="sql/build_orders.sql")
```

Create `tests/fixtures/repo_min/catalog.snapshot.json` (the schema previously in `ddl/all.sql`):

```json
{
  "catalog_snapshot": {
    "version": 1,
    "tables": {
      "src_sales.orders_raw": [
        {"name": "order_id", "data_type": "INT", "ordinal": 1},
        {"name": "amount", "data_type": "INT", "ordinal": 2}
      ],
      "dw.orders": [
        {"name": "order_id", "data_type": "INT", "ordinal": 1},
        {"name": "amount", "data_type": "INT", "ordinal": 2}
      ],
      "dw.orders_stg": [
        {"name": "order_id", "data_type": "INT", "ordinal": 1},
        {"name": "amount", "data_type": "INT", "ordinal": 2}
      ],
      "dw.report": [
        {"name": "order_id", "data_type": "INT", "ordinal": 1},
        {"name": "total", "data_type": "INT", "ordinal": 2}
      ],
      "dw.report_stg": [
        {"name": "order_id", "data_type": "INT", "ordinal": 1},
        {"name": "total", "data_type": "INT", "ordinal": 2}
      ]
    }
  }
}
```

Delete `tests/fixtures/repo_min/ddl/all.sql` (and the now-empty `ddl/` directory). Leave `sql/build_orders.sql` and `dags/build_report.py` unchanged.

- [ ] **Step 2: Point the test catalog at the snapshot**

In `tests/conftest.py`, change the `built_artifact` build call to pass the snapshot:

```python
    out = tmp_path_factory.mktemp("artifact") / "lineage.duckdb"
    snap = fixture_repo / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(fixture_repo), "--out", str(out),
               "--catalog", str(snap)])
    assert rc == 0
```

In `tests/test_cli_build.py`, update `test_build_end_to_end_ddl_only` to pass `--catalog` (the repo no longer carries DDL; schema comes from the snapshot). Add after computing `art`/`rep`:

```python
    snap = FIX / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(FIX), "--out", str(art), "--report", str(rep),
               "--catalog", str(snap)])
```

(Leave its assertions unchanged — `dw.orders.amount` still inlines through the swap to `src_sales`.) `test_build_missing_repo_returns_2` is unchanged.

- [ ] **Step 3: Drop the `.sql` walk from the collector**

In `src/vcl/collector.py`: remove `_collect_sql_file`, drop the `referenced` parameter from `_collect_dag_file` (and the `referenced.add(...)` line), and replace `collect` with:

```python
def collect(repo_root: str) -> list[RawSqlUnit]:
    root = Path(repo_root)
    out: list = []
    counter = [0]
    for path in sorted(root.rglob("*.py")):
        _collect_dag_file(path, root, out, counter)
    return out
```

Change `_collect_dag_file`'s signature back to `(path, repo_root, out, counter)` and delete the line `referenced.add(sql_val.replace("\\", "/"))`.

- [ ] **Step 4: Remove the DDL-from-`.sql` fallback in the CLI**

In `src/vcl/cli.py` `cmd_build`, delete the `_looks_like_ddl` helper, the `ddl_texts`/`DdlCatalog.from_sql_texts` lines, and replace the resolver wiring with:

```python
    from vcl.assemble import assemble
    from vcl.artifact import write_artifact
    from vcl.catalog_config import load_catalog
    from vcl.schema import SchemaResolver

    catalog = load_catalog(args.catalog) if args.catalog else None
    resolver = SchemaResolver(primary=catalog, fallback=None)
    graph, report = assemble(str(repo), resolver)
```

(Remove the now-unused `from vcl.schema import DdlCatalog, SchemaResolver` / `from vcl.collector import collect` DDL-scan imports; keep whatever `assemble`/`write_artifact` need.)

- [ ] **Step 5: Rewrite `test_collector.py` for DAG-only collection**

Replace the body of `tests/test_collector.py`'s `test_collects_sql_files_and_dag_inline_sql` with a DAG-driven version (keep the param tests from Task 3):

```python
def test_collects_operator_sql_and_inline_dag_sql():
    units = collect(str(FIX))
    sqls = [u.sql.strip().lower() for u in units]
    # from sql/build_orders.sql via the build_orders operator
    assert any(s.startswith("insert into dw.orders_stg") for s in sqls)
    assert any(s.startswith("alter table dw.orders") for s in sqls)
    # from the inline build_report operator
    assert any(s.startswith("insert into dw.report_stg") for s in sqls)
    # operator-run .sql carries the file path origin
    assert any(u.origin.file and u.origin.file.endswith("build_orders.sql") for u in units)
    assert any(u.origin.dag_id == "build_report" for u in units)
    # standalone .sql is no longer collected on its own (no file-only origins)
    assert all(u.origin.dag_id is not None for u in units)
```

(`FIX` already points at `repo_min` in that file.)

- [ ] **Step 6: Migrate the scale generator**

In `tests/test_scale.py`, rewrite `_gen_repo` to emit DAGs + a snapshot instead of standalone `ddl/` + `sql/`:

```python
import json

def _gen_repo(root: Path):
    (root / "dags").mkdir(parents=True)
    (root / "sql").mkdir()
    cols = [f"c{i:02d}" for i in range(N_COLS)]
    collist = ", ".join(cols)

    sql, tables = [], {}
    coldefs = [{"name": c, "data_type": "INT", "ordinal": i + 1} for i, c in enumerate(cols)]
    for k in range(N_CHAINS):
        schemas = [f"src_c{k}"] + [f"wh_c{k}_{j}" for j in range(1, DEPTH)]
        for j, sch in enumerate(schemas):
            tables[f"{sch}.t"] = coldefs
            if j > 0:
                sql.append(f"INSERT INTO {sch}.t SELECT {collist} FROM {schemas[j-1]}.t;")

    tables["src_c0.topk"] = [
        {"name": cols[0], "data_type": "INT", "ordinal": 1},
        {"name": cols[1], "data_type": "INT", "ordinal": 2}]
    sql.append(
        f"INSERT INTO src_c0.topk SELECT {cols[0]}, {cols[1]} FROM src_c0.t "
        f"LIMIT 1 OVER (PARTITION BY {cols[0]} ORDER BY {cols[1]} DESC);")

    (root / "sql" / "build.sql").write_text("\n".join(sql), encoding="utf-8")
    (root / "dags" / "build.py").write_text(
        "from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator\n"
        "op = SQLExecuteQueryOperator(task_id='build', dag_id='scale', sql='sql/build.sql')\n",
        encoding="utf-8")
    (root / "catalog.snapshot.json").write_text(
        json.dumps({"catalog_snapshot": {"version": 1, "tables": tables}}), encoding="utf-8")
```

And update the build call in `test_scale_many_schemas_wide_chains`:

```python
    snap = repo / "catalog.snapshot.json"
    rc = main(["build", "--repo", str(repo), "--out", str(out), "--catalog", str(snap)])
```

(All other assertions stand: the same INSERTs run, now via one operator, and the snapshot supplies schema. `report["unresolved"] == []` holds — no params, no missing files.)

- [ ] **Step 7: Run the full suite to verify the cutover is green**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: all pass. The viewer/e2e tests build `repo_min` via the `built_artifact` fixture (now `--catalog` snapshot); `test_cli_build`, `test_collector`, `test_scale` updated; `repo_params` from Task 3 still builds (operators only). Report the exact summary line.

- [ ] **Step 8: Commit**

```bash
git add src/vcl/collector.py src/vcl/cli.py tests/conftest.py tests/test_collector.py tests/test_cli_build.py tests/test_scale.py tests/fixtures/repo_min
git commit -m "feat(collector): DAG-only collection; drop DDL-from-.sql fallback; migrate repo_min + scale"
```

---

### Task 5: Migrate example repos (warehouse_demo, stress_demo)

**Files:**
- Modify: `examples/warehouse_demo/` (add `dags/` + `catalog.snapshot.json`; the standalone `.sql` become operator-referenced)
- Modify: `examples/stress_demo/generate.py` (emit DAGs + snapshot)

**Interfaces:**
- Consumes: the DAG-only collector (Task 4). These are demo repos used for manual UI checks (`vcl serve`), not tests — this task makes `vcl build --repo examples/... --catalog .../catalog.snapshot.json` work again.

- [ ] **Step 1: Inspect the current example layout**

Run: `Get-ChildItem -Recurse examples/warehouse_demo | Select-Object FullName` and the same for `examples/stress_demo`. Note each `.sql` file and the CREATE TABLE definitions (these become the snapshot).

- [ ] **Step 2: warehouse_demo — add a DAG + snapshot**

For each existing build `.sql` under `examples/warehouse_demo/sql/`, add an operator in a new `examples/warehouse_demo/dags/build.py` referencing it by repo-root-relative path:

```python
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

# one operator per build .sql file (repo-root-relative paths)
op_orders = SQLExecuteQueryOperator(
    task_id="build_orders", dag_id="warehouse", sql="sql/<actual_file>.sql")
# ... repeat for each build .sql in sql/
```

Translate the CREATE TABLE statements in `examples/warehouse_demo/ddl/` into
`examples/warehouse_demo/catalog.snapshot.json` (same shape as
`tests/fixtures/repo_min/catalog.snapshot.json`: `{"catalog_snapshot":
{"version":1,"tables":{"schema.table":[{"name","data_type","ordinal"},...]}}}`),
one entry per declared column. Remove the `ddl/` `.sql` files (their content now
lives in the snapshot) — or leave them in place since the collector ignores
non-DAG files; deleting keeps the repo honest about "no DDL runs here".

- [ ] **Step 3: Verify warehouse_demo builds**

Run: `.\.venv\Scripts\vcl.exe build --repo examples\warehouse_demo --out examples\warehouse_demo\lineage.duckdb --catalog examples\warehouse_demo\catalog.snapshot.json`
Expected: exits 0, prints a non-zero table/column count. Spot-check: `.\.venv\Scripts\vcl.exe serve --artifact examples\warehouse_demo\lineage.duckdb` and confirm the sidebar lists tables.

- [ ] **Step 4: stress_demo — generator emits DAGs + snapshot**

Edit `examples/stress_demo/generate.py` the same way the `test_scale` `_gen_repo`
was migrated in Task 4: write `dags/build.py` with one operator referencing
`sql/build.sql`, and write `catalog.snapshot.json` built from the generated
tables/columns instead of `ddl/all.sql`. Update the file's usage docstring to
show the `--catalog catalog.snapshot.json` build invocation.

- [ ] **Step 5: Verify stress_demo builds**

Run: `.\.venv\Scripts\python.exe examples\stress_demo\generate.py` then
`.\.venv\Scripts\vcl.exe build --repo examples\stress_demo --out examples\stress_demo\lineage.duckdb --catalog examples\stress_demo\catalog.snapshot.json`
Expected: exits 0 with the expected schema/table counts.

- [ ] **Step 6: Commit**

```bash
git add examples/warehouse_demo examples/stress_demo
git commit -m "examples: migrate warehouse_demo + stress_demo to DAG operators + catalog snapshot"
```

---

## Self-Review

**Spec coverage:**
- Resolve `{{params.X}}` per operator → Task 1 (`render_params`) + Task 3 (collector applies it). ✓
- Keep `:binds` verbatim → Task 1 (regex only targets `params.`) + asserted in Tasks 1/3. ✓
- One `.sql`, two operators → two SQLs → Task 3 fixture + `test_two_operators_one_file_render_to_two_sqls` + the `dw.a`/`dw.b` build test. ✓
- DAG-driven collection; drop the `.sql` walk → Task 3 (additive, retained) → Task 4 (removed). ✓
- Missing param key / missing file → `unresolved_reason` → Tasks 2+3; surfaced in `report.unresolved` (Task 3 build test). ✓
- Build still succeeds on unresolved → Task 2 short-circuit + `assemble`'s existing routing; `rc == 0` asserted. ✓
- Prod schema from live `--catalog`; offline from snapshot → Plan A + Task 4 CLI rewrite. ✓
- Remove DDL-from-`.sql` fallback → Task 4. ✓
- Migrate `repo_min`, `test_scale`, examples → Tasks 4 (in-suite) + 5 (examples). ✓
- `RawSqlUnit.unresolved_reason`, `parse_unit` short-circuit → Task 2. ✓
- `SnapshotCatalog.from_obj` dot-less-key guard (Plan A carry-over) → Task 1. ✓

**Placeholder scan:** none — every code step shows complete code; Task 5's per-repo specifics are bounded by "one operator per existing build `.sql`" + "translate CREATE TABLEs to the snapshot shape" with the exact JSON format given (the example repos' file lists are discovered in Step 1, so they cannot be hardcoded here without inventing paths).

**Type consistency:** `render_params(text, params) -> (str, list[str])` consistent across Tasks 1/3; `RawSqlUnit(..., unresolved_reason=None)` consistent across Tasks 2/3/4; `_collect_dag_file` signature changes intentionally between Task 3 (with `referenced`) and Task 4 (without) — called out explicitly in Task 4 Step 3; snapshot JSON shape identical across all fixtures.

**Sequencing for green-before-commit:** Tasks 1–3 are additive (suite green throughout). Task 4 is the atomic cutover (collector + cli + repo_min + conftest + the three test files together) so the suite is green at its single commit. Task 5 touches only non-test example repos.
