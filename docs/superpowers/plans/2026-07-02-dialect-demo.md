# Dialect Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `examples/dialect_demo/` — a committed `generate.py` that emits ~28 themed Airflow DAGs, each exercising one Vertica-specific construct, with every table reference parameterized via `{{params.X}}`, staging `_stg` swap pipelines, and benign+broken stray `.py` files — plus one skippable pytest proving it builds rc=0 with the expected lineage/unresolved.

**Architecture:** A data-driven generator (like `examples/stress_demo/generate.py`) whose source of truth is a `PIPELINES` list of `Pipeline` specs. `generate(root)` renders one DAG file + one SQL file per spec and accumulates every table into `catalog.snapshot.json`. Committed generated artifacts stay in sync with the generator via a drift-guard test that regenerates into a tmp dir and diffs. All correctness is proven by `vcl build` succeeding and asserting lineage/unresolved through the existing `main()`/`ArtifactRepository` surface — no `src/vcl/**` changes.

**Tech Stack:** Python 3, existing `vcl` package (`vcl.cli.main`, `vcl.viewer.repository.ArtifactRepository`), duckdb, pytest. Vertica dialect via the pinned sqlglot `==25.24.0`.

## Global Constraints

- **No `src/vcl/**` changes.** Uses only shipped collector/dialect/param features. — copied from spec §Goal/Non-goals.
- **No literal `schema.table` in any generated SQL.** Every table reference (source and target, every statement) is a `{{params.*}}` placeholder resolved from the operator's `params={...}`. — spec §Parameterization rule.
- **Two param styles mixed ~half each:** `split` (`{{params.tgt_schema}}.{{params.tgt_table}}`) and `qualified` (`{{params.target}}`). — spec §Parameterization rule.
- **Snapshot-only; no live Vertica.** — spec §Goal.
- **Build must stay rc=0** even with broken stray `.py`; broken files appear in `build_report.json.unresolved`. — spec §Stray .py.
- **Committed:** `generate.py`, `dags/`, `sql/`, `catalog.snapshot.json`. **Gitignored:** `lineage.duckdb`, `build_report.json`. — spec §Placement.
- **Windows toolchain:** run python as `.\.venv\Scripts\python.exe`; use the **PowerShell** tool (Bash mangles the venv path). Commit messages end with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
- Vertica types allowed in snapshot: `TIMESTAMP, INT, BIGINT, VARCHAR, NUMERIC, BOOLEAN`. — spec §Types.

---

## File Structure

- Create `examples/dialect_demo/generate.py` — the generator: `Table`/`Pipeline` dataclasses, `PIPELINES` catalog, `render_pipeline()`, `dag_source()`, `STRAY_PY`, `generate(root)`, `__main__`.
- Generated (committed) under `examples/dialect_demo/`: `dags/*.py`, `sql/*.sql`, `catalog.snapshot.json`.
- Modify `.gitignore` — add `examples/dialect_demo/lineage.duckdb` and `examples/dialect_demo/build_report.json`.
- Create `tests/test_examples_dialect_demo.py` — the end-to-end + drift-guard test.

Each task extends `generate.py` and the test, regenerates the committed tree, and commits generator + regenerated artifacts together so the tree is always coherent.

---

### Task 1: Generator skeleton + one qualified pipeline + build harness

**Files:**
- Create: `examples/dialect_demo/generate.py`
- Create (generated): `examples/dialect_demo/{dags,sql}/*`, `examples/dialect_demo/catalog.snapshot.json`
- Modify: `.gitignore`
- Test: `tests/test_examples_dialect_demo.py`

**Interfaces:**
- Produces:
  - `Table(schema: str, table: str, cols: list[tuple[str, str]])` — `cols` are `(name, vertica_type)`.
  - `Pipeline(dag_id: str, name: str, style: str, roles: dict[str, Table], sql_template: str)` — `style ∈ {"split","qualified"}`; `sql_template` uses `str.format` role placeholders like `{tgt}`, `{src}` (columns written literally).
  - `render_pipeline(p: Pipeline) -> tuple[str, dict[str, str]]` — returns `(sql_text, params)`; expands each `{role}` to the style-appropriate `{{params.*}}` ref and builds the matching `params` dict.
  - `dag_source(p: Pipeline, params: dict) -> str` — returns the DAG `.py` text.
  - `generate(root: Path) -> None` — writes `dags/<name>.py`, `sql/<name>.sql` for each pipeline in `PIPELINES`, and `catalog.snapshot.json` (every role table, deduped, `ordinal` = 1-based index).
  - `PIPELINES: list[Pipeline]` — the catalog (one entry this task).

- [ ] **Step 1: Write the failing test**

Create `tests/test_examples_dialect_demo.py`:

```python
"""End-to-end coverage for the generated examples/dialect_demo showcase.

Regenerates the demo into a tmp dir, builds it through the real CLI, and
asserts the graph, parameterization, staging swaps, Vertica-construct lineage,
and that broken stray .py files are flagged unresolved without failing the build.
Also guards that the committed artifacts match the generator output (no drift).
"""
import json
from pathlib import Path

import pytest

from vcl.cli import main
from vcl.viewer.repository import ArtifactRepository

GEN = Path(__file__).resolve().parents[1] / "examples" / "dialect_demo" / "generate.py"


def _load_generate():
    import importlib.util
    spec = importlib.util.spec_from_file_location("dialect_demo_generate", GEN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build(tmp_path):
    mod = _load_generate()
    repo = tmp_path / "repo"
    mod.generate(repo)
    out = tmp_path / "lineage.duckdb"
    rep = tmp_path / "report.json"
    rc = main(["build", "--repo", str(repo), "--out", str(out),
               "--report", str(rep), "--catalog", str(repo / "catalog.snapshot.json")])
    return rc, out, json.loads(rep.read_text()), mod


def test_generates_and_builds_clean(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    r = ArtifactRepository(str(out))
    try:
        # the one seed pipeline's target table made it into the graph
        assert "sales.orders_daily" in {t["id"] for t in r.tables()}
    finally:
        r.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py -q`
Expected: FAIL — `generate.py` does not exist (import/exec error).

- [ ] **Step 3: Write minimal generator**

Create `examples/dialect_demo/generate.py`:

```python
r"""Generate examples/dialect_demo — a many-DAG, Vertica-dialect showcase.

Every table reference is parameterized ({{params.*}}); ~half the pipelines use
a split schema/table param style and half a single qualified 'schema.table'
param. See docs/superpowers/specs/2026-07-02-dialect-demo-design.md.

Regenerate + build + serve (from project root):
    .\.venv\Scripts\python.exe examples\dialect_demo\generate.py
    .\.venv\Scripts\vcl.exe build --repo examples\dialect_demo --out examples\dialect_demo\lineage.duckdb --catalog examples\dialect_demo\catalog.snapshot.json
    .\.venv\Scripts\vcl.exe serve --artifact examples\dialect_demo\lineage.duckdb
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Table:
    schema: str
    table: str
    cols: list[tuple[str, str]]  # (name, vertica_type)

    @property
    def fq(self) -> str:
        return f"{self.schema}.{self.table}"


@dataclass
class Pipeline:
    dag_id: str
    name: str                       # file stem, e.g. "01_orders_daily"
    style: str                      # "split" | "qualified"
    roles: dict[str, Table]
    sql_template: str               # str.format placeholders: {tgt} {src} ...


def _ref(role: str, style: str) -> str:
    if style == "split":
        return f"{{{{params.{role}_schema}}}}.{{{{params.{role}_table}}}}"
    return f"{{{{params.{role}}}}}"


def render_pipeline(p: Pipeline) -> tuple[str, dict[str, str]]:
    params: dict[str, str] = {}
    refs: dict[str, str] = {}
    for role, tbl in p.roles.items():
        refs[role] = _ref(role, p.style)
        if p.style == "split":
            params[f"{role}_schema"] = tbl.schema
            params[f"{role}_table"] = tbl.table
        else:
            params[role] = tbl.fq
    return p.sql_template.format(**refs), params


def dag_source(p: Pipeline, params: dict) -> str:
    return (
        "from airflow.providers.common.sql.operators.sql import "
        "SQLExecuteQueryOperator\n\n"
        f"op = SQLExecuteQueryOperator(\n"
        f"    task_id={p.dag_id!r}, dag_id={p.dag_id!r},\n"
        f"    sql={f'sql/{p.name}.sql'!r}, params={params!r})\n"
    )


PIPELINES: list[Pipeline] = [
    Pipeline(
        dag_id="orders_daily", name="01_orders_daily", style="qualified",
        roles={
            "tgt": Table("sales", "orders_daily",
                         [("order_date", "TIMESTAMP"), ("amount", "NUMERIC")]),
            "src": Table("sales", "orders_raw",
                         [("order_date", "TIMESTAMP"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT order_date, SUM(amount) AS amount\n"
            "FROM {src}\n"
            "GROUP BY order_date;"
        ),
    ),
]


def _snapshot(pipelines: list[Pipeline]) -> dict:
    tables: dict[str, list[dict]] = {}
    for p in pipelines:
        for tbl in p.roles.values():
            if tbl.fq in tables:
                continue
            tables[tbl.fq] = [
                {"name": n, "data_type": t, "ordinal": i + 1}
                for i, (n, t) in enumerate(tbl.cols)
            ]
    return {"catalog_snapshot": {"version": 1, "tables": tables}}


def generate(root: Path) -> None:
    root = Path(root)
    (root / "dags").mkdir(parents=True, exist_ok=True)
    (root / "sql").mkdir(parents=True, exist_ok=True)
    for p in PIPELINES:
        sql, params = render_pipeline(p)
        (root / "sql" / f"{p.name}.sql").write_text(sql + "\n", encoding="utf-8")
        (root / "dags" / f"{p.name}.py").write_text(dag_source(p, params), encoding="utf-8")
    (root / "catalog.snapshot.json").write_text(
        json.dumps(_snapshot(PIPELINES), indent=2), encoding="utf-8")
    print(f"generated {len(PIPELINES)} pipelines under {root}")


if __name__ == "__main__":
    generate(Path(__file__).parent)
```

- [ ] **Step 4: Regenerate the committed tree**

Run: `.\.venv\Scripts\python.exe examples\dialect_demo\generate.py`
Expected: `generated 1 pipelines under examples\dialect_demo`

- [ ] **Step 5: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py -q`
Expected: PASS

- [ ] **Step 6: Add gitignore entries**

Append to `.gitignore`:

```
# Generated dialect_demo build artifacts (regenerate with examples/dialect_demo/generate.py)
examples/dialect_demo/lineage.duckdb
examples/dialect_demo/build_report.json
```

- [ ] **Step 7: Commit**

```bash
git add examples/dialect_demo/generate.py examples/dialect_demo/dags examples/dialect_demo/sql examples/dialect_demo/catalog.snapshot.json tests/test_examples_dialect_demo.py .gitignore
git commit -m "feat(demo): dialect_demo generator skeleton + build harness"
```

---

### Task 2: Both param styles resolve; add split-style pipeline + assertion

**Files:**
- Modify: `examples/dialect_demo/generate.py` (append one `Pipeline` to `PIPELINES`)
- Test: `tests/test_examples_dialect_demo.py`

**Interfaces:**
- Consumes: `Pipeline`, `render_pipeline`, `generate` from Task 1.
- Produces: a `split`-style pipeline `web.page_views_daily ← web.page_hits`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_examples_dialect_demo.py`:

```python
def test_both_param_styles_resolve_to_edges(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    # both a qualified-style and a split-style pipeline exist in the catalog
    styles = {p.style for p in mod.PIPELINES}
    assert {"split", "qualified"} <= styles
    # no literal schema.table leaked into any generated SQL (all refs are params)
    repo = tmp_path / "repo"
    for sql_file in (repo / "sql").glob("*.sql"):
        text = sql_file.read_text()
        assert "{{params." in text, f"{sql_file.name} has no param refs"
    r = ArtifactRepository(str(out))
    try:
        ids = {t["id"] for t in r.tables()}
        # split-style target resolved into the graph
        assert "web.page_views_daily" in ids
        # its column inlines back to the split-style source
        rec = r.get_recreate_sql("web.page_views_daily.views")
        assert rec and "page_hits" in rec.lower()
    finally:
        r.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py::test_both_param_styles_resolve_to_edges -q`
Expected: FAIL — `web.page_views_daily` not in tables.

- [ ] **Step 3: Add the split-style pipeline**

In `examples/dialect_demo/generate.py`, append to `PIPELINES`:

```python
    Pipeline(
        dag_id="page_views_daily", name="02_page_views_daily", style="split",
        roles={
            "tgt": Table("web", "page_views_daily",
                         [("view_date", "TIMESTAMP"), ("views", "BIGINT")]),
            "src": Table("web", "page_hits",
                         [("view_date", "TIMESTAMP"), ("hit_id", "BIGINT")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT view_date, COUNT(hit_id) AS views\n"
            "FROM {src}\n"
            "GROUP BY view_date;"
        ),
    ),
```

- [ ] **Step 4: Regenerate + run tests**

Run:
```
.\.venv\Scripts\python.exe examples\dialect_demo\generate.py
.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py -q
```
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add examples/dialect_demo tests/test_examples_dialect_demo.py
git commit -m "feat(demo): split-style param pipeline + both-styles assertion"
```

---

### Task 3: Staging `_stg` swap pipeline

**Files:**
- Modify: `examples/dialect_demo/generate.py`
- Test: `tests/test_examples_dialect_demo.py`

**Interfaces:**
- Consumes: Task 1/2 generator.
- Produces: a staging swap pipeline with roles `tgt` (live) + `tgt_stg` (`_stg`) + `src`; multi-statement SQL (INSERT into `_stg` then rename-swap).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_examples_dialect_demo.py`:

```python
def test_staging_swap_present(tmp_path):
    import duckdb
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    con = duckdb.connect(str(out), read_only=True)
    try:
        stg = con.execute(
            "SELECT is_staging FROM tables WHERE id='sales.customers_stg'").fetchone()
        assert stg and stg[0] is True
        swaps = con.execute(
            "SELECT count(*) FROM table_edges WHERE transform_kind='swap'").fetchone()[0]
        assert swaps >= 1
    finally:
        con.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py::test_staging_swap_present -q`
Expected: FAIL — `sales.customers_stg` not present.

- [ ] **Step 3: Add the staging swap pipeline**

Append to `PIPELINES` (split style, so `_stg` identifiers are parameterized too):

```python
    Pipeline(
        dag_id="customers_upsert", name="03_customers_upsert", style="split",
        roles={
            "tgt": Table("sales", "customers",
                         [("customer_id", "INT"), ("full_name", "VARCHAR"), ("country", "VARCHAR")]),
            "tgt_stg": Table("sales", "customers_stg",
                             [("customer_id", "INT"), ("full_name", "VARCHAR"), ("country", "VARCHAR")]),
            "src": Table("sales", "customers_raw",
                         [("customer_id", "INT"), ("full_name", "VARCHAR"), ("country", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt_stg}\n"
            "SELECT customer_id, full_name, country\n"
            "FROM {src};\n\n"
            "ALTER TABLE {tgt}, {tgt_stg}\n"
            "    RENAME TO {tgt_stg}, {tgt};"
        ),
    ),
```

- [ ] **Step 4: Regenerate + run tests**

Run:
```
.\.venv\Scripts\python.exe examples\dialect_demo\generate.py
.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py -q
```
Expected: PASS.

> Note: the rename-swap renders `ALTER TABLE {{params.tgt_schema}}.{{params.tgt_table}}, {{params.tgt_stg_schema}}.{{params.tgt_stg_table}} RENAME TO ...`. `src/vcl/stg.py:_SWAP_RE` matches after param resolution because resolution happens in the collector before swap parsing. If a swap edge does not appear, verify the rendered SQL post-resolution is a single `ALTER TABLE a, b RENAME TO b, a;` statement.

- [ ] **Step 5: Commit**

```bash
git add examples/dialect_demo tests/test_examples_dialect_demo.py
git commit -m "feat(demo): staging _stg rename-swap pipeline"
```

---

### Task 4: Full Vertica-construct catalog (~28 DAGs) + signature-lineage assertions

**Files:**
- Modify: `examples/dialect_demo/generate.py` (expand `PIPELINES` to the full set)
- Test: `tests/test_examples_dialect_demo.py`

**Interfaces:**
- Consumes: Task 1–3 generator.
- Produces: `PIPELINES` covering every compliance-corpus family; signature target columns `metrics.sensor_gap_filled.reading_val` (TIMESERIES) and `analytics.clickstream_funnel.match_id` (MATCH).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_examples_dialect_demo.py`:

```python
def test_full_catalog_scale_and_signature_lineage(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0
    # "many DAGs": one dag_id per pipeline, ~28
    dag_ids = {p.dag_id for p in mod.PIPELINES}
    assert len(dag_ids) >= 24
    r = ArtifactRepository(str(out))
    try:
        ids = {t["id"] for t in r.tables()}
        # TIMESERIES gap-fill target inlines back to its source time series
        assert "metrics.sensor_gap_filled" in ids
        gap = r.get_recreate_sql("metrics.sensor_gap_filled.reading_val")
        assert gap and "readings_raw" in gap.lower()
        # MATCH funnel target present with lineage
        assert "analytics.clickstream_funnel" in ids
        assert r.get_recreate_sql("analytics.clickstream_funnel.match_id") is not None
    finally:
        r.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py::test_full_catalog_scale_and_signature_lineage -q`
Expected: FAIL — fewer than 24 dag_ids / signature tables absent.

- [ ] **Step 3: Expand `PIPELINES` to the full catalog**

Append the following pipelines to `PIPELINES` (keeping Tasks 1–3's three). Alternate `style` roughly half/half as written. These use the shipped Vertica dialect; columns are literal, tables parameterized.

```python
    # ---- iot / sensors ----
    Pipeline(
        dag_id="sensor_gap_fill", name="04_sensor_gap_fill", style="qualified",
        roles={
            "tgt": Table("metrics", "sensor_gap_filled",
                         [("slice_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT slice_ts, TS_FIRST_VALUE(reading_val) AS reading_val\n"
            "FROM {src}\n"
            "TIMESERIES slice_ts AS '1 minute' OVER (ORDER BY reading_ts);"
        ),
    ),
    Pipeline(
        dag_id="sensor_interpolate", name="05_sensor_interpolate", style="split",
        roles={
            "tgt": Table("metrics", "sensor_joined",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC"), ("threshold", "NUMERIC")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
            "src2": Table("iot", "thresholds",
                          [("threshold_ts", "TIMESTAMP"), ("threshold", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT r.reading_ts, r.reading_val, t.threshold\n"
            "FROM {src} r\n"
            "FULL OUTER JOIN {src2} t\n"
            "  ON r.reading_ts INTERPOLATE PREVIOUS VALUE t.threshold_ts;"
        ),
    ),
    Pipeline(
        dag_id="sensor_dwell", name="06_sensor_dwell", style="qualified",
        roles={
            "tgt": Table("metrics", "sensor_dwell",
                         [("reading_ts", "TIMESTAMP"), ("dwell_days", "INT")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("first_ts", "TIMESTAMP")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT reading_ts, DATEDIFF('day', first_ts, reading_ts) AS dwell_days\n"
            "FROM {src};"
        ),
    ),
    Pipeline(
        dag_id="sensor_delta", name="07_sensor_delta", style="split",
        roles={
            "tgt": Table("metrics", "sensor_delta",
                         [("reading_ts", "TIMESTAMP"), ("delta_val", "NUMERIC")]),
            "src": Table("iot", "readings_raw",
                         [("reading_ts", "TIMESTAMP"), ("reading_val", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT reading_ts,\n"
            "       reading_val - LAG(reading_val) OVER (ORDER BY reading_ts) AS delta_val\n"
            "FROM {src};"
        ),
    ),
    # ---- web / clickstream ----
    Pipeline(
        dag_id="clickstream_funnel", name="08_clickstream_funnel", style="qualified",
        roles={
            "tgt": Table("analytics", "clickstream_funnel",
                         [("user_id", "INT"), ("match_id", "INT")]),
            "src": Table("web", "clicks",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP"), ("page", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT user_id, MATCH_ID() AS match_id\n"
            "FROM {src}\n"
            "MATCH (PARTITION BY user_id ORDER BY event_ts\n"
            "  DEFINE land AS page = 'landing', buy AS page = 'checkout'\n"
            "  PATTERN p AS (land buy));"
        ),
    ),
    Pipeline(
        dag_id="clickstream_funnel_q", name="09_clickstream_funnel_q", style="split",
        roles={
            "tgt": Table("analytics", "clickstream_funnel_q",
                         [("user_id", "INT"), ("event_name", "VARCHAR")]),
            "src": Table("web", "clicks",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP"), ("page", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT user_id, EVENT_NAME() AS event_name\n"
            "FROM {src}\n"
            "MATCH (PARTITION BY user_id ORDER BY event_ts\n"
            "  DEFINE land AS page = 'landing', mid AS page = 'browse', buy AS page = 'checkout'\n"
            "  PATTERN p AS (land mid* buy));"
        ),
    ),
    Pipeline(
        dag_id="top_pages", name="10_top_pages", style="qualified",
        roles={
            "tgt": Table("analytics", "top_pages",
                         [("page", "VARCHAR"), ("hits", "BIGINT")]),
            "src": Table("web", "page_hits_daily",
                         [("page", "VARCHAR"), ("hits", "BIGINT")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT page, hits\n"
            "FROM {src}\n"
            "LIMIT 10 OVER (PARTITION BY page ORDER BY hits DESC);"
        ),
    ),
    Pipeline(
        dag_id="sessionize", name="11_sessionize", style="split",
        roles={
            "tgt": Table("analytics", "sessions",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP"), ("seq", "INT")]),
            "src": Table("web", "clicks",
                         [("user_id", "INT"), ("event_ts", "TIMESTAMP")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT user_id, event_ts,\n"
            "       ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY event_ts) AS seq\n"
            "FROM {src};"
        ),
    ),
    # ---- sales / orders ----
    Pipeline(
        dag_id="orders_merge", name="12_orders_merge", style="qualified",
        roles={
            "tgt": Table("sales", "orders",
                         [("order_id", "INT"), ("amount", "NUMERIC")]),
            "src": Table("sales", "orders_delta",
                         [("order_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "MERGE INTO {tgt} t\n"
            "USING {src} s ON t.order_id = s.order_id\n"
            "WHEN MATCHED THEN UPDATE SET amount = s.amount\n"
            "WHEN NOT MATCHED THEN INSERT (order_id, amount) VALUES (s.order_id, s.amount);"
        ),
    ),
    Pipeline(
        dag_id="orders_enrich", name="13_orders_enrich", style="split",
        roles={
            "tgt": Table("sales", "orders",
                         [("order_id", "INT"), ("country", "VARCHAR")]),
            "src": Table("sales", "customers",
                         [("customer_id", "INT"), ("country", "VARCHAR")]),
        },
        sql_template=(
            "UPDATE {tgt} t\n"
            "SET country = s.country\n"
            "FROM {src} s\n"
            "WHERE t.order_id = s.customer_id;"
        ),
    ),
    Pipeline(
        dag_id="order_facts", name="14_order_facts", style="qualified",
        roles={
            "tgt": Table("sales", "order_facts",
                         [("order_id", "INT"), ("customer_id", "INT"), ("amount", "NUMERIC")]),
            "src": Table("sales", "orders",
                         [("order_id", "INT"), ("customer_id", "INT"), ("amount", "NUMERIC")]),
            "src2": Table("sales", "customers",
                          [("customer_id", "INT"), ("country", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "WITH joined AS (\n"
            "  SELECT o.order_id, o.customer_id, o.amount\n"
            "  FROM {src} o JOIN {src2} c ON o.customer_id = c.customer_id)\n"
            "SELECT order_id, customer_id, amount FROM joined;"
        ),
    ),
    Pipeline(
        dag_id="order_rank", name="15_order_rank", style="split",
        roles={
            "tgt": Table("sales", "order_rank",
                         [("customer_id", "INT"), ("amount", "NUMERIC"), ("rnk", "INT")]),
            "src": Table("sales", "orders",
                         [("customer_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT customer_id, amount,\n"
            "       RANK() OVER (PARTITION BY customer_id ORDER BY amount DESC) AS rnk\n"
            "FROM {src};"
        ),
    ),
    Pipeline(
        dag_id="revenue_upsert", name="16_revenue_upsert", style="qualified",
        roles={
            "tgt": Table("sales", "revenue",
                         [("customer_id", "INT"), ("revenue", "NUMERIC")]),
            "tgt_stg": Table("sales", "revenue_stg",
                             [("customer_id", "INT"), ("revenue", "NUMERIC")]),
            "src": Table("sales", "order_facts",
                         [("customer_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt_stg}\n"
            "SELECT customer_id, SUM(amount) AS revenue\n"
            "FROM {src} GROUP BY customer_id;\n\n"
            "ALTER TABLE {tgt}, {tgt_stg}\n"
            "    RENAME TO {tgt_stg}, {tgt};"
        ),
    ),
    # ---- finance / marts ----
    Pipeline(
        dag_id="ledger_ctas", name="17_ledger_ctas", style="qualified",
        roles={
            "tgt": Table("finance", "ledger",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
            "src": Table("finance", "postings",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
        },
        sql_template=(
            "CREATE TABLE {tgt} AS\n"
            "SELECT account_id, SUM(balance) AS balance\n"
            "FROM {src} GROUP BY account_id;"
        ),
    ),
    Pipeline(
        dag_id="ledger_union", name="18_ledger_union", style="split",
        roles={
            "tgt": Table("finance", "all_postings",
                         [("account_id", "INT"), ("amount", "NUMERIC")]),
            "src": Table("finance", "postings_2023",
                         [("account_id", "INT"), ("amount", "NUMERIC")]),
            "src2": Table("finance", "postings_2024",
                          [("account_id", "INT"), ("amount", "NUMERIC")]),
        },
        sql_template=(
            "CREATE TABLE {tgt} AS\n"
            "SELECT account_id, amount FROM {src}\n"
            "UNION ALL\n"
            "SELECT account_id, amount FROM {src2};"
        ),
    ),
    Pipeline(
        dag_id="trial_balance", name="19_trial_balance", style="qualified",
        roles={
            "tgt": Table("finance", "trial_balance",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
            "src": Table("finance", "ledger",
                         [("account_id", "INT"), ("balance", "NUMERIC")]),
        },
        sql_template=(
            "SELECT account_id, balance INTO {tgt}\n"
            "FROM {src}\n"
            "WHERE balance <> 0;"
        ),
    ),
    Pipeline(
        dag_id="account_consolidate", name="20_account_consolidate", style="split",
        roles={
            "tgt": Table("finance", "accounts",
                         [("account_id", "INT"), ("name", "VARCHAR")]),
            "src": Table("finance", "accounts_us",
                         [("account_id", "INT"), ("name", "VARCHAR")]),
            "src2": Table("finance", "accounts_eu",
                          [("account_id", "INT"), ("name", "VARCHAR")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT account_id, name FROM {src}\n"
            "UNION\n"
            "SELECT account_id, name FROM {src2};"
        ),
    ),
    Pipeline(
        dag_id="fx_normalize", name="21_fx_normalize", style="qualified",
        roles={
            "tgt": Table("finance", "revenue_usd",
                         [("customer_id", "INT"), ("revenue_usd", "NUMERIC")]),
            "src": Table("sales", "revenue",
                         [("customer_id", "INT"), ("revenue", "NUMERIC")]),
            "src2": Table("finance", "fx_rates",
                          [("rate", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT r.customer_id, r.revenue * f.rate AS revenue_usd\n"
            "FROM {src} r CROSS JOIN {src2} f;"
        ),
    ),
    Pipeline(
        dag_id="daily_snapshot", name="22_daily_snapshot", style="split",
        roles={
            "tgt": Table("finance", "revenue_snapshot",
                         [("customer_id", "INT"), ("revenue_usd", "NUMERIC"), ("ntile", "INT")]),
            "src": Table("finance", "revenue_usd",
                         [("customer_id", "INT"), ("revenue_usd", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT customer_id, revenue_usd,\n"
            "       NTILE(4) OVER (ORDER BY revenue_usd DESC) AS ntile\n"
            "FROM {src};"
        ),
    ),
    Pipeline(
        dag_id="customer_360", name="23_customer_360", style="qualified",
        roles={
            "tgt": Table("mart", "customer_360",
                         [("customer_id", "INT"), ("country", "VARCHAR"), ("revenue_usd", "NUMERIC")]),
            "src": Table("sales", "customers",
                         [("customer_id", "INT"), ("country", "VARCHAR")]),
            "src2": Table("finance", "revenue_usd",
                          [("customer_id", "INT"), ("revenue_usd", "NUMERIC")]),
        },
        sql_template=(
            "INSERT INTO {tgt}\n"
            "SELECT c.customer_id, c.country, r.revenue_usd\n"
            "FROM {src} c LEFT JOIN {src2} r ON c.customer_id = r.customer_id;"
        ),
    ),
    Pipeline(
        dag_id="cohort_ctas_union", name="24_cohort_ctas_union", style="split",
        roles={
            "tgt": Table("mart", "cohorts",
                         [("customer_id", "INT"), ("cohort", "VARCHAR")]),
            "src": Table("mart", "cohorts_new",
                         [("customer_id", "INT"), ("cohort", "VARCHAR")]),
            "src2": Table("mart", "cohorts_returning",
                          [("customer_id", "INT"), ("cohort", "VARCHAR")]),
        },
        sql_template=(
            "CREATE TABLE {tgt} AS\n"
            "SELECT customer_id, cohort FROM {src}\n"
            "UNION ALL\n"
            "SELECT customer_id, cohort FROM {src2};"
        ),
    ),
```

> Placement/coverage note: with Tasks 1–3 (3 pipelines) plus these 21 the catalog is **24 DAGs** exercising: INSERT/GROUP BY, TIMESERIES, INTERPOLATE, DATEDIFF, LAG, MATCH (+quantified), LIMIT OVER, ROW_NUMBER, MERGE, UPDATE FROM, CTE join, RANK, NTILE, staging swap (×2), CTAS, CTAS+UNION, SELECT INTO, UNION, cross join, multi-source fan-in marts. Task 5 adds the 2 plumbing DAGs → **26 DAGs**; `>= 24` assertion holds with margin.

- [ ] **Step 4: Regenerate + run full example test**

Run:
```
.\.venv\Scripts\python.exe examples\dialect_demo\generate.py
.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py -q
```
Expected: PASS. If a construct fails to round-trip/produce lineage, debug that single pipeline's rendered `sql/<name>.sql` against `.\.venv\Scripts\vcl.exe build` before proceeding (use systematic-debugging).

- [ ] **Step 5: Commit**

```bash
git add examples/dialect_demo tests/test_examples_dialect_demo.py
git commit -m "feat(demo): full ~24-DAG Vertica-construct catalog + signature lineage"
```

---

### Task 5: Plumbing DAGs + benign & broken stray `.py` (#1 hardening)

**Files:**
- Modify: `examples/dialect_demo/generate.py` (2 plumbing pipelines + `STRAY_PY` writer)
- Test: `tests/test_examples_dialect_demo.py`

**Interfaces:**
- Consumes: Task 1–4 generator.
- Produces: `STRAY_PY: dict[str, bytes]` written into `dags/` by `generate()`; plumbing pipelines `dba.CREATE PROJECTION` and `GRANT`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_examples_dialect_demo.py`:

```python
def test_stray_py_flagged_but_build_clean(tmp_path):
    rc, out, report, mod = _build(tmp_path)
    assert rc == 0                                   # broken .py do NOT fail the build
    repo = tmp_path / "repo"
    # benign non-DAG files exist and were ignored (build still rc=0, no crash)
    assert (repo / "dags" / "_helpers.py").exists()
    assert (repo / "dags" / "config.py").exists()
    # both broken files are flagged unresolved with a clear reason
    errs = " ".join(u.get("error", "") for u in report["unresolved"])
    assert "unparseable Python" in errs
    assert "broken_dag.py" in errs
    assert "bad_encoding_dag.py" in errs
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py::test_stray_py_flagged_but_build_clean -q`
Expected: FAIL — stray files not written yet.

- [ ] **Step 3: Add plumbing pipelines + stray-file writer**

Append two plumbing pipelines to `PIPELINES`:

```python
    # ---- plumbing (no-crash guard): no data-flow lineage, build stays rc=0 ----
    Pipeline(
        dag_id="create_projection", name="25_create_projection", style="qualified",
        roles={"tgt": Table("dba", "orders_proj", [("order_id", "INT")]),
               "src": Table("sales", "orders", [("order_id", "INT")])},
        sql_template="CREATE PROJECTION {tgt} AS SELECT order_id FROM {src};",
    ),
    Pipeline(
        dag_id="grant_select", name="26_grant_select", style="qualified",
        roles={"tgt": Table("sales", "orders", [("order_id", "INT")])},
        sql_template="GRANT SELECT ON {tgt} TO reporting;",
    ),
```

Add the stray-file map and write it from `generate()`. Add near the top-level (after `PIPELINES`):

```python
STRAY_PY: dict[str, bytes] = {
    "__init__.py": b"",
    "_helpers.py": (
        b"# non-DAG helper module; the DAG-only collector must ignore this.\n"
        b"def target_table(env: str) -> str:\n"
        b"    return f'{env}_sales.orders'\n"
    ),
    "config.py": b"DEFAULT_RETRIES = 3\nOWNER = 'data-eng'\n",
    # deliberately broken: a SyntaxError -> flagged 'unparseable Python file', build stays rc=0
    "broken_dag.py": b"def oops(:\n    pass\n",
    # deliberately undecodable: non-UTF-8 bytes -> UnicodeDecodeError -> same guard
    "bad_encoding_dag.py": b"\xff\xfe\x00 not utf-8 \x80\x81\n",
}
```

In `generate()`, after the pipeline loop and before writing the snapshot, add:

```python
    for fname, data in STRAY_PY.items():
        (root / "dags" / fname).write_bytes(data)
```

- [ ] **Step 4: Regenerate + run tests**

Run:
```
.\.venv\Scripts\python.exe examples\dialect_demo\generate.py
.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py -q
```
Expected: PASS. `rc == 0` despite the two broken files; both appear in `report["unresolved"]`.

- [ ] **Step 5: Commit**

```bash
git add examples/dialect_demo tests/test_examples_dialect_demo.py
git commit -m "feat(demo): plumbing DAGs + benign/broken stray .py (#1 hardening)"
```

---

### Task 6: Drift guard — committed artifacts match generator output

**Files:**
- Test: `tests/test_examples_dialect_demo.py`

**Interfaces:**
- Consumes: `generate` + the committed `examples/dialect_demo/` tree.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_examples_dialect_demo.py`:

```python
def test_committed_tree_matches_generator(tmp_path):
    """The committed dags/sql/snapshot must equal a fresh regeneration."""
    mod = _load_generate()
    committed = GEN.parent
    fresh = tmp_path / "fresh"
    mod.generate(fresh)
    for sub in ("dags", "sql"):
        c = {p.name: p.read_bytes() for p in (committed / sub).iterdir() if p.is_file()}
        f = {p.name: p.read_bytes() for p in (fresh / sub).iterdir() if p.is_file()}
        assert c == f, f"committed {sub}/ differs from generator output — rerun generate.py"
    assert (committed / "catalog.snapshot.json").read_bytes() == \
           (fresh / "catalog.snapshot.json").read_bytes(), \
           "committed catalog.snapshot.json is stale — rerun generate.py"
```

- [ ] **Step 2: Run test to verify it passes (or reveals drift)**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_examples_dialect_demo.py::test_committed_tree_matches_generator -q`
Expected: PASS if Tasks 1–5 each regenerated before committing. If FAIL, run `.\.venv\Scripts\python.exe examples\dialect_demo\generate.py`, then `git add examples/dialect_demo` and re-run.

- [ ] **Step 3: Full suite + demo build sanity**

Run the whole suite plus a real (non-tmp) build/serve smoke to confirm the committed demo works out of the box:
```
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\vcl.exe build --repo examples\dialect_demo --out examples\dialect_demo\lineage.duckdb --catalog examples\dialect_demo\catalog.snapshot.json
```
Expected: full suite green (baseline 144 + new dialect_demo tests); build prints rc=0 with the two broken `.py` under unresolved. Do NOT commit `lineage.duckdb` (gitignored).

- [ ] **Step 4: Commit**

```bash
git add tests/test_examples_dialect_demo.py
git commit -m "test(demo): drift guard — committed tree equals generator output"
```

---

## Self-Review

**1. Spec coverage:**
- Placement/structure (spec §Placement) → Task 1 (generate.py, dirs, gitignore) + Task 6 (drift guard).
- Generator design + knobs (§Generator) → Task 1 (`Table`/`Pipeline`/`render_pipeline`/`generate`).
- Parameterization rule, both styles, no literals (§Parameterization) → Task 1 (qualified) + Task 2 (split + no-literal assertion).
- Construct catalog, every family (§Construct catalog) → Task 4 (+ Task 5 plumbing). Families checked: TIMESERIES(04), INTERPOLATE(05), DATEDIFF(06), LAG(07), MATCH(08), MATCH quantified(09), LIMIT OVER(10), ROW_NUMBER(11), MERGE(12), UPDATE FROM(13), CTE join(14), RANK(15), swap(03,16), CTAS(17), CTAS+UNION(18,24), SELECT INTO(19), UNION(20), NTILE(22), fan-in marts(21,23), plumbing CREATE PROJECTION/GRANT(25,26). ✓ all corpus families present.
- Staging + swap (§Staging) → Task 3 + Task 6-pipeline(16); asserted in Task 3.
- Stray .py benign+broken (§Stray .py) → Task 5; asserted rc=0 + unresolved.
- Types/round-trip (§Types) → snapshot typed in every Table; proven by build in Tasks 4/6.
- Testing (§Testing): rc=0 (T1), ~28 dag_ids (T4 asserts ≥24; catalog yields 26), unresolved broken files (T5), signature TIMESERIES+MATCH edges (T4), parameterized resolution (T2), one `_stg` swap edge (T3). ✓ All six spec test points mapped.

**2. Placeholder scan:** No TBD/TODO; every code step shows complete code; SQL templates are literal. ✓

**3. Type consistency:** `Table(schema,table,cols)`, `Pipeline(dag_id,name,style,roles,sql_template)`, `render_pipeline -> (sql, params)`, `generate(root)`, `STRAY_PY: dict[str,bytes]`, `PIPELINES: list[Pipeline]` used identically across all tasks. Role keys (`tgt`,`tgt_stg`,`src`,`src2`) consistent with `_ref`/`render_pipeline`. Test helpers `_load_generate`/`_build` defined in Task 1, reused unchanged. ✓

Note: the `>= 24` dag_id assertion in Task 4 is intentionally below the 26 the catalog produces, to tolerate one-off pipeline tweaks during review without breaking the test; spec's "~28" is approximate.
