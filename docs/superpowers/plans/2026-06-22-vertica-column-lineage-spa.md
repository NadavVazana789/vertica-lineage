# Vertica Column-Lineage Viewer SPA Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the read-only browser SPA (spec §9) — Browse, Table view, Column view, plus a Build-health panel — as static assets served by the existing FastAPI viewer, rendering lineage graphs with a vendored Cytoscape.js and driving everything off the already-shipped `/api/*` read-API.

**Architecture:** A no-build vanilla-JS SPA. Plain `index.html` + CSS + native ES modules + a vendored Cytoscape.js (with the `dagre` layout) are served as static files by FastAPI (`StaticFiles` mounted at `/`). The SPA only `fetch`es the existing JSON endpoints; it never parses SQL, never talks to Vertica, and has no server state of its own. Cytoscape renders the table/column DAGs (dagre left→right: sources left, targets right); node/edge taps map to the spec's interactions (select a column node → its `recreate_sql`; click an edge line → that hop's `hop_sql`). The graph instance is exposed as `window.__cy` so Playwright can assert against the canvas-rendered graph.

**Tech Stack:** Vanilla HTML/CSS/ES modules (no bundler, no npm), Cytoscape.js 3.x + dagre + cytoscape-dagre (vendored single files, no CDN), FastAPI `StaticFiles`, `pytest` (static-serve tests) + `pytest-playwright` (browser smoke tests).

## Global Constraints

- **No build step, no npm/node.** The frontend is plain files served verbatim. ES modules load via `<script type="module">` and native `import`.
- **No CDN — everything vendored.** Cytoscape.js, dagre, and cytoscape-dagre are committed under `src/vcl/viewer/static/vendor/` as single `.js` files. The SPA references only same-origin paths. This is required for the air-gapped org (spec §12: bundled frontend assets, no CDN).
- **Read-only frontend.** The SPA only issues `GET`s to `/api/*`. It never mutates anything and never accesses Vertica or parses SQL (spec §9: "Runtime does only graph lookups + returns precomputed SQL").
- **`*_stg` exclusion is browse-only.** Staging tables are absent from the Browse list (the `/api/tables` endpoint already excludes them) but appear as nodes in graphs, where they must be **visibly marked as staging** (distinct color + a `stg` badge in the label) — including after expansion (spec §9 screens 2 & 3).
- **The API contract is fixed** (Plan 2, already merged). The SPA consumes exactly these endpoints; do not change the API in this plan:
  - `GET /api/health` → `{timestamp, report}`
  - `GET /api/schemas` → `["dw", ...]`
  - `GET /api/tables?schema=&q=` → `[{id, schema, name, kind, is_staging, is_source, self_ref, no_swap}]`
  - `GET /api/tables/{id}` → table summary; `GET /api/tables/{id}/columns` → `[{id, table_id, name, ordinal, data_type, resolved}]`
  - `GET /api/tables/{id}/graph?direction=upstream|downstream|both` → `{focus, nodes:[{id,schema,name,is_staging,is_source,...}], edges:[{src,dst,transform_kind}]}`
  - `GET /api/tables/{id}/column-graph?direction=` → `{focus, nodes:[{id,table_id,name,is_staging,is_source}], edges:[{src,dst,transform_kind}]}`
  - `GET /api/columns/{id}/recreate` → `{column_id, recreate_sql}` (`recreate_sql` may be `null` for source/leaf columns)
  - `GET /api/column-edges/hop?src=&dst=` → `{src, dst, transform_kind, hop_sql}` (`hop_sql` is `null` for `swap` edges)
- **Edge direction** in every graph is `src → dst` (producer → product). With dagre `rankDir: "LR"` this places sources on the left and downstream tables on the right, matching "upstream graph left, downstream right."
- **Static mount goes after the API routes** so `/api/*` keeps resolving; a pytest test guards this.
- **`pytest -q` stays green everywhere.** Browser e2e tests are marked `@pytest.mark.e2e` and auto-skip when `pytest-playwright` is not installed (so the air-gapped org, which has no browser, still gets a green suite). At home, with the browser installed, they run.
- Windows dev: run Python via `.\.venv\Scripts\python.exe`; run pytest via `.\.venv\Scripts\python.exe -m pytest`.

---

## File Structure

```
src/vcl/viewer/
  app.py                       # (modify) mount StaticFiles at "/" after the API routes
  static/
    index.html                 # SPA shell (sidebar / graph canvas / detail panel)
    css/styles.css             # layout + node/edge styling
    js/
      api.js                   # fetch wrappers for /api/*
      graph.js                 # Cytoscape+dagre render helper (shared by table & column views)
      browse.js                # schema/table list + search
      tableview.js             # table-level lineage graph
      columnview.js            # column-level graph + hop/recreate SQL panel
      health.js                # build-health panel
      main.js                  # app state + wiring (grows task to task)
    vendor/
      cytoscape.min.js         # vendored, no CDN
      dagre.min.js
      cytoscape-dagre.js
tests/
  conftest.py                  # (modify) register `e2e` marker + auto-skip when playwright absent
  test_viewer_static.py        # pytest: static assets served, /api still resolves
  e2e/
    conftest.py                # live_server fixture (uvicorn in a thread)
    test_browse.py
    test_table_view.py
    test_column_view.py
    test_health.py
pyproject.toml                 # (modify) add `e2e` optional-dependency group
```

---

### Task 1: Static serving, SPA shell, vendored Cytoscape, API client

**Files:**
- Modify: `src/vcl/viewer/app.py` (insert mount before `return app`, line 82)
- Modify: `pyproject.toml`
- Create: `src/vcl/viewer/static/index.html`, `src/vcl/viewer/static/css/styles.css`, `src/vcl/viewer/static/js/api.js`, `src/vcl/viewer/static/js/main.js`
- Create (download): `src/vcl/viewer/static/vendor/cytoscape.min.js`, `.../dagre.min.js`, `.../cytoscape-dagre.js`
- Test: `tests/test_viewer_static.py`

**Interfaces:**
- Consumes: `create_app(repo)` (Plan 2), the `built_artifact` fixture (Plan 2, in `tests/conftest.py`).
- Produces:
  - FastAPI serves the SPA: `GET /` → `index.html`; `GET /js/*`, `/css/*`, `/vendor/*` → the files; `/api/*` still resolves.
  - `static/js/api.js` exports `const api` with: `health()`, `schemas()`, `tables(schema, q)`, `tableGraph(id, dir)`, `tableColumnGraph(id, dir)`, `recreate(colId)`, `hop(src, dst)`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_viewer_static.py
from fastapi.testclient import TestClient
from vcl.viewer.repository import ArtifactRepository
from vcl.viewer.app import create_app


def _client(path):
    return TestClient(create_app(ArtifactRepository(path)))


def test_index_served_at_root(built_artifact):
    r = _client(built_artifact).get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "vcl viewer" in r.text.lower()


def test_js_and_css_served(built_artifact):
    c = _client(built_artifact)
    js = c.get("/js/api.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    css = c.get("/css/styles.css")
    assert css.status_code == 200 and "css" in css.headers["content-type"]


def test_vendor_cytoscape_served(built_artifact):
    r = _client(built_artifact).get("/vendor/cytoscape.min.js")
    assert r.status_code == 200
    assert len(r.content) > 1000  # a real vendored library, not an empty placeholder


def test_api_still_resolves_under_static_mount(built_artifact):
    r = _client(built_artifact).get("/api/schemas")
    assert r.status_code == 200 and "dw" in r.json()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_static.py -v`
Expected: FAIL — `GET /` returns 404 (no static mount yet), and the vendor/js/css files don't exist.

- [ ] **Step 3: Write minimal implementation**

Add the `e2e` optional-dependency group to `pyproject.toml` (replace the `[project.optional-dependencies]` block):

```toml
[project.optional-dependencies]
vertica = ["vertica-python==1.4.0"]
viewer = ["fastapi==0.115.5", "uvicorn==0.32.1"]
dev = ["pytest==8.3.3", "fastapi==0.115.5", "uvicorn==0.32.1", "httpx==0.27.2"]
e2e = ["pytest-playwright==0.5.2"]
```

Mount static files in `src/vcl/viewer/app.py`. Add the import near the top (after the existing imports):

```python
from pathlib import Path
from fastapi.staticfiles import StaticFiles
```

Then, inside `create_app`, immediately before `return app` (currently line 82):

```python
    # Serve the SPA. Mounted LAST so the /api/* routes above take precedence.
    static_dir = Path(__file__).parent / "static"
    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="spa")

    return app
```

Download the vendored libraries (home has internet; commit the files). Run:

```powershell
$dir = "src/vcl/viewer/static/vendor"
New-Item -ItemType Directory -Force $dir | Out-Null
Invoke-WebRequest "https://unpkg.com/cytoscape@3.30.2/dist/cytoscape.min.js"   -OutFile "$dir/cytoscape.min.js"
Invoke-WebRequest "https://unpkg.com/dagre@0.8.5/dist/dagre.min.js"            -OutFile "$dir/dagre.min.js"
Invoke-WebRequest "https://unpkg.com/cytoscape-dagre@2.5.0/cytoscape-dagre.js" -OutFile "$dir/cytoscape-dagre.js"
```

If a pinned version 404s, pick the nearest available release of the same major line and record the exact version used in the task report. Verify each file is non-trivial: `(Get-Item "$dir/cytoscape.min.js").Length` should be > 100000.

```html
<!-- src/vcl/viewer/static/index.html -->
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>vcl viewer — Vertica column lineage</title>
  <link rel="stylesheet" href="/css/styles.css" />
  <script src="/vendor/cytoscape.min.js"></script>
  <script src="/vendor/dagre.min.js"></script>
  <script src="/vendor/cytoscape-dagre.js"></script>
</head>
<body>
  <header>
    <h1>vcl viewer</h1>
    <button id="health-btn" type="button">Build health</button>
  </header>
  <div id="layout">
    <aside id="sidebar">
      <input id="search" type="text" placeholder="search schema.table…" autocomplete="off" />
      <div id="table-list"></div>
    </aside>
    <main id="content">
      <div id="toolbar">
        <span id="view-title">Select a table</span>
        <button id="tab-table" type="button">Table view</button>
        <button id="tab-columns" type="button">Column view</button>
        <select id="dir-toggle">
          <option value="both">both</option>
          <option value="upstream">upstream</option>
          <option value="downstream">downstream</option>
        </select>
      </div>
      <div id="cy"></div>
    </main>
    <aside id="detail">
      <div id="sql-title"></div>
      <pre id="sql-text"></pre>
      <button id="copy-btn" type="button">Copy</button>
      <pre id="health-panel" hidden></pre>
    </aside>
  </div>
  <script type="module" src="/js/main.js"></script>
</body>
</html>
```

```css
/* src/vcl/viewer/static/css/styles.css */
* { box-sizing: border-box; }
body { margin: 0; font-family: system-ui, sans-serif; color: #222; }
header { display: flex; align-items: center; justify-content: space-between;
         padding: 8px 16px; background: #1d2733; color: #fff; }
header h1 { font-size: 16px; margin: 0; }
#layout { display: grid; grid-template-columns: 260px 1fr 360px; height: calc(100vh - 49px); }
#sidebar { border-right: 1px solid #ddd; padding: 8px; overflow: auto; }
#search { width: 100%; padding: 6px; margin-bottom: 8px; }
.table-item { padding: 6px 8px; cursor: pointer; border-radius: 4px; font-size: 13px; }
.table-item:hover { background: #eef3f8; }
#content { display: flex; flex-direction: column; min-width: 0; }
#toolbar { display: flex; align-items: center; gap: 8px; padding: 8px; border-bottom: 1px solid #eee; }
#view-title { font-weight: 600; margin-right: auto; }
#cy { flex: 1; min-height: 0; }
#detail { border-left: 1px solid #ddd; padding: 8px; overflow: auto; }
#sql-title { font-weight: 600; font-size: 13px; margin-bottom: 6px; }
#sql-text, #health-panel { white-space: pre-wrap; word-break: break-word;
         background: #0f1722; color: #d6e2f0; padding: 8px; border-radius: 4px;
         font-family: ui-monospace, monospace; font-size: 12px; min-height: 40px; }
```

```javascript
// src/vcl/viewer/static/js/api.js
const BASE = "/api";

async function getJSON(path) {
  const res = await fetch(BASE + path);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${path}`);
  return res.json();
}

function qs(params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") p.set(k, v);
  }
  const s = p.toString();
  return s ? "?" + s : "";
}

export const api = {
  health: () => getJSON("/health"),
  schemas: () => getJSON("/schemas"),
  tables: (schema, q) => getJSON("/tables" + qs({ schema, q })),
  tableGraph: (id, dir) =>
    getJSON(`/tables/${encodeURIComponent(id)}/graph` + qs({ direction: dir })),
  tableColumnGraph: (id, dir) =>
    getJSON(`/tables/${encodeURIComponent(id)}/column-graph` + qs({ direction: dir })),
  recreate: (colId) => getJSON(`/columns/${encodeURIComponent(colId)}/recreate`),
  hop: (src, dst) => getJSON("/column-edges/hop" + qs({ src, dst })),
};
```

```javascript
// src/vcl/viewer/static/js/main.js
import { api } from "./api.js";

// Task 1 slice: confirm the app loads and the API is reachable.
// Browse/graph/health wiring is added in later tasks.
async function main() {
  try {
    await api.schemas();
    console.log("vcl viewer loaded");
  } catch (e) {
    console.error("vcl viewer failed to reach API", e);
  }
}

main();
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_viewer_static.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/vcl/viewer/app.py src/vcl/viewer/static tests/test_viewer_static.py
git commit -m "feat(spa): serve static SPA shell + vendored cytoscape + api client"
```

---

### Task 2: Playwright e2e harness + Browse screen

**Files:**
- Modify: `tests/conftest.py` (register `e2e` marker + auto-skip)
- Create: `tests/e2e/conftest.py` (live_server fixture)
- Create: `src/vcl/viewer/static/js/browse.js`
- Modify: `src/vcl/viewer/static/js/main.js`
- Test: `tests/e2e/test_browse.py`

**Interfaces:**
- Consumes: `api` (Task 1), `built_artifact` (Plan 2 session fixture).
- Produces:
  - pytest `e2e` marker; e2e tests auto-skip when `pytest-playwright` is absent.
  - `live_server` fixture (session-scoped) → base URL string of a running viewer serving `built_artifact`.
  - `browse.js` exports `async function initBrowse({ onSelectTable })` — renders `#table-list` from `api.tables()`, wires `#search` (live filter), and calls `onSelectTable(id)` on click. Each row is `<div class="table-item" data-id="...">schema.table</div>`.

- [ ] **Step 1: Write the failing test**

Register the marker + auto-skip in `tests/conftest.py` (append; keep existing content):

```python
# tests/conftest.py  (append)
def pytest_configure(config):
    config.addinivalue_line(
        "markers", "e2e: browser end-to-end tests (require pytest-playwright + chromium)")


def pytest_collection_modifyitems(config, items):
    try:
        import playwright  # noqa: F401
        have_pw = True
    except Exception:
        have_pw = False
    if have_pw:
        return
    skip = pytest.mark.skip(reason="pytest-playwright/chromium not installed")
    for item in items:
        if "e2e" in item.keywords:
            item.add_marker(skip)
```

(`pytest` is already imported in `tests/conftest.py` from the Plan-2 fixture; if not, add `import pytest` at the top.)

```python
# tests/e2e/conftest.py
import socket
import threading
import time
import urllib.request
import pytest


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="session")
def live_server(built_artifact):
    import uvicorn
    from vcl.viewer.app import create_app
    from vcl.viewer.repository import ArtifactRepository

    app = create_app(ArtifactRepository(built_artifact))
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            urllib.request.urlopen(base + "/api/health", timeout=0.5)
            break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("live_server did not start in time")

    yield base
    server.should_exit = True
    thread.join(timeout=5)
```

```python
# tests/e2e/test_browse.py
import pytest

pytestmark = pytest.mark.e2e


def test_browse_lists_tables_and_excludes_staging(page, live_server):
    page.goto(live_server)
    page.wait_for_selector("#table-list .table-item")
    text = " ".join(page.locator("#table-list .table-item").all_inner_texts())
    assert "dw.orders" in text
    assert "src_sales.orders_raw" in text
    assert "orders_stg" not in text      # staging excluded from browse
    assert "report_stg" not in text


def test_search_filters_table_list(page, live_server):
    page.goto(live_server)
    page.fill("#search", "orders_raw")
    page.wait_for_function(
        "document.querySelectorAll('#table-list .table-item').length === 1")
    items = page.locator("#table-list .table-item").all_inner_texts()
    assert items == ["src_sales.orders_raw"]


def test_select_table_sets_title(page, live_server):
    page.goto(live_server)
    page.click("#table-list .table-item[data-id='dw.orders']")
    page.wait_for_function(
        "document.getElementById('view-title').innerText.includes('dw.orders')")
```

- [ ] **Step 2: Run test to verify it fails**

Install Playwright (home only) and the browser:

Run: `.\.venv\Scripts\python.exe -m pip install -e ".[e2e]"` then `.\.venv\Scripts\python.exe -m playwright install chromium`
Then: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_browse.py -v`
Expected: FAIL — `#table-list` is never populated (no `browse.js` / `main.js` wiring) and `view-title` never changes.

- [ ] **Step 3: Write minimal implementation**

```javascript
// src/vcl/viewer/static/js/browse.js
import { api } from "./api.js";

export async function initBrowse({ onSelectTable }) {
  const listEl = document.getElementById("table-list");
  const searchEl = document.getElementById("search");

  async function refresh() {
    const q = searchEl.value.trim();
    const tables = await api.tables(null, q || null);
    listEl.innerHTML = "";
    for (const t of tables) {
      const div = document.createElement("div");
      div.className = "table-item";
      div.dataset.id = t.id;
      div.textContent = t.id;
      div.addEventListener("click", () => onSelectTable(t.id));
      listEl.appendChild(div);
    }
  }

  searchEl.addEventListener("input", refresh);
  await refresh();
}
```

```javascript
// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";

const state = { tableId: null, view: "table", direction: "both" };

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

async function main() {
  await initBrowse({
    onSelectTable: (id) => {
      state.tableId = id;
      state.view = "table";
      setTitle();
      // graph rendering wired in Task 3
    },
  });
  setTitle();
}

main();
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_browse.py -v`
Expected: PASS (3 tests)

Then confirm the non-browser suite is unaffected and e2e auto-skips without the browser is wired correctly:

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: PASS (all prior tests + the new ones).

- [ ] **Step 5: Commit**

```bash
git add tests/conftest.py tests/e2e/conftest.py tests/e2e/test_browse.py src/vcl/viewer/static/js/browse.js src/vcl/viewer/static/js/main.js
git commit -m "feat(spa): browse screen + playwright e2e harness"
```

---

### Task 3: Table view (lineage graph)

**Files:**
- Create: `src/vcl/viewer/static/js/graph.js`, `src/vcl/viewer/static/js/tableview.js`
- Modify: `src/vcl/viewer/static/js/main.js`
- Test: `tests/e2e/test_table_view.py`

**Interfaces:**
- Consumes: `api` (Task 1), the global `cytoscape`, `dagre`, `cytoscapeDagre` from the vendored scripts.
- Produces:
  - `graph.js` exports `function renderGraph(container, data, { label, classer, onNodeTap, onEdgeTap })` — builds Cytoscape elements from `{focus, nodes, edges}`, applies the dagre `LR` layout, styles staging/source/focus nodes and `swap` edges, binds tap handlers, sets `window.__cy = cy`, and returns `cy`. `label(node)` → string; `classer(node)` → space-separated class string; edges carry `data.transform_kind`.
  - `tableview.js` exports `async function showTableGraph(tableId, direction, { onRecenter })` — fetches `api.tableGraph`, renders it; tapping a node calls `onRecenter(nodeId)`.

- [ ] **Step 1: Write the failing test**

```python
# tests/e2e/test_table_view.py
import pytest

pytestmark = pytest.mark.e2e


def _open_table(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def test_table_graph_renders_lineage_to_source(page, live_server):
    _open_table(page, live_server)
    ids = page.evaluate("window.__cy.nodes().map(n => n.id())")
    # dw.orders upstream reaches src through the staging swap (default direction=both)
    assert "dw.orders" in ids
    assert "dw.orders_stg" in ids        # staging node present in the graph
    assert "src_sales.orders_raw" in ids


def test_staging_node_marked(page, live_server):
    _open_table(page, live_server)
    is_staging = page.evaluate(
        "window.__cy.getElementById('dw.orders_stg').hasClass('staging')")
    assert is_staging is True
    label = page.evaluate("window.__cy.getElementById('dw.orders_stg').data('label')")
    assert "stg" in label.lower()        # visible staging badge in the label


def test_swap_edge_marked(page, live_server):
    _open_table(page, live_server)
    swap_count = page.evaluate(
        "window.__cy.edges().filter(e => e.data('transform_kind') === 'swap').length")
    assert swap_count >= 1


def test_node_tap_recenters(page, live_server):
    _open_table(page, live_server)
    # tap the source node; the view-title should recenter onto it
    page.evaluate("window.__cy.getElementById('src_sales.orders_raw').emit('tap')")
    page.wait_for_function(
        "document.getElementById('view-title').innerText.includes('src_sales.orders_raw')")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_table_view.py -v`
Expected: FAIL — `window.__cy` is never set (no graph rendering wired).

- [ ] **Step 3: Write minimal implementation**

```javascript
// src/vcl/viewer/static/js/graph.js
let dagreRegistered = false;

function ensureDagre() {
  if (!dagreRegistered && window.cytoscape && window.cytoscapeDagre) {
    window.cytoscape.use(window.cytoscapeDagre);
    dagreRegistered = true;
  }
}

const STYLE = [
  { selector: "node", style: {
      "label": "data(label)", "font-size": 10, "color": "#fff",
      "text-valign": "center", "text-halign": "center",
      "background-color": "#4a7a55", "shape": "round-rectangle",
      "width": "label", "height": "label", "padding": "6px" } },
  { selector: "node.source", style: { "background-color": "#3366cc" } },
  { selector: "node.staging", style: {
      "background-color": "#cc8833", "border-width": 2, "border-color": "#aa6600" } },
  { selector: "node.focus", style: { "border-width": 3, "border-color": "#000" } },
  { selector: "edge", style: {
      "width": 1.5, "line-color": "#999", "target-arrow-color": "#999",
      "target-arrow-shape": "triangle", "curve-style": "bezier" } },
  { selector: "edge.swap", style: {
      "line-color": "#cc8833", "target-arrow-color": "#cc8833", "line-style": "dashed" } },
];

export function renderGraph(container, data, { label, classer, onNodeTap, onEdgeTap }) {
  ensureDagre();
  const elements = [];
  for (const n of data.nodes) {
    elements.push({
      data: { ...n, id: n.id, label: label(n) },
      classes: classer ? classer(n) : "",
    });
  }
  for (const e of data.edges) {
    elements.push({
      data: {
        id: `${e.src}__${e.dst}__${e.transform_kind}`,
        source: e.src, target: e.dst, transform_kind: e.transform_kind,
      },
      classes: e.transform_kind === "swap" ? "swap" : "",
    });
  }
  const cy = window.cytoscape({
    container,
    elements,
    style: STYLE,
    layout: { name: "dagre", rankDir: "LR", nodeSep: 30, rankSep: 70 },
  });
  if (data.focus) cy.getElementById(data.focus).addClass("focus");
  if (onNodeTap) cy.on("tap", "node", (ev) => onNodeTap(ev.target.data()));
  if (onEdgeTap) cy.on("tap", "edge", (ev) => onEdgeTap(ev.target.data()));
  window.__cy = cy;
  return cy;
}

export function lineageLabel(n) {
  return n.name + (n.is_staging ? "  ⟨stg⟩" : "");
}

export function lineageClasses(n) {
  return [n.is_staging ? "staging" : "", n.is_source ? "source" : ""]
    .filter(Boolean).join(" ");
}
```

```javascript
// src/vcl/viewer/static/js/tableview.js
import { api } from "./api.js";
import { renderGraph, lineageLabel, lineageClasses } from "./graph.js";

export async function showTableGraph(tableId, direction, { onRecenter }) {
  const data = await api.tableGraph(tableId, direction);
  const container = document.getElementById("cy");
  renderGraph(container, data, {
    label: lineageLabel,
    classer: lineageClasses,
    onNodeTap: (n) => onRecenter(n.id),
  });
}
```

```javascript
// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";

const state = { tableId: null, view: "table", direction: "both" };

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

async function render() {
  if (!state.tableId) return;
  setTitle();
  if (state.view === "table") {
    await showTableGraph(state.tableId, state.direction, {
      onRecenter: (id) => { state.tableId = id; render(); },
    });
  }
}

function wireToolbar() {
  document.getElementById("tab-table").addEventListener("click", () => {
    state.view = "table"; render();
  });
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    if (state.view === "table") render();
  });
}

async function main() {
  wireToolbar();
  await initBrowse({
    onSelectTable: (id) => { state.tableId = id; state.view = "table"; render(); },
  });
  setTitle();
}

main();
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_table_view.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/static/js/graph.js src/vcl/viewer/static/js/tableview.js src/vcl/viewer/static/js/main.js tests/e2e/test_table_view.py
git commit -m "feat(spa): table-level lineage graph with dagre layout"
```

---

### Task 4: Column view (column graph + hop/recreate SQL)

**Files:**
- Create: `src/vcl/viewer/static/js/columnview.js`
- Modify: `src/vcl/viewer/static/js/main.js`
- Test: `tests/e2e/test_column_view.py`

**Interfaces:**
- Consumes: `api`, `renderGraph`/`lineageLabel`/`lineageClasses` (Task 3).
- Produces:
  - `columnview.js` exports `async function showColumnGraph(tableId, direction)` — fetches `api.tableColumnGraph(tableId, direction)`, renders it; tapping a **column node** fetches `api.recreate(nodeId)` and shows its SQL in the detail panel; tapping an **edge** fetches `api.hop(src, dst)` and shows that hop's SQL (or a note for `swap` edges whose `hop_sql` is `null`). It writes to `#sql-title` and `#sql-text`.
- The Column-view tab and the Copy button are wired in `main.js`.

- [ ] **Step 1: Write the failing test**

```python
# tests/e2e/test_column_view.py
import pytest

pytestmark = pytest.mark.e2e


def _open_columns(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.click("#tab-columns")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def test_column_graph_shows_focus_table_columns(page, live_server):
    _open_columns(page, live_server)
    ids = page.evaluate("window.__cy.nodes().map(n => n.id())")
    assert "dw.orders.amount" in ids
    # upstream chain reaches the source column
    assert "src_sales.orders_raw.amount" in ids


def test_select_column_node_shows_recreate_sql(page, live_server):
    _open_columns(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders.amount').emit('tap')")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    sql = page.inner_text("#sql-text")
    assert "WITH" in sql.upper()                 # full inline-to-src recreate SQL
    assert "src_sales.orders_raw" in sql


def test_click_select_edge_shows_hop_sql(page, live_server):
    _open_columns(page, live_server)
    # tap a non-swap edge (its hop_sql is non-null)
    page.evaluate("""() => {
      const e = window.__cy.edges()
        .filter(x => x.data('transform_kind') === 'select')[0];
      e.emit('tap');
    }""")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.inner_text("#sql-title").lower().startswith("hop")


def test_copy_button_copies_sql(page, live_server, context):
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    _open_columns(page, live_server)
    page.evaluate("window.__cy.getElementById('dw.orders.amount').emit('tap')")
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    page.click("#copy-btn")
    clip = page.evaluate("navigator.clipboard.readText()")
    assert "WITH" in clip.upper()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_column_view.py -v`
Expected: FAIL — the Column-view tab does nothing (no `showColumnGraph` wired); the SQL panel stays empty.

- [ ] **Step 3: Write minimal implementation**

```javascript
// src/vcl/viewer/static/js/columnview.js
import { api } from "./api.js";
import { renderGraph, lineageLabel, lineageClasses } from "./graph.js";

function showSql(title, sql) {
  document.getElementById("sql-title").textContent = title;
  document.getElementById("sql-text").textContent = sql;
}

export async function showColumnGraph(tableId, direction) {
  const data = await api.tableColumnGraph(tableId, direction);
  const container = document.getElementById("cy");
  renderGraph(container, data, {
    label: lineageLabel,
    classer: lineageClasses,
    onNodeTap: async (n) => {
      const r = await api.recreate(n.id);
      showSql("Recreate: " + n.id,
              r.recreate_sql || "(source/leaf column — no recreate SQL)");
    },
    onEdgeTap: async (e) => {
      const r = await api.hop(e.source, e.target);
      showSql(`Hop: ${e.source} → ${e.target}`,
              r.hop_sql || "(swap edge — no per-hop SQL)");
    },
  });
}
```

```javascript
// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";
import { showColumnGraph } from "./columnview.js";

const state = { tableId: null, view: "table", direction: "both" };

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

async function render() {
  if (!state.tableId) return;
  setTitle();
  if (state.view === "table") {
    await showTableGraph(state.tableId, state.direction, {
      onRecenter: (id) => { state.tableId = id; render(); },
    });
  } else {
    await showColumnGraph(state.tableId, "upstream");
  }
}

function wireToolbar() {
  document.getElementById("tab-table").addEventListener("click", () => {
    state.view = "table"; render();
  });
  document.getElementById("tab-columns").addEventListener("click", () => {
    state.view = "column"; render();
  });
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    if (state.view === "table") render();
  });
  document.getElementById("copy-btn").addEventListener("click", () => {
    const text = document.getElementById("sql-text").textContent || "";
    if (text) navigator.clipboard.writeText(text);
  });
}

async function main() {
  wireToolbar();
  await initBrowse({
    onSelectTable: (id) => { state.tableId = id; state.view = "table"; render(); },
  });
  setTitle();
}

main();
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_column_view.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/static/js/columnview.js src/vcl/viewer/static/js/main.js tests/e2e/test_column_view.py
git commit -m "feat(spa): column-level graph with hop and recreate SQL panel"
```

---

### Task 5: Build-health panel

**Files:**
- Create: `src/vcl/viewer/static/js/health.js`
- Modify: `src/vcl/viewer/static/js/main.js`
- Test: `tests/e2e/test_health.py`

**Interfaces:**
- Consumes: `api.health()` (Task 1).
- Produces:
  - `health.js` exports `async function showHealth()` — fetches `api.health()`, renders the build report (`data.report`) into `#health-panel` as formatted JSON, and unhides the panel.
  - The `#health-btn` is wired in `main.js`.

- [ ] **Step 1: Write the failing test**

```python
# tests/e2e/test_health.py
import pytest

pytestmark = pytest.mark.e2e


def test_health_panel_shows_build_report(page, live_server):
    page.goto(live_server)
    page.click("#health-btn")
    page.wait_for_function(
        "!document.getElementById('health-panel').hasAttribute('hidden')")
    text = page.inner_text("#health-panel")
    # repo_min has dw.report_stg with no swap -> appears in the report's no_swap list
    assert "no_swap" in text
    assert "report_stg" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_health.py -v`
Expected: FAIL — clicking `#health-btn` does nothing; `#health-panel` stays hidden/empty.

- [ ] **Step 3: Write minimal implementation**

```javascript
// src/vcl/viewer/static/js/health.js
import { api } from "./api.js";

export async function showHealth() {
  const panel = document.getElementById("health-panel");
  const data = await api.health();
  panel.textContent = JSON.stringify(data.report, null, 2);
  panel.removeAttribute("hidden");
}
```

In `src/vcl/viewer/static/js/main.js`, add the import at the top:

```javascript
import { showHealth } from "./health.js";
```

and add this line inside `wireToolbar()` (e.g. after the copy-btn handler):

```javascript
  document.getElementById("health-btn").addEventListener("click", () => { showHealth(); });
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_health.py -v`
Then the full suite: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: PASS — all pytest + all e2e tests green; e2e auto-skip cleanly if run without the browser.

- [ ] **Step 5: Commit**

```bash
git add src/vcl/viewer/static/js/health.js src/vcl/viewer/static/js/main.js tests/e2e/test_health.py
git commit -m "feat(spa): build-health panel"
```

---

## Self-Review

**Spec §9 coverage:**
- Screen 1 (Browse — pick schema/table, canonical tables only, free-text search) → Task 2 `browse.js` over `/api/tables` (staging already excluded server-side); search wired; `test_browse_*`.
- Screen 2 (Table view — upstream-left/downstream-right graph, recenter on node click, staging clearly marked) → Task 3 dagre `LR` graph, `onRecenter`, staging node class + `⟨stg⟩` badge + dashed swap edges; `test_table_view`.
- Screen 3 (Column view — per-column lineage across hops; click line → `hop_sql`; select node → `recreate_sql`; staging marked) → Task 4 `columnview.js` over `/api/tables/{id}/column-graph`, node-tap→recreate, edge-tap→hop (with swap-null note), copy button; `test_column_view`.
- "Runtime does only graph lookups + precomputed SQL, no parsing/Vertica" → SPA only `fetch`es `/api/*` (Global Constraints); no SQL/DB code in `static/`.
- Build-health page (spec §10, "Build health page in the UI") → Task 5 `health.js`; `test_health`.
- Deployment (spec §12: bundled frontend, graph lib included, no CDN) → vendored Cytoscape/dagre committed under `static/vendor/`, referenced same-origin; no build step (Task 1).

**Out-of-scope (correctly absent):** auth (spec §13), live/on-demand lineage, write features, query-history. `_stg` collapse-by-default-then-expand (spec §9) is simplified to "staging always shown and clearly marked" — staging nodes are rendered and badged rather than collapsed; this satisfies the visibility requirement (req 1 exclusion is browse-only and is honored) while keeping the smoke-tested SPA simple. Flagged here as the one intentional simplification.

**Placeholder scan:** every code step contains complete, runnable code. The only environment-dependent action (downloading the vendored libs) has exact pinned URLs and a recorded-fallback instruction. The Task-1 `main.js` is a deliberate working slice (reach the API), replaced wholesale in Task 2 — not a placeholder.

**Type/handle consistency:** DOM ids are stable across tasks (`#table-list`, `.table-item[data-id]`, `#view-title`, `#tab-table`, `#tab-columns`, `#dir-toggle`, `#cy`, `#sql-title`, `#sql-text`, `#copy-btn`, `#health-btn`, `#health-panel`). `window.__cy` is set by `renderGraph` and read by every e2e graph test. Edge element `data` carries `source`/`target`/`transform_kind` consistently between `graph.js` and the `hop` lookup. `renderGraph`'s `{label, classer, onNodeTap, onEdgeTap}` contract is identical in `tableview.js` and `columnview.js`.
