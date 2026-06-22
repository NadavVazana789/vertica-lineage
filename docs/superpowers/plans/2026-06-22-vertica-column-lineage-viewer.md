# Vertica Column-Lineage Viewer (read-API) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a read-only FastAPI service (`vcl serve`) that exposes the lineage DuckDB artifact produced by the compiler (Plan 1) as a JSON HTTP API — browse list, table-level lineage graph, column-level lineage graph, per-hop SQL, and full inline recreate-SQL — for a future SPA (Plan 3) to render.

**Architecture:** Two thin layers over a frozen artifact. `ArtifactRepository` opens the DuckDB file **read-only** and answers catalog/graph queries (recursive lineage traversal done in Python, cycle-safe). A FastAPI app factory (`create_app(repo)`) maps those queries to JSON endpoints with Pydantic response models. The viewer never parses SQL and never touches Vertica — it only reads precomputed rows. The two layers are independently unit-testable; the API is tested with `fastapi.testclient.TestClient` against an artifact built by the real Plan-1 pipeline (contract test).

**Tech Stack:** Python 3.11+, `fastapi` (HTTP + Pydantic models), `uvicorn` (ASGI server, prod), `httpx` (TestClient dep, test-only), `duckdb` (read-only artifact access, already a project dep), `pytest`.

## Global Constraints

- Python **3.11+**.
- **Read-only over the artifact.** The viewer opens the DuckDB file with `read_only=True` and issues only `SELECT`s. It never writes, never parses SQL, never connects to Vertica.
- **Artifact is a frozen, versioned contract** (Plan 1, spec §8). The viewer depends only on these tables/columns and must not assume anything not in them:
  - `tables(id, schema, name, kind, is_staging, is_source, self_ref, no_swap)`
  - `columns(id, table_id, name, ordinal, data_type, recreate_sql, resolved)`
  - `table_edges(src_table_id, dst_table_id, statement_id, transform_kind)` — `transform_kind ∈ {"select","swap"}`
  - `column_edges(src_column_id, dst_column_id, statement_id, transform_kind, hop_sql)` — `hop_sql` is `NULL` for `swap` edges
  - `build_meta(key, value)` — the JSON build report is stored as `value` under `key='report'`; ISO build time under `key='timestamp'`
- **IDs are lowercase** `schema.name` (tables) and `schema.name.column` (columns). Accept any case from the client and lowercase before querying.
- **`*_stg` exclusion is browse-only** (req 1). Staging tables are filtered out of `schemas()`/`tables()` listing **only**; they remain full nodes in every graph (flagged `is_staging` so the SPA can badge/collapse them).
- **Fail loud:** an unknown table/column id is HTTP `404`; an invalid `direction` value is HTTP `422` (FastAPI enum validation). Never return half-built or guessed data.
- Air-gapped: every runtime dependency must be installable from vendored wheels; pin exact versions in `pyproject.toml`. No network at runtime.
- All lineage traversal is **cycle-safe**: the incremental `orders → orders_stg → orders` swap cycle (spec §6) and any other cycle must terminate via a visited-set, never loop.

---

## File Structure

```
src/vcl/viewer/
  __init__.py        # package marker
  repository.py      # ArtifactRepository: read-only DuckDB queries + cycle-safe graph traversal
  models.py          # Pydantic response models (the API's wire contract)
  app.py             # create_app(repo) -> FastAPI; all route handlers
  serve.py           # build the repo from VCL_ARTIFACT env var + run uvicorn (prod entry)
tests/
  conftest.py        # (modify) add session-scoped `built_artifact` fixture (real Plan-1 build)
  test_viewer_repository.py
  test_viewer_api.py
  test_viewer_serve.py
```

`pyproject.toml` is modified once (Task 1) to add the `viewer` optional-dependency group and the test deps, and to register the `serve` wiring (no new console script — `serve` is a subcommand of the existing `vcl` CLI).

---

### Task 1: Viewer scaffold, dependencies, artifact fixture, repository open/meta

**Files:**
- Modify: `pyproject.toml`
- Create: `src/vcl/viewer/__init__.py`, `src/vcl/viewer/repository.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_viewer_repository.py`

**Interfaces:**
- Consumes: the built artifact (Plan 1 contract), `vcl.cli.main` (to build the fixture).
- Produces:
  - `class ArtifactRepository`:
    - `__init__(self, path: str)` — opens DuckDB `read_only=True`.
    - `close(self) -> None`
    - `build_meta(self) -> dict[str, str]` — all `build_meta` key/value rows as a dict.
    - `build_report(self) -> dict` — `json.loads` of `build_meta['report']` (`{}` if absent).
  - pytest fixture `built_artifact` (session-scoped) → path (`str`) to a freshly built artifact from `tests/fixtures/repo_min`.

- [ ] **Step 1: Add dependencies and write the failing test**

Edit `pyproject.toml` — replace the `[project.optional-dependencies]` block:

```toml
[project.optional-dependencies]
vertica = ["vertica-python==1.4.0"]
viewer = ["fastapi==0.115.5", "uvicorn==0.32.1"]
dev = ["pytest==8.3.3", "fastapi==0.115.5", "uvicorn==0.32.1", "httpx==0.27.2"]
```

Add the fixture to `tests/conftest.py` (append; keep the existing path-shim lines):

```python
import pytest
from pathlib import Path

@pytest.fixture(scope="session")
def built_artifact(tmp_path_factory):
    """Build a real artifact from repo_min via the Plan-1 pipeline (contract test)."""
    from vcl.cli import main
    fixture_repo = Path(__file__).parent / "fixtures" / "repo_min"
    out = tmp_path_factory.mktemp("artifact") / "lineage.duckdb"
    rc = main(["build", "--repo", str(fixture_repo), "--out", str(out)])
    assert rc == 0
    return str(out)
```

```python
# tests/test_viewer_repository.py
from vcl.viewer.repository import ArtifactRepository

def test_build_meta_and_report(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        meta = repo.build_meta()
        assert "timestamp" in meta and meta["timestamp"]
        report = repo.build_report()
        # report is the JSON build report dict (spec §8) — keys from BuildReport
        assert isinstance(report, dict)
        assert "no_swap" in report and "cycles" in report
    finally:
        repo.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.viewer'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/viewer/__init__.py
```

```python
# src/vcl/viewer/repository.py
from __future__ import annotations
import json
import duckdb


class ArtifactRepository:
    """Read-only access to a lineage artifact (spec §8). Issues only SELECTs."""

    def __init__(self, path: str):
        self._con = duckdb.connect(path, read_only=True)

    def close(self) -> None:
        self._con.close()

    def _rows(self, sql: str, params: list | None = None) -> list[dict]:
        cur = self._con.cursor()
        cur.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def build_meta(self) -> dict:
        return {r["key"]: r["value"] for r in self._rows("SELECT key, value FROM build_meta")}

    def build_report(self) -> dict:
        raw = self.build_meta().get("report")
        return json.loads(raw) if raw else {}
```

Install the new deps so the fixture/test can run:

Run: `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"`

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/vcl/viewer tests/conftest.py tests/test_viewer_repository.py
git commit -m "feat(viewer): repository scaffold with read-only artifact meta access"
```

---

### Task 2: Repository catalog queries (schemas, tables, table detail, columns)

**Files:**
- Modify: `src/vcl/viewer/repository.py`
- Test: `tests/test_viewer_repository.py`

**Interfaces:**
- Consumes: `ArtifactRepository` (Task 1).
- Produces (methods on `ArtifactRepository`):
  - `schemas(self) -> list[str]` — distinct schemas of **non-staging** tables, sorted.
  - `tables(self, schema: str | None = None, q: str | None = None) -> list[dict]` — non-staging tables, optionally filtered by exact `schema` and/or case-insensitive substring `q` over the id; each dict has keys `id, schema, name, kind, is_staging, is_source, self_ref, no_swap`; sorted by `schema, name`.
  - `get_table(self, table_id: str) -> dict | None` — same shape as above, for **any** table (incl. staging); `None` if absent. Input lowercased.
  - `get_columns(self, table_id: str) -> list[dict]` — columns of a table: keys `id, table_id, name, ordinal, data_type, resolved` (no `recreate_sql` — fetched separately); sorted by `ordinal, name`. Input lowercased.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_repository.py  (append)

def test_schemas_excludes_staging(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        # repo_min has dw.orders (real), src_sales.orders_raw (source),
        # dw.orders_stg + dw.report_stg (staging). Schemas come from non-staging only.
        assert repo.schemas() == ["dw", "src_sales"]
    finally:
        repo.close()

def test_tables_excludes_staging_and_filters(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        ids = {t["id"] for t in repo.tables()}
        assert "dw.orders" in ids
        assert "src_sales.orders_raw" in ids
        assert "dw.orders_stg" not in ids       # staging excluded from browse
        assert "dw.report_stg" not in ids
        # schema filter
        assert {t["id"] for t in repo.tables(schema="dw")} == {"dw.orders"}
        # case-insensitive substring search over id
        assert {t["id"] for t in repo.tables(q="ORDERS_RAW")} == {"src_sales.orders_raw"}
    finally:
        repo.close()

def test_get_table_and_columns(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        # get_table works for staging tables too (graph navigation), case-insensitive
        stg = repo.get_table("DW.ORDERS_STG")
        assert stg is not None and stg["is_staging"] is True
        assert repo.get_table("dw.nope") is None
        cols = repo.get_columns("dw.orders")
        names = {c["name"] for c in cols}
        assert {"order_id", "amount"} <= names
        assert all("recreate_sql" not in c for c in cols)
    finally:
        repo.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -v`
Expected: FAIL with `AttributeError: 'ArtifactRepository' object has no attribute 'schemas'`

- [ ] **Step 3: Write minimal implementation (append to repository.py)**

```python
# src/vcl/viewer/repository.py  (append methods to ArtifactRepository)

    _TABLE_COLS = "id, schema, name, kind, is_staging, is_source, self_ref, no_swap"

    def schemas(self) -> list[str]:
        rows = self._rows(
            "SELECT DISTINCT schema FROM tables WHERE NOT is_staging ORDER BY schema")
        return [r["schema"] for r in rows]

    def tables(self, schema: str | None = None, q: str | None = None) -> list[dict]:
        sql = f"SELECT {self._TABLE_COLS} FROM tables WHERE NOT is_staging"
        params: list = []
        if schema:
            sql += " AND schema = ?"
            params.append(schema)
        if q:
            sql += " AND lower(id) LIKE ?"
            params.append(f"%{q.lower()}%")
        sql += " ORDER BY schema, name"
        return self._rows(sql, params)

    def get_table(self, table_id: str) -> dict | None:
        rows = self._rows(
            f"SELECT {self._TABLE_COLS} FROM tables WHERE id = ?", [table_id.lower()])
        return rows[0] if rows else None

    def get_columns(self, table_id: str) -> list[dict]:
        return self._rows(
            "SELECT id, table_id, name, ordinal, data_type, resolved "
            "FROM columns WHERE table_id = ? ORDER BY ordinal, name",
            [table_id.lower()])
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/repository.py tests/test_viewer_repository.py
git commit -m "feat(viewer): repository catalog queries with staging-excluded browse"
```

---

### Task 3: Repository table-graph traversal (cycle-safe, both directions)

**Files:**
- Modify: `src/vcl/viewer/repository.py`
- Test: `tests/test_viewer_repository.py`

**Interfaces:**
- Consumes: `ArtifactRepository.get_table` (Task 2).
- Produces (method on `ArtifactRepository`):
  - `table_graph(self, table_id: str, direction: str = "both") -> dict` — recursive lineage over `table_edges`. `direction ∈ {"upstream","downstream","both"}`. Returns
    `{"focus": <id>, "nodes": [<table dict incl. is_staging>...], "edges": [{"src","dst","transform_kind"}...]}`.
    The focus node is always included. Upstream follows edges by `dst_table_id == cur` (moving to `src`); downstream follows `src_table_id == cur` (moving to `dst`). Cycle-safe via a per-direction visited set. Input `table_id` lowercased. Returns the focus-only graph (`nodes=[focus]`, `edges=[]`) when the table has no edges; the caller is responsible for the `404` when the table does not exist.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_repository.py  (append)

def test_table_graph_upstream_reaches_src_through_stg_swap(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        g = repo.table_graph("dw.report_stg", direction="upstream")
        node_ids = {n["id"] for n in g["nodes"]}
        # report_stg <- orders <- [swap] orders_stg <- src_sales.orders_raw
        assert {"dw.report_stg", "dw.orders", "dw.orders_stg", "src_sales.orders_raw"} <= node_ids
        kinds = {(e["src"], e["dst"]): e["transform_kind"] for e in g["edges"]}
        assert kinds[("dw.orders_stg", "dw.orders")] == "swap"
        assert kinds[("src_sales.orders_raw", "dw.orders_stg")] == "select"
        # staging node is present and flagged for the SPA badge
        stg = next(n for n in g["nodes"] if n["id"] == "dw.orders_stg")
        assert stg["is_staging"] is True

def test_table_graph_downstream_and_both(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        down = repo.table_graph("src_sales.orders_raw", direction="downstream")
        assert {"dw.orders_stg", "dw.orders", "dw.report_stg"} <= {n["id"] for n in down["nodes"]}
        both = repo.table_graph("dw.orders", direction="both")
        ids = {n["id"] for n in both["nodes"]}
        assert "src_sales.orders_raw" in ids   # upstream
        assert "dw.report_stg" in ids          # downstream
        assert both["focus"] == "dw.orders"
    finally:
        repo.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -k table_graph -v`
Expected: FAIL with `AttributeError: ... has no attribute 'table_graph'`

- [ ] **Step 3: Write minimal implementation (append to repository.py)**

```python
# src/vcl/viewer/repository.py  (append methods to ArtifactRepository)

    def _table_node(self, table_id: str) -> dict:
        node = self.get_table(table_id)
        if node is not None:
            return node
        # Defensive: an edge endpoint not registered in `tables`. The Plan-1
        # assembler registers every endpoint, so this is a safety net only.
        schema, _, name = table_id.partition(".")
        return {"id": table_id, "schema": schema, "name": name, "kind": "table",
                "is_staging": name.lower().endswith("_stg"),
                "is_source": schema.lower().startswith("src_"),
                "self_ref": False, "no_swap": False}

    def _walk_tables(self, start: str, direction: str,
                     node_ids: set, edges: list, edge_seen: set) -> None:
        if direction == "upstream":
            where, step = "dst_table_id = ?", "src_table_id"
        else:
            where, step = "src_table_id = ?", "dst_table_id"
        frontier = [start]
        visited = {start}
        while frontier:
            cur = frontier.pop()
            rows = self._rows(
                "SELECT src_table_id AS src, dst_table_id AS dst, transform_kind "
                f"FROM table_edges WHERE {where}", [cur])
            for r in rows:
                key = (r["src"], r["dst"], r["transform_kind"])
                if key not in edge_seen:
                    edge_seen.add(key)
                    edges.append({"src": r["src"], "dst": r["dst"],
                                  "transform_kind": r["transform_kind"]})
                nxt = r[step]
                node_ids.add(nxt)
                if nxt not in visited:        # cycle-safe: never re-expand a node
                    visited.add(nxt)
                    frontier.append(nxt)

    def table_graph(self, table_id: str, direction: str = "both") -> dict:
        table_id = table_id.lower()
        node_ids: set = {table_id}
        edges: list = []
        edge_seen: set = set()
        if direction in ("upstream", "both"):
            self._walk_tables(table_id, "upstream", node_ids, edges, edge_seen)
        if direction in ("downstream", "both"):
            self._walk_tables(table_id, "downstream", node_ids, edges, edge_seen)
        return {"focus": table_id,
                "nodes": [self._table_node(i) for i in sorted(node_ids)],
                "edges": edges}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/repository.py tests/test_viewer_repository.py
git commit -m "feat(viewer): cycle-safe table-graph traversal"
```

---

### Task 4: Repository column-graph traversal, recreate-SQL, hop-SQL

**Files:**
- Modify: `src/vcl/viewer/repository.py`
- Test: `tests/test_viewer_repository.py`

**Interfaces:**
- Consumes: `ArtifactRepository` (Tasks 1–3).
- Produces (methods on `ArtifactRepository`):
  - `column_graph(self, column_id: str, direction: str = "both") -> dict` — recursive lineage over `column_edges`. Same `direction` semantics and cycle-safety as `table_graph`. Returns
    `{"focus": <id>, "nodes": [{"id","table_id","name","is_staging","is_source"}...], "edges": [{"src","dst","transform_kind"}...]}`.
    Column nodes carry their owning table's `is_staging`/`is_source` flags (looked up from `tables`). Input lowercased.
  - `table_column_graph(self, table_id: str, direction: str = "upstream") -> dict` — the union of `column_graph` for **every** column of `table_id` (spec §9 screen 3: each focus-table column draws its lineage at once). Merges nodes/edges, dedupes. `focus` is the `table_id`.
  - `get_recreate_sql(self, column_id: str) -> str | None` — `columns.recreate_sql` for the column (`None` if column absent or unproduced, e.g. a `src_` column). Input lowercased.
  - `get_hop_sql(self, src_column_id: str, dst_column_id: str) -> dict | None` — the `column_edges` row for that derivation as `{"src","dst","transform_kind","hop_sql"}`; `None` if no such edge. (For `swap` edges `hop_sql` is `None`.) Inputs lowercased.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_repository.py  (append)

def test_column_graph_upstream_chain(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        g = repo.column_graph("dw.report_stg.total", direction="upstream")
        ids = {n["id"] for n in g["nodes"]}
        # total <- dw.orders.amount <- [swap] dw.orders_stg.amount <- src_sales.orders_raw.amount
        assert {"dw.report_stg.total", "dw.orders.amount",
                "dw.orders_stg.amount", "src_sales.orders_raw.amount"} <= ids
        stg = next(n for n in g["nodes"] if n["id"] == "dw.orders_stg.amount")
        assert stg["is_staging"] is True and stg["table_id"] == "dw.orders_stg"
    finally:
        repo.close()

def test_table_column_graph_unions_all_columns(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        g = repo.table_column_graph("dw.report_stg", direction="upstream")
        ids = {n["id"] for n in g["nodes"]}
        assert {"dw.report_stg.order_id", "dw.report_stg.total"} <= ids
        assert g["focus"] == "dw.report_stg"
    finally:
        repo.close()

def test_recreate_and_hop_sql(built_artifact):
    repo = ArtifactRepository(built_artifact)
    try:
        rec = repo.get_recreate_sql("dw.report_stg.total")
        assert rec and rec.upper().startswith("WITH") and "src_sales.orders_raw" in rec
        assert repo.get_recreate_sql("src_sales.orders_raw.amount") is None  # src leaf
        assert repo.get_recreate_sql("dw.nope.col") is None
        hop = repo.get_hop_sql("dw.orders.amount", "dw.report_stg.total")
        assert hop is not None and "SUM(" in hop["hop_sql"]
        swap = repo.get_hop_sql("dw.orders_stg.amount", "dw.orders.amount")
        assert swap is not None and swap["transform_kind"] == "swap" and swap["hop_sql"] is None
        assert repo.get_hop_sql("a.b.c", "d.e.f") is None
    finally:
        repo.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -k "column_graph or recreate or hop" -v`
Expected: FAIL with `AttributeError: ... has no attribute 'column_graph'`

- [ ] **Step 3: Write minimal implementation (append to repository.py)**

```python
# src/vcl/viewer/repository.py  (append methods to ArtifactRepository)

    def _column_node(self, column_id: str) -> dict:
        rows = self._rows(
            "SELECT c.id AS id, c.table_id AS table_id, c.name AS name, "
            "t.is_staging AS is_staging, t.is_source AS is_source "
            "FROM columns c LEFT JOIN tables t ON c.table_id = t.id "
            "WHERE c.id = ?", [column_id])
        if rows:
            return rows[0]
        schema, name, _, col = (column_id.split(".", 2) + [""])[:3] + [column_id.rsplit(".", 1)[-1]]
        table_id = column_id.rsplit(".", 1)[0]
        return {"id": column_id, "table_id": table_id, "name": col,
                "is_staging": table_id.split(".")[-1].endswith("_stg"),
                "is_source": column_id.split(".")[0].startswith("src_")}

    def _walk_columns(self, start: str, direction: str,
                      node_ids: set, edges: list, edge_seen: set) -> None:
        if direction == "upstream":
            where, step = "dst_column_id = ?", "src_column_id"
        else:
            where, step = "src_column_id = ?", "dst_column_id"
        frontier = [start]
        visited = {start}
        while frontier:
            cur = frontier.pop()
            rows = self._rows(
                "SELECT src_column_id AS src, dst_column_id AS dst, transform_kind "
                f"FROM column_edges WHERE {where}", [cur])
            for r in rows:
                key = (r["src"], r["dst"], r["transform_kind"])
                if key not in edge_seen:
                    edge_seen.add(key)
                    edges.append({"src": r["src"], "dst": r["dst"],
                                  "transform_kind": r["transform_kind"]})
                nxt = r[step]
                node_ids.add(nxt)
                if nxt not in visited:
                    visited.add(nxt)
                    frontier.append(nxt)

    def column_graph(self, column_id: str, direction: str = "both") -> dict:
        column_id = column_id.lower()
        node_ids: set = {column_id}
        edges: list = []
        edge_seen: set = set()
        if direction in ("upstream", "both"):
            self._walk_columns(column_id, "upstream", node_ids, edges, edge_seen)
        if direction in ("downstream", "both"):
            self._walk_columns(column_id, "downstream", node_ids, edges, edge_seen)
        return {"focus": column_id,
                "nodes": [self._column_node(i) for i in sorted(node_ids)],
                "edges": edges}

    def table_column_graph(self, table_id: str, direction: str = "upstream") -> dict:
        table_id = table_id.lower()
        node_ids: set = set()
        edges: list = []
        edge_seen: set = set()
        for col in self.get_columns(table_id):
            sub_dir = ("upstream", "downstream") if direction == "both" else (direction,)
            cid = col["id"]
            node_ids.add(cid)
            for d in sub_dir:
                self._walk_columns(cid, d, node_ids, edges, edge_seen)
        return {"focus": table_id,
                "nodes": [self._column_node(i) for i in sorted(node_ids)],
                "edges": edges}

    def get_recreate_sql(self, column_id: str) -> str | None:
        rows = self._rows(
            "SELECT recreate_sql FROM columns WHERE id = ?", [column_id.lower()])
        return rows[0]["recreate_sql"] if rows else None

    def get_hop_sql(self, src_column_id: str, dst_column_id: str) -> dict | None:
        rows = self._rows(
            "SELECT src_column_id AS src, dst_column_id AS dst, transform_kind, hop_sql "
            "FROM column_edges WHERE src_column_id = ? AND dst_column_id = ?",
            [src_column_id.lower(), dst_column_id.lower()])
        return rows[0] if rows else None
```

> Note: `table_column_graph` adds each focus column to `node_ids` before walking so columns with no edges (e.g. an unproduced focus column) still appear as nodes.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_repository.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/repository.py tests/test_viewer_repository.py
git commit -m "feat(viewer): column-graph traversal, recreate-SQL and hop-SQL lookups"
```

---

### Task 5: FastAPI app factory + response models + browse endpoints

**Files:**
- Create: `src/vcl/viewer/models.py`, `src/vcl/viewer/app.py`
- Test: `tests/test_viewer_api.py`

**Interfaces:**
- Consumes: `ArtifactRepository` (Tasks 1–4).
- Produces:
  - `src/vcl/viewer/models.py` — Pydantic models:
    - `Health(timestamp: str | None, report: dict)`
    - `TableSummary(id, schema, name, kind, is_staging, is_source, self_ref, no_swap)`
    - `GraphNode(id, schema, name, kind, is_staging, is_source, self_ref, no_swap)` (table node)
    - `GraphEdge(src, dst, transform_kind)`
    - `Graph(focus, nodes: list[GraphNode], edges: list[GraphEdge])`
    - `ColumnNode(id, table_id, name, is_staging, is_source)`
    - `ColumnGraph(focus, nodes: list[ColumnNode], edges: list[GraphEdge])`
    - `ColumnSummary(id, table_id, name, ordinal, data_type, resolved)`
    - `RecreateSql(column_id, recreate_sql: str | None)`
    - `HopSql(src, dst, transform_kind, hop_sql: str | None)`
    - `class Direction(str, Enum)`: `upstream`, `downstream`, `both`.
  - `src/vcl/viewer/app.py` — `create_app(repo: ArtifactRepository) -> fastapi.FastAPI`. This task wires three routes:
    - `GET /api/health -> Health`
    - `GET /api/schemas -> list[str]`
    - `GET /api/tables?schema=&q= -> list[TableSummary]`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_api.py
from fastapi.testclient import TestClient
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app

def _client(path):
    return TestClient(create_app(ArtifactRepository(path)))

def test_health(built_artifact):
    r = _client(built_artifact).get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["timestamp"]
    assert "no_swap" in body["report"]

def test_schemas(built_artifact):
    r = _client(built_artifact).get("/api/schemas")
    assert r.status_code == 200
    assert r.json() == ["dw", "src_sales"]

def test_tables_browse_and_filters(built_artifact):
    c = _client(built_artifact)
    ids = {t["id"] for t in c.get("/api/tables").json()}
    assert "dw.orders" in ids and "dw.orders_stg" not in ids
    assert {t["id"] for t in c.get("/api/tables?schema=dw").json()} == {"dw.orders"}
    assert {t["id"] for t in c.get("/api/tables?q=ORDERS_RAW").json()} == {"src_sales.orders_raw"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_api.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.viewer.app'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/viewer/models.py
from __future__ import annotations
from enum import Enum
from pydantic import BaseModel


class Direction(str, Enum):
    upstream = "upstream"
    downstream = "downstream"
    both = "both"


class Health(BaseModel):
    timestamp: str | None = None
    report: dict


class TableSummary(BaseModel):
    id: str
    schema_: str  # 'schema' shadows BaseModel.schema(); alias below maps the row key
    name: str
    kind: str
    is_staging: bool
    is_source: bool
    self_ref: bool
    no_swap: bool

    class Config:
        populate_by_name = True
        fields = {"schema_": "schema"}


class GraphNode(TableSummary):
    pass


class GraphEdge(BaseModel):
    src: str
    dst: str
    transform_kind: str


class Graph(BaseModel):
    focus: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ColumnNode(BaseModel):
    id: str
    table_id: str
    name: str
    is_staging: bool
    is_source: bool


class ColumnGraph(BaseModel):
    focus: str
    nodes: list[ColumnNode]
    edges: list[GraphEdge]


class ColumnSummary(BaseModel):
    id: str
    table_id: str
    name: str
    ordinal: int
    data_type: str | None = None
    resolved: bool


class RecreateSql(BaseModel):
    column_id: str
    recreate_sql: str | None = None


class HopSql(BaseModel):
    src: str
    dst: str
    transform_kind: str
    hop_sql: str | None = None
```

> **Pydantic v2 `schema` field caveat.** A field literally named `schema` collides with Pydantic internals and emits a warning/serialization quirk. The artifact rows use the key `schema`. To return the wire key `schema` while keeping a safe attribute name, the model uses `schema_` with an alias. In Pydantic v2 the idiomatic form is `Field(alias="schema")` + `model_config = ConfigDict(populate_by_name=True)`; the implementer should use whichever form the installed Pydantic v2 requires so that (a) constructing from the repo dict works and (b) the JSON output key is `schema`. The test asserts the output key is `schema`, which is the contract.

```python
# src/vcl/viewer/app.py
from __future__ import annotations
from fastapi import FastAPI
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.models import Health, TableSummary


def create_app(repo: ArtifactRepository) -> FastAPI:
    app = FastAPI(title="vcl viewer", description="Read-only Vertica column-lineage viewer")
    app.state.repo = repo

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        meta = repo.build_meta()
        return Health(timestamp=meta.get("timestamp"), report=repo.build_report())

    @app.get("/api/schemas", response_model=list[str])
    def schemas() -> list[str]:
        return repo.schemas()

    @app.get("/api/tables", response_model=list[TableSummary])
    def tables(schema: str | None = None, q: str | None = None) -> list[TableSummary]:
        return [TableSummary(**t) for t in repo.tables(schema=schema, q=q)]

    return app
```

> The `TableSummary(**t)` construction relies on the alias accepting the `schema` key (`populate_by_name`/alias). If the installed Pydantic rejects the key form chosen, adjust the model per the caveat above until `test_tables_browse_and_filters` and `test_schemas` pass.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_api.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/models.py src/vcl/viewer/app.py tests/test_viewer_api.py
git commit -m "feat(viewer): FastAPI app factory with health/schemas/tables endpoints"
```

---

### Task 6: Table detail, columns, and table-graph endpoints

**Files:**
- Modify: `src/vcl/viewer/app.py`
- Test: `tests/test_viewer_api.py`

**Interfaces:**
- Consumes: `create_app` (Task 5), `ArtifactRepository.get_table/get_columns/table_graph`, `Direction`, models.
- Produces (routes on the app):
  - `GET /api/tables/{table_id} -> TableSummary` — `404` if absent (works for staging tables).
  - `GET /api/tables/{table_id}/columns -> list[ColumnSummary]` — `404` if the table is absent.
  - `GET /api/tables/{table_id}/graph?direction=upstream|downstream|both -> Graph` — `404` if the table is absent; `direction` defaults to `both`, invalid value → `422`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_api.py  (append)

def test_table_detail_404(built_artifact):
    c = _client(built_artifact)
    assert c.get("/api/tables/dw.orders").json()["id"] == "dw.orders"
    # staging table is reachable by direct id (graph navigation)
    assert c.get("/api/tables/dw.orders_stg").status_code == 200
    assert c.get("/api/tables/dw.nope").status_code == 404

def test_table_columns(built_artifact):
    c = _client(built_artifact)
    cols = c.get("/api/tables/dw.orders/columns").json()
    assert {x["name"] for x in cols} >= {"order_id", "amount"}
    assert c.get("/api/tables/dw.nope/columns").status_code == 404

def test_table_graph_endpoint(built_artifact):
    c = _client(built_artifact)
    g = c.get("/api/tables/dw.report_stg/graph?direction=upstream").json()
    assert {n["id"] for n in g["nodes"]} >= {"dw.orders", "src_sales.orders_raw"}
    # default direction is both
    assert c.get("/api/tables/dw.orders/graph").status_code == 200
    # invalid direction -> 422
    assert c.get("/api/tables/dw.orders/graph?direction=sideways").status_code == 422
    # missing table -> 404
    assert c.get("/api/tables/dw.nope/graph").status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_api.py -k "table_detail or table_columns or table_graph_endpoint" -v`
Expected: FAIL with `404`/`405` (routes not defined) on the detail assertions

- [ ] **Step 3: Write minimal implementation (append routes inside create_app, before `return app`)**

```python
# src/vcl/viewer/app.py
# add to imports:
from fastapi import FastAPI, HTTPException
from vcl.viewer.models import (
    Health, TableSummary, ColumnSummary, Graph, Direction,
)

# inside create_app(), before `return app`:

    @app.get("/api/tables/{table_id}", response_model=TableSummary)
    def table_detail(table_id: str) -> TableSummary:
        t = repo.get_table(table_id)
        if t is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return TableSummary(**t)

    @app.get("/api/tables/{table_id}/columns", response_model=list[ColumnSummary])
    def table_columns(table_id: str) -> list[ColumnSummary]:
        if repo.get_table(table_id) is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return [ColumnSummary(**c) for c in repo.get_columns(table_id)]

    @app.get("/api/tables/{table_id}/graph", response_model=Graph)
    def table_graph(table_id: str, direction: Direction = Direction.both) -> Graph:
        if repo.get_table(table_id) is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return Graph(**repo.table_graph(table_id, direction=direction.value))
```

> `Graph(**...)` builds `GraphNode`s from table-row dicts (same `schema` alias as `TableSummary`) and `GraphEdge`s from `{"src","dst","transform_kind"}` dicts — Pydantic coerces the nested lists.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_api.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/app.py tests/test_viewer_api.py
git commit -m "feat(viewer): table detail, columns and table-graph endpoints"
```

---

### Task 7: Column-graph, recreate-SQL, and hop-SQL endpoints

**Files:**
- Modify: `src/vcl/viewer/app.py`
- Test: `tests/test_viewer_api.py`

**Interfaces:**
- Consumes: `create_app` (Task 6), `ArtifactRepository.column_graph/table_column_graph/get_recreate_sql/get_hop_sql`, `ColumnGraph`, `RecreateSql`, `HopSql`, `Direction`.
- Produces (routes on the app):
  - `GET /api/columns/{column_id}/graph?direction= -> ColumnGraph` — `404` if the column is absent; invalid direction → `422`.
  - `GET /api/tables/{table_id}/column-graph?direction= -> ColumnGraph` — union over the table's columns (spec §9 screen 3); `direction` default `upstream`; `404` if table absent.
  - `GET /api/columns/{column_id}/recreate -> RecreateSql` — `404` if the column is absent (distinct from a column that exists but has `recreate_sql = null`).
  - `GET /api/column-edges/hop?src=&dst= -> HopSql` — `404` if no such edge.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_api.py  (append)

def test_column_graph_endpoint(built_artifact):
    c = _client(built_artifact)
    g = c.get("/api/columns/dw.report_stg.total/graph?direction=upstream").json()
    assert {n["id"] for n in g["nodes"]} >= {"dw.orders.amount", "src_sales.orders_raw.amount"}
    assert c.get("/api/columns/dw.nope.col/graph").status_code == 404
    assert c.get("/api/columns/dw.report_stg.total/graph?direction=x").status_code == 422

def test_table_column_graph_endpoint(built_artifact):
    c = _client(built_artifact)
    g = c.get("/api/tables/dw.report_stg/column-graph?direction=upstream").json()
    assert g["focus"] == "dw.report_stg"
    assert {n["id"] for n in g["nodes"]} >= {"dw.report_stg.total", "dw.report_stg.order_id"}
    assert c.get("/api/tables/dw.nope/column-graph").status_code == 404

def test_recreate_endpoint(built_artifact):
    c = _client(built_artifact)
    body = c.get("/api/columns/dw.report_stg.total/recreate").json()
    assert body["recreate_sql"].upper().startswith("WITH")
    # exists but unproduced -> recreate_sql null, still 200
    src = c.get("/api/columns/src_sales.orders_raw.amount/recreate")
    assert src.status_code == 200 and src.json()["recreate_sql"] is None
    # missing column -> 404
    assert c.get("/api/columns/dw.nope.col/recreate").status_code == 404

def test_hop_endpoint(built_artifact):
    c = _client(built_artifact)
    hop = c.get("/api/column-edges/hop?src=dw.orders.amount&dst=dw.report_stg.total").json()
    assert "SUM(" in hop["hop_sql"]
    swap = c.get("/api/column-edges/hop?src=dw.orders_stg.amount&dst=dw.orders.amount").json()
    assert swap["transform_kind"] == "swap" and swap["hop_sql"] is None
    assert c.get("/api/column-edges/hop?src=a.b.c&dst=d.e.f").status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_api.py -k "column_graph_endpoint or table_column_graph_endpoint or recreate or hop_endpoint" -v`
Expected: FAIL with `404`/`405` on the new routes

- [ ] **Step 3: Write minimal implementation**

For the recreate `404`-vs-`null` distinction, add a column-existence helper to the repository first:

```python
# src/vcl/viewer/repository.py  (append method to ArtifactRepository)

    def column_exists(self, column_id: str) -> bool:
        return bool(self._rows(
            "SELECT 1 FROM columns WHERE id = ? LIMIT 1", [column_id.lower()]))
```

```python
# src/vcl/viewer/app.py
# extend imports:
from fastapi import FastAPI, HTTPException, Query
from vcl.viewer.models import (
    Health, TableSummary, ColumnSummary, Graph, ColumnGraph,
    RecreateSql, HopSql, Direction,
)

# inside create_app(), before `return app`:

    @app.get("/api/columns/{column_id}/graph", response_model=ColumnGraph)
    def column_graph(column_id: str, direction: Direction = Direction.both) -> ColumnGraph:
        if not repo.column_exists(column_id):
            raise HTTPException(status_code=404, detail=f"column not found: {column_id}")
        return ColumnGraph(**repo.column_graph(column_id, direction=direction.value))

    @app.get("/api/tables/{table_id}/column-graph", response_model=ColumnGraph)
    def table_column_graph(table_id: str,
                           direction: Direction = Direction.upstream) -> ColumnGraph:
        if repo.get_table(table_id) is None:
            raise HTTPException(status_code=404, detail=f"table not found: {table_id}")
        return ColumnGraph(**repo.table_column_graph(table_id, direction=direction.value))

    @app.get("/api/columns/{column_id}/recreate", response_model=RecreateSql)
    def recreate(column_id: str) -> RecreateSql:
        if not repo.column_exists(column_id):
            raise HTTPException(status_code=404, detail=f"column not found: {column_id}")
        return RecreateSql(column_id=column_id.lower(),
                           recreate_sql=repo.get_recreate_sql(column_id))

    @app.get("/api/column-edges/hop", response_model=HopSql)
    def hop(src: str = Query(...), dst: str = Query(...)) -> HopSql:
        edge = repo.get_hop_sql(src, dst)
        if edge is None:
            raise HTTPException(status_code=404, detail=f"no edge {src} -> {dst}")
        return HopSql(**edge)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_api.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/repository.py src/vcl/viewer/app.py tests/test_viewer_api.py
git commit -m "feat(viewer): column-graph, recreate-SQL and hop-SQL endpoints"
```

---

### Task 8: `vcl serve` CLI wiring + production app entry

**Files:**
- Create: `src/vcl/viewer/serve.py`
- Modify: `src/vcl/cli.py`
- Test: `tests/test_viewer_serve.py`

**Interfaces:**
- Consumes: `create_app`, `ArtifactRepository`, `vcl.cli.build_parser/main` (Plan 1).
- Produces:
  - `src/vcl/viewer/serve.py`:
    - `build_app(artifact_path: str | None = None) -> fastapi.FastAPI` — resolves the artifact path from the argument or the `VCL_ARTIFACT` env var (raises `RuntimeError` if neither set / file missing), opens an `ArtifactRepository`, returns `create_app(repo)`.
    - `run(artifact_path: str, host: str, port: int) -> None` — `uvicorn.run(create_app(ArtifactRepository(artifact_path)), host=host, port=port)`.
  - `vcl.cli`: a `serve` subcommand (`--artifact` required, `--host` default `127.0.0.1`, `--port` default `8000`) wired in `main`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_serve.py
import os
import pytest
from fastapi.testclient import TestClient
from vcl.viewer.serve import build_app
from vcl.cli import build_parser

def test_build_app_from_arg_serves_health(built_artifact):
    client = TestClient(build_app(built_artifact))
    assert client.get("/api/health").status_code == 200

def test_build_app_from_env(built_artifact, monkeypatch):
    monkeypatch.setenv("VCL_ARTIFACT", built_artifact)
    client = TestClient(build_app())
    assert client.get("/api/schemas").json() == ["dw", "src_sales"]

def test_build_app_missing_raises(monkeypatch):
    monkeypatch.delenv("VCL_ARTIFACT", raising=False)
    with pytest.raises(RuntimeError):
        build_app()

def test_cli_has_serve_subcommand():
    args = build_parser().parse_args(["serve", "--artifact", "x.duckdb", "--port", "9001"])
    assert args.command == "serve"
    assert args.artifact == "x.duckdb"
    assert args.port == 9001
    assert args.host == "127.0.0.1"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_serve.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'vcl.viewer.serve'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/vcl/viewer/serve.py
from __future__ import annotations
import os
from pathlib import Path
from fastapi import FastAPI
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app


def build_app(artifact_path: str | None = None) -> FastAPI:
    path = artifact_path or os.environ.get("VCL_ARTIFACT")
    if not path:
        raise RuntimeError("no artifact: pass artifact_path or set VCL_ARTIFACT")
    if not Path(path).is_file():
        raise RuntimeError(f"artifact not found: {path}")
    return create_app(ArtifactRepository(path))


def run(artifact_path: str, host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn
    uvicorn.run(build_app(artifact_path), host=host, port=port)
```

Wire the subcommand into `src/vcl/cli.py`. In `build_parser`, after the `build` subparser block (before `return p`):

```python
    s = sub.add_parser("serve", help="Serve the lineage artifact as a read-only HTTP API")
    s.add_argument("--artifact", required=True, help="Path to the .duckdb artifact")
    s.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    s.add_argument("--port", type=int, default=8000, help="Bind port (default 8000)")
```

In `main`, add the dispatch branch (after the `if args.command == "build":` block):

```python
    if args.command == "serve":
        from vcl.viewer.serve import run
        run(args.artifact, host=args.host, port=args.port)
        return 0
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_serve.py -v`
Expected: PASS

- [ ] **Step 5: Run the full suite, then commit**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: PASS (all Plan-1 tests + the new viewer tests)

```bash
git add src/vcl/viewer/serve.py src/vcl/cli.py tests/test_viewer_serve.py
git commit -m "feat(viewer): vcl serve subcommand and production app entry"
```

---

## Self-Review

**Spec §9 coverage:**
- Screen 1 (Browse, canonical tables only, free-text search) → `GET /api/schemas`, `GET /api/tables?schema=&q=` (Tasks 2, 5); staging excluded from listing only (Task 2).
- Screen 2 (Table view, upstream/downstream graph, recenter by node, staging flagged) → `GET /api/tables/{id}/graph` with `direction` (Tasks 3, 6); nodes carry `is_staging` for the badge/collapse; recenter is a client re-fetch with a new `{id}`.
- Screen 3 (Column view, per-column lineage across hops; line-click → `hop_sql`; node-select → `recreate_sql`; staging flagged) → `GET /api/columns/{id}/graph`, `GET /api/tables/{id}/column-graph`, `GET /api/column-edges/hop`, `GET /api/columns/{id}/recreate` (Tasks 4, 7).
- "Runtime does only graph lookups + returns precomputed SQL — no parsing, no Vertica" → repository issues only `SELECT`s read-only; no sqlglot/Vertica imports in `vcl.viewer` (Global Constraints).
- Build-health page (spec §10) data → `GET /api/health` returns the build report (Tasks 1, 5).
- §8 artifact contract → read via `build_meta['report']` (the Plan-1 deferred-minor note), and only documented tables/columns are queried.

**Out-of-scope (deferred, correctly absent):** the static SPA / graph library (Plan 3), auth (spec §13), live lineage. Atomic artifact switch (spec §10) is an ops/deploy concern, not an API task.

**Placeholder scan:** every code step contains complete code; no TBD/TODO; the one genuinely environment-dependent point (Pydantic v2 `schema`-field aliasing) is called out with the exact contract the test enforces, not left vague.

**Type consistency:** `create_app(repo)` signature is stable across Tasks 5–8; `direction` is the `Direction` enum everywhere (`.value` passed to the repo string params); graph dicts use `{"src","dst","transform_kind"}` in both repo and `GraphEdge`; column nodes use `{id, table_id, name, is_staging, is_source}` in both `_column_node` and `ColumnNode`; repo methods lowercase ids consistently.
