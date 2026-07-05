# CSV Source-Columns Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a toolbar button that downloads a CSV of which columns cross the lineage boundary between the selected table and its source/consumer tables, following the toolbar's `lineage:` direction.

**Architecture:** Frontend-only. Two new ES modules — `csv.js` (escaping/serialization/download helpers) and `csvexport.js` (pure aggregation: `upstreamRows` group-by, `downstreamRows` reachability) — wired from `main.js` to a new `#csv-btn`. Reuses the existing `api.tableColumnGraph(tableId, direction)` fetch. No backend, API, repository, or model changes.

**Tech Stack:** Vanilla ES modules (no build step), FastAPI static serving (unchanged), pytest + pytest-playwright (chromium, home-only; e2e auto-skips without it).

## Global Constraints

- No build step / no bundler: plain ES modules served from `src/vcl/viewer/static/js/`, imported via relative paths.
- No new runtime dependencies; no CDN. Vendored libs untouched.
- All new browser logic is covered by Playwright e2e tests marked `pytest.mark.e2e` (they auto-skip when chromium is absent, keeping the org suite green).
- Both CSV files use the identical header line exactly: `schema,table,columns_used`.
- Filenames: upstream `<tableId>_sources.csv`, downstream `<tableId>_consumers.csv`, where `<tableId>` is the selected table id like `dw.orders`.
- `columns_used` is the sorted, de-duplicated set of column names, joined by `, ` (comma-space) in one CSV field.
- Staging tables (`is_staging === true`) are never a row, in either direction, but are still traversed (transitive reach passes through them).
- The focus (selected) table is never a row.
- Rows ordered by `schema`, then `table`.
- Run python via `.\.venv\Scripts\python.exe`; full suite: `.\.venv\Scripts\python.exe -m pytest -q`.

---

## File Structure

- Create `src/vcl/viewer/static/js/csv.js` — generic CSV helpers: `csvEscape`, `toCsv`, `downloadCsv`. No domain knowledge.
- Create `src/vcl/viewer/static/js/csvexport.js` — domain aggregation: `upstreamRows`, `downstreamRows`. Pure functions over a column-graph object; no DOM, no network.
- Modify `src/vcl/viewer/static/index.html` — add the `#csv-btn` button to `#toolbar`.
- Modify `src/vcl/viewer/static/js/main.js` — import the helpers, enable/disable the button on selection, wire the click to fetch + build + download.
- Create `tests/e2e/test_csv_export.py` — all tests for the feature (helper units via dynamic import + live-download integration).

---

### Task 1: `csv.js` — escaping, serialization, download helpers

**Files:**
- Create: `src/vcl/viewer/static/js/csv.js`
- Test: `tests/e2e/test_csv_export.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `csvEscape(field) -> string` — RFC-4180 field escaping: wrap in double quotes when the field contains a comma, double-quote, `\n`, or `\r`; double any internal double-quotes.
  - `toCsv(header, rows) -> string` — `header` is `string[]`, `rows` is `string[][]`; returns lines joined by `\n`, each cell passed through `csvEscape`, comma-separated.
  - `downloadCsv(filename, text) -> void` — make a `text/csv` Blob and click a temporary `<a download=filename>`; revoke the object URL afterward.

- [ ] **Step 1: Write the failing test**

Add to `tests/e2e/test_csv_export.py`:

```python
# tests/e2e/test_csv_export.py
from pathlib import Path
import pytest

pytestmark = pytest.mark.e2e


def test_csv_escape_quotes_only_when_needed(page, live_server):
    page.goto(live_server)
    out = page.evaluate("""async () => {
      const m = await import('/js/csv.js');
      return [
        m.csvEscape('plain'),
        m.csvEscape('a,b'),
        m.csvEscape('he said "hi"'),
        m.csvEscape('line1\\nline2'),
      ];
    }""")
    assert out == ['plain', '"a,b"', '"he said ""hi"""', '"line1\nline2"']


def test_to_csv_builds_lines(page, live_server):
    page.goto(live_server)
    out = page.evaluate("""async () => {
      const m = await import('/js/csv.js');
      return m.toCsv(['schema', 'table', 'columns_used'],
                     [['dw', 'orders', 'a, b'], ['src_sales', 'orders_raw', 'amount']]);
    }""")
    assert out == ('schema,table,columns_used\n'
                   'dw,orders,"a, b"\n'
                   'src_sales,orders_raw,amount')
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_csv_export.py -q`
Expected: FAIL — `/js/csv.js` 404s, so `import('/js/csv.js')` rejects.

- [ ] **Step 3: Write the implementation**

Create `src/vcl/viewer/static/js/csv.js`:

```javascript
// src/vcl/viewer/static/js/csv.js
// Generic CSV helpers (no domain knowledge): escape one field, build CSV text,
// and trigger a browser download.

export function csvEscape(field) {
  const s = String(field == null ? "" : field);
  if (/[",\n\r]/.test(s)) {
    return '"' + s.replace(/"/g, '""') + '"';
  }
  return s;
}

export function toCsv(header, rows) {
  const lines = [header, ...rows].map((row) => row.map(csvEscape).join(","));
  return lines.join("\n");
}

export function downloadCsv(filename, text) {
  const blob = new Blob([text], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_csv_export.py -q`
Expected: PASS (2 passed) — or `skipped` if chromium is unavailable; if skipped, run on the home machine before considering the task done.

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/static/js/csv.js tests/e2e/test_csv_export.py
git commit -m "feat(spa): csv escaping + download helpers"
```

---

### Task 2: `csvexport.js` — upstream group-by and downstream reachability

**Files:**
- Create: `src/vcl/viewer/static/js/csvexport.js`
- Test: `tests/e2e/test_csv_export.py` (add tests)

**Interfaces:**
- Consumes: nothing (pure functions). Input is a column-graph object shaped like the API's `ColumnGraph`: `{ focus, nodes: [{id, table_id, name, is_staging, is_source}], edges: [{src, dst, transform_kind}] }`. Edge `src`/`dst` are column ids.
- Produces:
  - `upstreamRows(colGraph, focusTableId) -> string[][]` — one `[schema, table, columns_used]` row per non-staging, non-focus table that has a node in the graph; `columns_used` = that table's column names. Sorted by schema, then table.
  - `downstreamRows(colGraph, focusTableId) -> string[][]` — one `[schema, table, columns_used]` row per non-staging, non-focus table reachable forward from the focus table's columns; `columns_used` = the **focus** table's column names that reach it. Sorted by schema, then table.

- [ ] **Step 1: Write the failing test**

Append to `tests/e2e/test_csv_export.py`:

```python
# A synthetic upstream graph for focus dw.orders:
#   src_sales.orders_raw.{order_id,amount} -> dw.orders_stg.{...} (staging) -> dw.orders.{...}
_GRAPH = """{
  focus: 'dw.orders',
  nodes: [
    {id:'dw.orders.order_id', table_id:'dw.orders', name:'order_id', is_staging:false, is_source:false},
    {id:'dw.orders.amount',   table_id:'dw.orders', name:'amount',   is_staging:false, is_source:false},
    {id:'dw.orders_stg.order_id', table_id:'dw.orders_stg', name:'order_id', is_staging:true, is_source:false},
    {id:'dw.orders_stg.amount',   table_id:'dw.orders_stg', name:'amount',   is_staging:true, is_source:false},
    {id:'src_sales.orders_raw.order_id', table_id:'src_sales.orders_raw', name:'order_id', is_staging:false, is_source:true},
    {id:'src_sales.orders_raw.amount',   table_id:'src_sales.orders_raw', name:'amount',   is_staging:false, is_source:true}
  ],
  edges: [
    {src:'src_sales.orders_raw.order_id', dst:'dw.orders_stg.order_id', transform_kind:'select'},
    {src:'src_sales.orders_raw.amount',   dst:'dw.orders_stg.amount',   transform_kind:'select'},
    {src:'dw.orders_stg.order_id', dst:'dw.orders.order_id', transform_kind:'swap'},
    {src:'dw.orders_stg.amount',   dst:'dw.orders.amount',   transform_kind:'swap'}
  ]
}"""


def test_upstream_rows_group_by_excluding_staging_and_focus(page, live_server):
    page.goto(live_server)
    rows = page.evaluate("""async () => {
      const m = await import('/js/csvexport.js');
      return m.upstreamRows(%s, 'dw.orders');
    }""" % _GRAPH)
    # Staging (dw.orders_stg) and focus (dw.orders) excluded; real source remains.
    assert rows == [['src_sales', 'orders_raw', 'amount, order_id']]


def test_downstream_rows_list_selected_columns_through_staging(page, live_server):
    page.goto(live_server)
    rows = page.evaluate("""async () => {
      const m = await import('/js/csvexport.js');
      return m.downstreamRows(%s, 'src_sales.orders_raw');
    }""" % _GRAPH)
    # Consumer dw.orders is reached through staging; columns are the SELECTED
    # (src_sales.orders_raw) table's columns, and staging is not a row.
    assert rows == [['dw', 'orders', 'amount, order_id']]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_csv_export.py -k rows -q`
Expected: FAIL — `/js/csvexport.js` 404s.

- [ ] **Step 3: Write the implementation**

Create `src/vcl/viewer/static/js/csvexport.js`:

```javascript
// src/vcl/viewer/static/js/csvexport.js
// Pure aggregation over a column-graph (shape: API ColumnGraph). No DOM, no fetch.
//
// upstreamRows  : for each non-staging source table, the columns of THAT table
//                 used to build the selected table (group-by over nodes).
// downstreamRows: for each non-staging consumer table, the columns of the
//                 SELECTED table used by it (forward reachability).

// "schema.name" -> ["schema", "name"] splitting on the first dot only.
function splitTableId(tableId) {
  const i = tableId.indexOf(".");
  return i < 0 ? [tableId, ""] : [tableId.slice(0, i), tableId.slice(i + 1)];
}

// Turn a Map<table_id, Set<colName>> into sorted [schema, table, "a, b"] rows.
function toRows(byTable) {
  const rows = [];
  for (const [tableId, names] of byTable) {
    const [schema, table] = splitTableId(tableId);
    const cols = [...names].sort().join(", ");
    rows.push([schema, table, cols]);
  }
  rows.sort((a, b) => (a[0] === b[0] ? a[1].localeCompare(b[1]) : a[0].localeCompare(b[0])));
  return rows;
}

export function upstreamRows(colGraph, focusTableId) {
  const byTable = new Map();
  for (const n of colGraph.nodes) {
    if (n.table_id === focusTableId || n.is_staging) continue;
    if (!byTable.has(n.table_id)) byTable.set(n.table_id, new Set());
    byTable.get(n.table_id).add(n.name);
  }
  return toRows(byTable);
}

export function downstreamRows(colGraph, focusTableId) {
  const nodeById = new Map(colGraph.nodes.map((n) => [n.id, n]));

  // forward adjacency: src column id -> [dst column id, ...]
  const adj = new Map();
  for (const e of colGraph.edges) {
    if (!adj.has(e.src)) adj.set(e.src, []);
    adj.get(e.src).push(e.dst);
  }

  const byTable = new Map(); // consumer table_id -> Set<focus column name>
  const focusCols = colGraph.nodes.filter((n) => n.table_id === focusTableId);

  for (const f of focusCols) {
    // BFS forward from this focus column; traverse through staging, record
    // every non-staging, non-focus table reached, attributed to f's name.
    const visited = new Set([f.id]);
    const queue = [f.id];
    while (queue.length) {
      const cur = queue.shift();
      for (const nxt of adj.get(cur) || []) {
        if (visited.has(nxt)) continue;
        visited.add(nxt);
        queue.push(nxt);
        const dn = nodeById.get(nxt);
        if (!dn || dn.table_id === focusTableId || dn.is_staging) continue;
        if (!byTable.has(dn.table_id)) byTable.set(dn.table_id, new Set());
        byTable.get(dn.table_id).add(f.name);
      }
    }
  }
  return toRows(byTable);
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_csv_export.py -k rows -q`
Expected: PASS (2 passed), or skipped without chromium (run on home machine to confirm).

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/static/js/csvexport.js tests/e2e/test_csv_export.py
git commit -m "feat(spa): upstream group-by + downstream reachability row builders"
```

---

### Task 3: Button + wiring + live-download integration tests

**Files:**
- Modify: `src/vcl/viewer/static/index.html` (add `#csv-btn` to `#toolbar`)
- Modify: `src/vcl/viewer/static/js/main.js` (import helpers, enable on selection, wire click)
- Test: `tests/e2e/test_csv_export.py` (add live-download tests)

**Interfaces:**
- Consumes: `api.tableColumnGraph` (`src/vcl/viewer/static/js/api.js:26`); `upstreamRows`/`downstreamRows` (Task 2); `toCsv`/`downloadCsv` (Task 1); existing `state` and `focusTable`/`goBack` in `main.js`.
- Produces: a `#csv-btn` element, disabled until a table is selected; clicking downloads one CSV for `upstream`/`downstream`, or two for `both`.

- [ ] **Step 1: Write the failing test**

Append to `tests/e2e/test_csv_export.py`:

```python
def _open_table(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def test_button_disabled_until_table_selected(page, live_server):
    page.goto(live_server)
    assert page.locator("#csv-btn").is_disabled()
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")
    assert page.locator("#csv-btn").is_enabled()


def test_upstream_download_lists_sources_excluding_staging(page, live_server):
    _open_table(page, live_server, "dw.orders")
    page.select_option("#dir-toggle", "upstream")
    with page.expect_download() as dl_info:
        page.click("#csv-btn")
    download = dl_info.value
    assert download.suggested_filename == "dw.orders_sources.csv"
    lines = Path(download.path()).read_text().strip().splitlines()
    assert lines[0] == "schema,table,columns_used"
    assert any(ln.startswith("src_sales,orders_raw,") for ln in lines)
    assert not any("orders_stg" in ln for ln in lines)        # staging excluded
    assert not any(ln.startswith("dw,orders,") for ln in lines)  # focus excluded


def test_downstream_download_lists_selected_columns(page, live_server):
    _open_table(page, live_server, "src_sales.orders_raw")
    page.select_option("#dir-toggle", "downstream")
    with page.expect_download() as dl_info:
        page.click("#csv-btn")
    download = dl_info.value
    assert download.suggested_filename == "src_sales.orders_raw_consumers.csv"
    lines = Path(download.path()).read_text().strip().splitlines()
    assert lines[0] == "schema,table,columns_used"
    consumer = [ln for ln in lines if ln.startswith("dw,orders,")]
    assert consumer, "expected dw.orders as a consumer"
    assert "order_id" in consumer[0] and "amount" in consumer[0]
    assert not any("orders_stg" in ln for ln in lines)


def test_both_produces_two_files(page, live_server):
    _open_table(page, live_server, "src_sales.orders_raw")
    page.select_option("#dir-toggle", "both")
    downloads = []
    page.on("download", lambda d: downloads.append(d))
    page.click("#csv-btn")
    for _ in range(50):
        if len(downloads) >= 2:
            break
        page.wait_for_timeout(100)
    names = sorted(d.suggested_filename for d in downloads)
    assert names == ["src_sales.orders_raw_consumers.csv",
                     "src_sales.orders_raw_sources.csv"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_csv_export.py -k "download or button or files" -q`
Expected: FAIL — `#csv-btn` does not exist yet (`is_disabled()`/click time out).

- [ ] **Step 3a: Add the button to the toolbar**

In `src/vcl/viewer/static/index.html`, inside `#toolbar`, add the button immediately after the `dir-toggle` `<select>` (before `#toolbar-hint`):

```html
        <button id="csv-btn" type="button" disabled>Download sources CSV</button>
```

For reference, the surrounding block becomes:

```html
        <select id="dir-toggle" title="Which lineage to show relative to the selected table">
          <option value="both">upstream + downstream</option>
          <option value="upstream">upstream only (sources)</option>
          <option value="downstream">downstream only (consumers)</option>
        </select>
        <button id="csv-btn" type="button" disabled>Download sources CSV</button>
        <span id="toolbar-hint">tip: click a column → its SQL · click a table → expand its staging · right-click a table → open it</span>
```

- [ ] **Step 3b: Wire the button in main.js**

In `src/vcl/viewer/static/js/main.js`, add imports at the top (after the existing imports):

```javascript
import { api } from "./api.js";
import { upstreamRows, downstreamRows } from "./csvexport.js";
import { toCsv, downloadCsv } from "./csv.js";
```

Add a `downloadSources` function (place it just above `wireToolbar`):

```javascript
async function downloadSources() {
  if (!state.tableId) return;
  const dirs = state.direction === "both" ? ["upstream", "downstream"] : [state.direction];
  for (const dir of dirs) {
    const g = await api.tableColumnGraph(state.tableId, dir);
    const rows = dir === "upstream"
      ? upstreamRows(g, state.tableId)
      : downstreamRows(g, state.tableId);
    const csv = toCsv(["schema", "table", "columns_used"], rows);
    const suffix = dir === "upstream" ? "_sources.csv" : "_consumers.csv";
    downloadCsv(state.tableId + suffix, csv);
  }
}
```

In `wireToolbar`, register the click handler (alongside the other `addEventListener` calls):

```javascript
  document.getElementById("csv-btn").addEventListener("click", downloadSources);
```

Enable the button whenever a table becomes selected. In `focusTable`, after `state.tableId = id;` add:

```javascript
  document.getElementById("csv-btn").disabled = false;
```

And in `goBack`, after `state.tableId = prev.tableId;` add:

```javascript
  document.getElementById("csv-btn").disabled = false;
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_csv_export.py -q`
Expected: PASS (all tests), or skipped without chromium. On the home machine, hard-refresh the browser (Ctrl+Shift+R) when checking manually — ES modules cache.

- [ ] **Step 5: Run the full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: previous green count + the new tests (e2e skip in the org). No regressions.

- [ ] **Step 6: Commit**

```bash
git add src/vcl/viewer/static/index.html src/vcl/viewer/static/js/main.js tests/e2e/test_csv_export.py
git commit -m "feat(spa): direction-aware Download sources CSV button"
```

---

## Self-Review

**Spec coverage:**
- Button in toolbar, disabled until selection → Task 3 (`#csv-btn`, enable in `focusTable`/`goBack`, `test_button_disabled_until_table_selected`). ✓
- Direction-aware (upstream/downstream/both → 1/1/2 files) → Task 3 `downloadSources` + `test_both_produces_two_files`. ✓
- Header `schema,table,columns_used` identical both files → Tasks 1/3 (`toCsv` header, asserted in download tests). ✓
- Upstream = source table's columns via group-by → Task 2 `upstreamRows` + test. ✓
- Downstream = selected table's columns via reachability → Task 2 `downstreamRows` + test. ✓
- Staging excluded as a row but traversed → Task 2 (both functions skip `is_staging`; downstream still enqueues them) + assertions `not any("orders_stg" ...)`. ✓
- Focus table excluded → Task 2 (both skip `table_id === focusTableId`) + upstream download assertion. ✓
- Rows ordered by schema then table; columns sorted, de-duped, `, `-joined → Task 2 `toRows`. ✓
- Filenames `_sources.csv` / `_consumers.csv` → Task 3 `downloadSources` + `suggested_filename` assertions. ✓
- CSV escaping (comma/quote/newline) → Task 1 `csvEscape` + test. ✓
- Frontend-only, no backend change → no task touches `app.py`/`repository.py`/`models.py`. ✓
- e2e auto-skip preserved → all tests `pytestmark = pytest.mark.e2e`. ✓

**Placeholder scan:** No TBD/TODO; every code step shows complete code. ✓

**Type consistency:** `upstreamRows`/`downstreamRows` signatures `(colGraph, focusTableId)` consistent across Tasks 2 and 3; `toCsv(header, rows)`/`downloadCsv(filename, text)`/`csvEscape(field)` consistent across Tasks 1 and 3; column-graph shape matches `models.ColumnGraph`/`ColumnNode`. ✓

**Caveat carried from spec:** `both` fires two near-simultaneous downloads; some browsers show a one-time "allow multiple downloads" prompt. Acceptable for a local tool; `test_both_produces_two_files` drives it headless where the prompt does not block.
