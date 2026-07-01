# Dim-Ancestors Highlight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user tap a column (or a lineage edge) in the column-lineage graph to highlight that column's full upstream ancestry and dim everything else, clearing on a background tap.

**Architecture:** Client-side only. A new `js/highlight.js` module computes the ancestor closure via Cytoscape's built-in directed `.predecessors()` and toggles a `dimmed` class; `graph.js` gains a `.dimmed` opacity style + a background-tap clear handler; `tableview.js` calls the highlighter from its existing column and edge tap handlers (which still show recreate/hop SQL). No API, build, compiler, or artifact change.

**Tech Stack:** Vanilla ES modules (no build step), Cytoscape.js (vendored), FastAPI static serve, pytest + pytest-playwright e2e (home-only; auto-skips without playwright/chromium).

## Global Constraints

- No API/backend/artifact change — feature is entirely in `src/vcl/viewer/static/js/`.
- ES modules, no build step; after editing static JS a browser needs a hard refresh (Ctrl+Shift+R) — irrelevant to pytest which loads fresh.
- Ancestry = Cytoscape directed `.predecessors()` over the already-rendered (staging-collapsed) graph. No manual BFS.
- Dim = a `dimmed` class; dim intensity is `opacity: 0.12` in ONE style rule.
- A table box (compound parent) stays lit if ≥1 of its columns is highlighted; non-contributing columns within a lit box still dim (columns+edges granularity).
- Existing behavior must be preserved: tap column → recreate SQL; tap edge → hop SQL; tap table box → expand/collapse staging; right-click → menu.
- e2e tests carry `pytestmark = pytest.mark.e2e` and must auto-skip when playwright/chromium is absent (existing conftest handles skip; keep the marker).
- Run Python via `.\.venv\Scripts\python.exe`; tests via `.\.venv\Scripts\python.exe -m pytest -q`. e2e subset: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_highlight.py -q`.
- Commit messages end with: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
- Full suite stays green (baseline 139 passed; new e2e cases run only at home).

### Reference: existing code this plan touches

- `graph.js` `renderGraph(container, data, { label, classer, onNodeTap, onEdgeTap, onNodeCxtTap })` builds the Cytoscape instance, stores it on `window.__cy`, and `return cy`. `buildStyle(dark)` returns the style array.
- `tableview.js` `showTableGraph(...)` calls `renderGraph(...)` (return value currently unused) and passes `onNodeTap` (column branch = `if (n.parent) showRecreate(n.id)`) and `onEdgeTap` (`highlight target = e.target`, shows hop SQL).
- Column node ids are `schema.table.column`; a column node's `data('parent')` is its table box id `schema.table`.
- e2e helper pattern (from `tests/e2e/test_table_view.py`): `page.goto(live_server)`, click `#table-list .table-item[data-id='dw.orders']`, `page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")`, drive interactions with `window.__cy.getElementById(id).emit('tap')`, inspect with `.hasClass(...)` / `.style('opacity')`.

---

### Task 1: Ancestor highlight module + graph wiring + tap wiring

**Files:**
- Create: `src/vcl/viewer/static/js/highlight.js`
- Modify: `src/vcl/viewer/static/js/graph.js` (add `.dimmed` style rule; add background-tap clear in `renderGraph`)
- Modify: `src/vcl/viewer/static/js/tableview.js` (capture `cy`; call highlighter from column tap + edge tap)
- Create (test, first): `tests/e2e/test_highlight.py`

**Interfaces:**
- Produces: `highlightAncestors(cy, colId)` and `clearHighlight(cy)` exported from `js/highlight.js`.
  - `highlightAncestors(cy, colId)`: clears any prior highlight, then dims every element not in `{colId node} ∪ colId.predecessors() ∪ their parents`. No-op-safe if `colId` is missing.
  - `clearHighlight(cy)`: removes the `dimmed` class from all elements.

- [ ] **Step 1: Write the failing e2e test**

Create `tests/e2e/test_highlight.py`:

```python
# tests/e2e/test_highlight.py
import pytest

pytestmark = pytest.mark.e2e


def _open_table(page, live_server, table_id="dw.orders"):
    page.goto(live_server)
    page.click(f"#table-list .table-item[data-id='{table_id}']")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")


def _first_col_with_ancestor(page):
    # Return a column node id that has at least one predecessor (so an ancestry exists).
    return page.evaluate("""() => {
      const n = window.__cy.nodes().filter(x =>
        x.data('parent') && x.predecessors().nodes().length > 0)[0];
      return n ? n.id() : null;
    }""")


def test_tap_column_dims_non_ancestors_and_keeps_chain_lit(page, live_server):
    _open_table(page, live_server)
    col = _first_col_with_ancestor(page)
    assert col, "fixture should have a column with an ancestor"
    page.evaluate(f"window.__cy.getElementById('{col}').emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    # the tapped column and its whole ancestor chain (+ their table boxes) stay lit
    lit_ok = page.evaluate(f"""() => {{
      const n = window.__cy.getElementById('{col}');
      const keep = n.union(n.predecessors());
      const withBoxes = keep.union(keep.parents());
      return withBoxes.every(e => !e.hasClass('dimmed'));
    }}""")
    assert lit_ok is True
    # at least one non-ancestor element is dimmed
    assert page.evaluate("window.__cy.elements('.dimmed').length > 0")
    # recreate SQL still shows (existing behavior preserved)
    page.wait_for_function(
        "document.getElementById('sql-text').innerText.trim().length > 0")
    assert page.inner_text("#sql-title").lower().startswith("recreate")


def test_tap_background_clears_highlight(page, live_server):
    _open_table(page, live_server)
    col = _first_col_with_ancestor(page)
    page.evaluate(f"window.__cy.getElementById('{col}').emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    # tapping empty canvas (core tap: ev.target === cy) clears the dim
    page.evaluate("window.__cy.emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length === 0")


def test_tap_edge_highlights_target_ancestry(page, live_server):
    _open_table(page, live_server)
    col = _first_col_with_ancestor(page)
    # tap an edge whose target is that column -> highlight the target's ancestry
    page.evaluate(f"""() => {{
      const e = window.__cy.edges().filter(x => x.target().id() === '{col}')[0];
      e.emit('tap');
    }}""")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    lit_ok = page.evaluate(f"""() => {{
      const n = window.__cy.getElementById('{col}');
      const keep = n.union(n.predecessors()).union(n.predecessors().parents());
      return keep.every(e => !e.hasClass('dimmed'));
    }}""")
    assert lit_ok is True
```

- [ ] **Step 2: Run the e2e test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_highlight.py -q`
Expected: FAIL (not skipped — chromium is installed at home). The `.dimmed` elements never appear because nothing applies the class; `wait_for_function` times out.

- [ ] **Step 3: Create the highlight module**

Create `src/vcl/viewer/static/js/highlight.js`:

```javascript
// src/vcl/viewer/static/js/highlight.js
//
// Ancestor-focus highlight for the column-lineage graph: given a column node,
// dim everything that is NOT part of its upstream ancestry so the user can see
// exactly what builds that column, all the way back to sources. Uses Cytoscape's
// directed .predecessors() (transitive incoming closure: ancestor nodes + the
// edges linking them). Table boxes (compound parents) of highlighted columns are
// kept lit via .parents(). Pure functions of (cy, id); no module state.

export function clearHighlight(cy) {
  if (cy) cy.elements().removeClass("dimmed");
}

export function highlightAncestors(cy, colId) {
  if (!cy) return;
  clearHighlight(cy);
  const node = cy.getElementById(colId);
  if (!node || node.empty()) return; // unknown id -> nothing to do
  let keep = node.union(node.predecessors());
  keep = keep.union(keep.parents());   // keep contributing table boxes lit
  cy.elements().not(keep).addClass("dimmed");
}
```

- [ ] **Step 4: Add the dim style + background-tap clear to graph.js**

In `src/vcl/viewer/static/js/graph.js`, import the clearer at the top:

```javascript
// src/vcl/viewer/static/js/graph.js
import { clearHighlight } from "./highlight.js";
```

In `buildStyle(dark)`, add this entry to the returned style array (after the `edge.swap` rule):

```javascript
    // Ancestor-focus: non-highlighted nodes/edges fade so the ancestry stands out.
    { selector: ".dimmed", style: { "opacity": 0.12 } },
```

In `renderGraph`, after the existing tap handlers are registered (just before `window.__cy = cy;`), add a background-tap clear:

```javascript
  // Tapping empty canvas (core tap: ev.target is the core itself) clears highlight.
  cy.on("tap", (ev) => { if (ev.target === cy) clearHighlight(cy); });
```

- [ ] **Step 5: Wire the highlighter into tableview.js taps**

In `src/vcl/viewer/static/js/tableview.js`, import the highlighter:

```javascript
import { highlightAncestors } from "./highlight.js";
```

Capture the Cytoscape instance from `renderGraph` — change `renderGraph(document.getElementById("cy"), elements, {` to:

```javascript
  const cy = renderGraph(document.getElementById("cy"), elements, {
```

In the column branch of `onNodeTap`, add the highlight call after `showRecreate`:

```javascript
    onNodeTap: (n) => {
      if (n.parent) {
        showRecreate(n.id);                 // tap a column -> its recreate SQL
        highlightAncestors(cy, n.id);       // + dim non-ancestors of this column
      } else if (expandableTables.has(n.id)) {
        onToggleStaging(n.id);              // tap any table box with staging -> expand/collapse it
      }
    },
```

In `onEdgeTap`, add the highlight call for the edge's target column (after the `setSql(`Hop:` ...)` line that starts the panel):

```javascript
    onEdgeTap: async (e) => {
      highlightAncestors(cy, e.target);     // dim non-ancestors of the column this line points to
      // Prefer the per-hop SQL; if this line spans collapsed staging there is no
      // single hop, so fall back to the produced column's full recreate SQL.
      setSql(`Hop: ${e.source} → ${e.target}`, "");
      try {
        const r = await api.hop(e.source, e.target);
        setSql(`Hop: ${e.source} → ${e.target}`,
               r.hop_sql || "(swap edge — no per-hop SQL)");
      } catch (err) {
        showRecreate(e.target);
      }
    },
```

- [ ] **Step 6: Run the e2e test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_highlight.py -q`
Expected: PASS (3 tests).

- [ ] **Step 7: Run the full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: green — `142 passed` (139 baseline + 3 new e2e), no regressions.

- [ ] **Step 8: Commit**

```bash
git add src/vcl/viewer/static/js/highlight.js src/vcl/viewer/static/js/graph.js src/vcl/viewer/static/js/tableview.js tests/e2e/test_highlight.py
git commit -m "feat(viewer): dim non-ancestors on column/edge tap (ancestor focus)"
```

---

### Task 2: Visual verification — opacity values, dark mode, screenshot

**Files:**
- Modify: `tests/e2e/test_highlight.py` (add opacity-value + dark-mode assertions)
- Modify (only if the screenshot shows a problem): `src/vcl/viewer/static/js/graph.js` (add a `:parent.dimmed` override)

**Interfaces:**
- Consumes: `highlightAncestors` / `clearHighlight` from Task 1; the `.dimmed` style.

**Purpose:** confirm the dim actually renders (computed opacity, not just the class) and behaves in dark mode, and resolve the spec's `:parent.dimmed` open question against a real screenshot.

- [ ] **Step 1: Add opacity + dark-mode assertions (test first)**

Append to `tests/e2e/test_highlight.py`:

```python
def _tap_first_ancestor_col(page):
    col = _first_col_with_ancestor(page)
    page.evaluate(f"window.__cy.getElementById('{col}').emit('tap')")
    page.wait_for_function("window.__cy.elements('.dimmed').length > 0")
    return col


def test_dimmed_elements_have_reduced_opacity(page, live_server):
    _open_table(page, live_server)
    _tap_first_ancestor_col(page)
    # a dimmed element renders at the configured low opacity; a lit one at full.
    dim_op = page.evaluate(
        "parseFloat(window.__cy.elements('.dimmed')[0].style('opacity'))")
    assert dim_op < 0.3
    lit_op = page.evaluate("""() => {
      const lit = window.__cy.elements().filter(e => !e.hasClass('dimmed'))[0];
      return parseFloat(lit.style('opacity'));
    }""")
    assert lit_op > 0.8


def test_highlight_works_in_dark_mode(page, live_server):
    _open_table(page, live_server)
    page.click("#theme-btn")  # toggle to dark; graph re-renders
    page.wait_for_function("document.body.classList.contains('dark')")
    page.wait_for_function("window.__cy && window.__cy.nodes().length > 0")
    _tap_first_ancestor_col(page)
    assert page.evaluate("window.__cy.elements('.dimmed').length > 0")
```

- [ ] **Step 2: Run the new tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/e2e/test_highlight.py -q`
Expected: PASS. If `test_dimmed_elements_have_reduced_opacity` fails because a dimmed compound PARENT keeps a lit child readable oddly (parent opacity compounding), proceed to Step 3; otherwise skip it.

- [ ] **Step 3: (Conditional) resolve parent-box opacity if the screenshot shows a problem**

Only if Step 2 or the Step 4 screenshot shows a dimmed table box washing out its lit columns. In `buildStyle`, add after the `.dimmed` rule:

```javascript
    // A dimmed table box shouldn't further fade the (already-correctly-styled)
    // lit columns kept inside a partially-highlighted table; fade only its own chrome.
    { selector: ":parent.dimmed", style: { "background-opacity": 0.05, "opacity": 1 } },
```

Re-run Step 2 until green. If Step 2 already passed and the screenshot looks right, do NOT add this rule (YAGNI).

- [ ] **Step 4: Capture a verification screenshot**

Write a temporary script (scratchpad) that launches the app against the demo artifact and screenshots a highlighted graph, OR use a throwaway Playwright snippet. Concretely, run this from the project root with the venv python (adjust artifact path to an existing built demo, e.g. `examples/warehouse_demo/lineage.duckdb`):

```
.\.venv\Scripts\python.exe -m pytest tests/e2e/test_highlight.py -q
```

then take a screenshot inside a scratch Playwright script:

```python
# scratchpad/shot.py — run with PYTHONPATH=. via the venv python
from playwright.sync_api import sync_playwright
# (reuse tests/e2e/conftest live_server pattern, or point at a running `vcl serve`)
# navigate, open dw.orders, tap a column with an ancestor, screenshot #cy to
# scratchpad/highlight.png, then view it.
```

Save the screenshot to the session scratchpad and view it to confirm the ancestry is clearly legible and the rest is visibly dimmed in both light and dark themes. (This step is manual verification; it produces an artifact, not a committed file.)

- [ ] **Step 5: Run the full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: green — `144 passed` (142 + 2 new e2e), no regressions.

- [ ] **Step 6: Commit**

```bash
git add tests/e2e/test_highlight.py src/vcl/viewer/static/js/graph.js
git commit -m "test(viewer): assert dim opacity + dark-mode highlight; screenshot-verified"
```

---

## Self-Review

**Spec coverage:**
- Tap column → highlight ancestry + keep recreate SQL → Task 1 Step 5 + `test_tap_column_dims_non_ancestors_and_keeps_chain_lit`. ✓
- Tap edge → highlight target's ancestry + keep hop SQL → Task 1 Step 5 + `test_tap_edge_highlights_target_ancestry`. ✓
- Dim = opacity on columns+edges, table box lit if any column highlighted → `.dimmed` rule + `.parents()` keep + lit_ok assertion. ✓
- Tap background clears; re-tap moves; re-render resets → background-tap handler + `clearHighlight` at start of `highlightAncestors` + fresh cy per render → `test_tap_background_clears_highlight`. ✓
- Isolated testable module → `highlight.js` (two pure functions). ✓
- Source/leaf column (no ancestors) → `.predecessors()` empty, keep = node + box → covered by the general logic (no separate task needed; behavior is correct by construction). ✓
- Playwright e2e + screenshot → Tasks 1 & 2. ✓
- `:parent.dimmed` open question → Task 2 Step 3 (conditional). ✓

**Placeholder scan:** No TBD/TODO. The only conditional step (Task 2 Step 3) is gated on an observed screenshot/opacity problem — correct TDD/YAGNI shape, with the exact fix code provided. The screenshot step (Task 2 Step 4) is inherently manual but names the exact artifact path, table, and action.

**Type consistency:** `highlightAncestors(cy, colId)` / `clearHighlight(cy)` used identically in `highlight.js`, `graph.js` (import `clearHighlight`), and `tableview.js` (import `highlightAncestors`). `.dimmed` class name consistent across style rule, module, and all test assertions. `cy` captured from `renderGraph`'s return in `tableview.js`.

**Note on counts:** `142`/`144` assume 3 + 2 new e2e cases at home; the org suite skips all e2e, so the number differs there — the green suite is the gate, not the literal count.
