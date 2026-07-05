# Offline Catalog Snapshot Implementation Plan (Plan A)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `vcl build --catalog <file>` read schema from an offline JSON catalog snapshot (no live Vertica), so tests and offline builds can supply column types/ordinals.

**Architecture:** Add a `SnapshotCatalog` reader implementing the existing `CatalogReader` protocol, and a `load_catalog(path)` loader that returns a `SnapshotCatalog` for a snapshot `.json` (top-level `catalog_snapshot` key) or the live `VerticaCatalog` for a connection config. Wire the CLI to use `load_catalog`. Purely additive — the current `.sql` walk and DDL fallback are untouched (those are removed later in Plan B), so the whole suite stays green.

**Tech Stack:** Python 3, sqlglot (unchanged), duckdb (artifact), pytest.

## Global Constraints

- Snapshot JSON is disambiguated from a connection config by a top-level `catalog_snapshot` key. Shape: `{"catalog_snapshot": {"version": 1, "tables": {"schema.table": [{"name","data_type","ordinal"}, ...]}}}`.
- `SnapshotCatalog` implements `CatalogReader`: `columns(schema, name) -> Optional[list[ColumnDef]]`, keyed by `table_id(schema, name)` (lowercased `"schema.name"`).
- `vertica_python` is a prod-only dependency — it must only be imported on the live connection path, never when loading a snapshot.
- `ColumnDef` fields are `name: str, data_type: str, ordinal: int` (from `src/vcl/schema.py`).
- `table_id(schema, name)` lowercases and joins as `"schema.name"` (from `src/vcl/model.py`).
- Run python via `.\.venv\Scripts\python.exe`; full suite: `.\.venv\Scripts\python.exe -m pytest -q`. Use the PowerShell tool on Windows.
- Branch `feat/spa-ux`. Commit messages end with: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.

---

## File Structure

- Modify `src/vcl/schema.py` — add `SnapshotCatalog` (reader + `from_obj`) beside `FakeCatalog`/`DdlCatalog`.
- Modify `src/vcl/catalog_config.py` — add `load_catalog(path)` that detects snapshot vs connection config.
- Modify `src/vcl/cli.py` — `cmd_build` uses `load_catalog` instead of `load_vertica_catalog`.
- Create `tests/fixtures/catalog_min.snapshot.json` — a snapshot for `repo_min`'s tables, with one deliberately distinctive type to prove the snapshot is the primary source.
- Modify `tests/test_schema.py` — unit tests for `SnapshotCatalog`.
- Create `tests/test_catalog_config.py` — unit test for `load_catalog` snapshot detection.
- Modify `tests/test_cli_build.py` — end-to-end test that `--catalog <snapshot>` feeds schema.

---

### Task 1: `SnapshotCatalog` reader

**Files:**
- Modify: `src/vcl/schema.py`
- Test: `tests/test_schema.py`

**Interfaces:**
- Consumes: `ColumnDef` (`name, data_type, ordinal`), `table_id` from `vcl.model`.
- Produces:
  - `SnapshotCatalog(data: dict[str, list[ColumnDef]])` — `data` keyed by `table_id`.
  - `SnapshotCatalog.from_obj(obj: dict) -> SnapshotCatalog` — parses a snapshot dict (`obj["catalog_snapshot"]["tables"]`, keys `"schema.table"`).
  - `SnapshotCatalog.columns(schema, name) -> Optional[list[ColumnDef]]`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_schema.py`:

```python
def test_snapshot_catalog_from_obj_resolves_columns():
    from vcl.schema import SnapshotCatalog
    obj = {"catalog_snapshot": {"version": 1, "tables": {
        "dw.orders": [
            {"name": "order_id", "data_type": "BIGINT", "ordinal": 1},
            {"name": "amount", "data_type": "INT", "ordinal": 2},
        ],
    }}}
    cat = SnapshotCatalog.from_obj(obj)
    cols = cat.columns("dw", "orders")
    assert [c.name for c in cols] == ["order_id", "amount"]
    assert cols[0].data_type == "BIGINT"
    assert cols[0].ordinal == 1
    assert cat.columns("dw", "missing") is None
    # keyed via table_id (case-insensitive)
    assert cat.columns("DW", "Orders") is not None
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_schema.py::test_snapshot_catalog_from_obj_resolves_columns -q`
Expected: FAIL — `ImportError: cannot import name 'SnapshotCatalog'`.

- [ ] **Step 3: Write the implementation**

In `src/vcl/schema.py`, add after the `DdlCatalog` class (it already imports `table_id` from `vcl.model` at the top):

```python
class SnapshotCatalog:
    """Offline catalog from a JSON snapshot. Same reader interface as
    FakeCatalog/VerticaCatalog; used by tests and offline builds."""
    def __init__(self, data: dict):
        self._data = data  # keyed by table_id(schema, name)

    @classmethod
    def from_obj(cls, obj: dict) -> "SnapshotCatalog":
        tables = obj["catalog_snapshot"].get("tables", {})
        data: dict = {}
        for key, cols in tables.items():
            schema, name = key.split(".", 1)
            data[table_id(schema, name)] = [
                ColumnDef(name=c["name"], data_type=c["data_type"],
                          ordinal=int(c["ordinal"]))
                for c in cols
            ]
        return cls(data)

    def columns(self, schema: str, name: str):
        return self._data.get(table_id(schema, name))
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_schema.py::test_snapshot_catalog_from_obj_resolves_columns -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/vcl/schema.py tests/test_schema.py
git commit -m "feat(catalog): SnapshotCatalog reader from JSON snapshot"
```

---

### Task 2: `load_catalog` snapshot/connection detection

**Files:**
- Modify: `src/vcl/catalog_config.py`
- Test: `tests/test_catalog_config.py`

**Interfaces:**
- Consumes: `SnapshotCatalog` (Task 1), `VerticaCatalog` (existing).
- Produces: `load_catalog(path: str) -> CatalogReader` — returns `SnapshotCatalog` when the JSON has a top-level `catalog_snapshot` key, else builds a live `VerticaCatalog` (importing `vertica_python` only on that branch).

- [ ] **Step 1: Write the failing test**

Create `tests/test_catalog_config.py`:

```python
import json
from pathlib import Path
from vcl.catalog_config import load_catalog
from vcl.schema import SnapshotCatalog


def test_load_catalog_returns_snapshot_for_snapshot_file(tmp_path):
    snap = {"catalog_snapshot": {"version": 1, "tables": {
        "dw.orders": [{"name": "order_id", "data_type": "INT", "ordinal": 1}],
    }}}
    p = tmp_path / "cat.snapshot.json"
    p.write_text(json.dumps(snap), encoding="utf-8")
    cat = load_catalog(str(p))
    assert isinstance(cat, SnapshotCatalog)
    assert [c.name for c in cat.columns("dw", "orders")] == ["order_id"]
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_catalog_config.py -q`
Expected: FAIL — `ImportError: cannot import name 'load_catalog'`.

- [ ] **Step 3: Write the implementation**

Replace the body of `src/vcl/catalog_config.py` with:

```python
from __future__ import annotations
import json
from pathlib import Path
from vcl.schema import VerticaCatalog, SnapshotCatalog


def load_catalog(config_path: str):
    """Load a schema catalog. A JSON file with a top-level ``catalog_snapshot``
    key is an offline snapshot (no DB). Anything else is treated as a
    vertica_python connection config and connects live."""
    obj = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if isinstance(obj, dict) and "catalog_snapshot" in obj:
        return SnapshotCatalog.from_obj(obj)
    import vertica_python  # prod-only dependency; only imported on the live path

    def connect():
        return vertica_python.connect(**obj)
    return VerticaCatalog(connect)


# Back-compat alias for the original loader name.
def load_vertica_catalog(config_path: str):
    return load_catalog(config_path)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_catalog_config.py -q`
Expected: PASS. (The connection branch is exercised in prod; it is not unit-tested here because importing `vertica_python` requires the prod-only dependency.)

- [ ] **Step 5: Commit**

```bash
git add src/vcl/catalog_config.py tests/test_catalog_config.py
git commit -m "feat(catalog): load_catalog detects snapshot vs live connection"
```

---

### Task 3: CLI uses `load_catalog`; end-to-end snapshot build

**Files:**
- Modify: `src/vcl/cli.py:38-40`
- Create: `tests/fixtures/catalog_min.snapshot.json`
- Test: `tests/test_cli_build.py`

**Interfaces:**
- Consumes: `load_catalog` (Task 2). The existing `SchemaResolver(primary=..., fallback=ddl_catalog)` precedence is unchanged — primary (the loaded catalog) wins over the DDL fallback.
- Produces: a `vcl build --catalog <snapshot.json>` path where column types come from the snapshot.

- [ ] **Step 1: Write the failing test**

Create `tests/fixtures/catalog_min.snapshot.json`:

```json
{
  "catalog_snapshot": {
    "version": 1,
    "tables": {
      "src_sales.orders_raw": [
        {"name": "order_id", "data_type": "BIGINT", "ordinal": 1},
        {"name": "amount", "data_type": "INT", "ordinal": 2}
      ],
      "dw.orders": [
        {"name": "order_id", "data_type": "BIGINT", "ordinal": 1},
        {"name": "amount", "data_type": "INT", "ordinal": 2}
      ],
      "dw.orders_stg": [
        {"name": "order_id", "data_type": "BIGINT", "ordinal": 1},
        {"name": "amount", "data_type": "INT", "ordinal": 2}
      ]
    }
  }
}
```

Add to `tests/test_cli_build.py`:

```python
def test_build_uses_catalog_snapshot_types(tmp_path):
    art = tmp_path / "art.duckdb"
    snap = Path(__file__).parent / "fixtures" / "catalog_min.snapshot.json"
    rc = main(["build", "--repo", str(FIX), "--out", str(art),
               "--catalog", str(snap)])
    assert rc == 0
    con = duckdb.connect(str(art), read_only=True)
    # The snapshot declares order_id as BIGINT; the DDL fallback says INT.
    # Snapshot is primary, so BIGINT must win.
    dt = con.execute(
        "SELECT data_type FROM columns WHERE id='dw.orders.order_id'").fetchone()
    assert dt and dt[0] == "BIGINT"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cli_build.py::test_build_uses_catalog_snapshot_types -q`
Expected: FAIL — the CLI still calls `load_vertica_catalog`, which on a snapshot file would try `vertica_python.connect(**snapshot_dict)` and error (or, if it imported, mis-handle it). The assertion on `BIGINT` is unmet.

- [ ] **Step 3: Write the implementation**

In `src/vcl/cli.py`, change the catalog branch in `cmd_build` (currently lines 38-40):

```python
    if args.catalog:
        from vcl.catalog_config import load_catalog
        resolver = SchemaResolver(primary=load_catalog(args.catalog), fallback=ddl_catalog)
    else:
        resolver = SchemaResolver(primary=ddl_catalog, fallback=None)
```

(Only the import name and function call change from `load_vertica_catalog` to `load_catalog`; the `fallback=ddl_catalog` and the `else` branch stay exactly as they are — Plan B removes the DDL fallback later.)

- [ ] **Step 4: Run the test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cli_build.py -q`
Expected: PASS (the new test plus the existing `test_build_end_to_end_ddl_only` and `test_build_missing_repo_returns_2`).

- [ ] **Step 5: Run the full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: all previously-passing tests still pass plus the new ones (no regressions; this plan is additive).

- [ ] **Step 6: Commit**

```bash
git add src/vcl/cli.py tests/fixtures/catalog_min.snapshot.json tests/test_cli_build.py
git commit -m "feat(cli): build reads schema from an offline catalog snapshot"
```

---

## Self-Review

**Spec coverage (snapshot portion of the spec):**
- `SnapshotCatalog` reader, `from_obj`, `columns`, keyed by `table_id` → Task 1. ✓
- Snapshot JSON format with top-level `catalog_snapshot` key → Tasks 1/3 (fixture + `from_obj`). ✓
- `load_catalog` detects snapshot vs connection; `vertica_python` imported only on live path → Task 2. ✓
- CLI `--catalog` accepts a snapshot; primary-over-fallback precedence proven (BIGINT wins) → Task 3. ✓
- Additive (no `.sql` walk / DDL fallback removal — that is Plan B) → no task touches `collector.py`; `fallback=ddl_catalog` retained. ✓

**Placeholder scan:** none — every code step is complete.

**Type consistency:** `SnapshotCatalog(data)`, `from_obj(obj)`, `columns(schema, name)` consistent across Tasks 1–3; `load_catalog(path)` consistent across Tasks 2–3; `ColumnDef(name, data_type, ordinal)` matches `schema.py`.

**Note for Plan B:** this plan keeps the DDL-from-`.sql` fallback and the `.sql` walk. Plan B removes both, makes collection DAG-driven, adds param rendering, and migrates `repo_min`/`test_scale`/examples to DAG operators + snapshot — at which point the `else` branch in `cmd_build` and the `_looks_like_ddl`/`DdlCatalog.from_sql_texts` wiring are deleted.
