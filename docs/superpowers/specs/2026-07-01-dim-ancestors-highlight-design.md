# Dim-Ancestors Highlight — Design

Date: 2026-07-01
Branch: feat/spa-ux (SPA/viewer work; same branch as current iteration)
Status: Approved (brainstorming), pending implementation plan

## Summary

In the column-lineage graph, clicking a column (or a lineage edge) should let the
user see, at a glance, exactly what builds that column — its full transitive
upstream ancestry — by highlighting that sub-graph and dimming everything else.
Today a tap on a column shows its recreate SQL and a tap on an edge shows the
hop SQL, but there is no visual way to isolate "what feeds this column, all the
way back to sources," which is hard to trace by eye on a wide graph.

This is a **client-side-only** viewer feature. The column graph is already loaded
into Cytoscape, so the ancestry is computed in the browser via Cytoscape's
built-in directed `.predecessors()`; nothing changes in the API, build pipeline,
compiler, or artifact.

## Goals / Non-goals

### Goals
- Tap a **column node** → highlight that column + its full upstream ancestor
  closure (nodes + connecting edges); dim everything else. The existing recreate
  SQL still shows.
- Tap an **edge** → highlight the ancestry of the edge's **target** column (the
  column it points to), including that edge. The existing hop SQL still shows.
- Dim = reduced opacity on every column node and edge NOT in the ancestry. A
  table box (compound parent) stays fully lit if ≥1 of its columns is
  highlighted; otherwise it dims too.
- **Tap empty canvas** clears the highlight; tapping another column/edge moves
  it; any re-render (direction toggle, staging expand/collapse, recenter) resets
  it naturally (fresh Cytoscape instance).
- Isolate the ancestry logic in one small, testable module.

### Non-goals
- No downstream/"descendants" highlight (this is ancestors only; the direction
  toggle already controls which lineage is fetched).
- No backend/API/artifact change; no new persisted state.
- No change to the recreate-SQL / hop-SQL panels, staging collapse, browse,
  CSV export, or context menu.
- No highlight persistence across renders.

## Architecture

### Components

- **`src/vcl/viewer/static/js/highlight.js`** (new, small — one job):
  - `highlightAncestors(cy, colId)` — given the Cytoscape instance and a column
    node id: compute `node = cy.getElementById(colId)`; `anc = node.predecessors()`
    (directed: all upstream nodes + connecting edges); `keep = anc.union(node)`;
    `keep = keep.union(keep.parents())` (so contributing table boxes stay lit).
    Then `cy.elements().not(keep).addClass("dimmed")`. Recompute from scratch each
    call: first `clearHighlight(cy)` so a re-tap replaces the previous highlight.
  - `clearHighlight(cy)` — `cy.elements().removeClass("dimmed")`.
  - Both are pure functions of `(cy, id)`; no module state.
- **`src/vcl/viewer/static/js/graph.js`**:
  - `buildStyle`: add `{ selector: ".dimmed", style: { "opacity": 0.12 } }`
    (Cytoscape `opacity` applies to both nodes and edges; `:parent.dimmed` inherits
    it acceptably — a single rule suffices).
  - `renderGraph`: register a core background-tap handler
    `cy.on("tap", (ev) => { if (ev.target === cy) clearHighlight(cy); })` so
    tapping empty canvas clears. (Node/edge taps are handled by existing
    `onNodeTap`/`onEdgeTap`.)
- **`src/vcl/viewer/static/js/tableview.js`**:
  - In the column branch of `onNodeTap` (`if (n.parent)`), after `showRecreate(n.id)`,
    call `highlightAncestors(cy, n.id)`.
  - In `onEdgeTap`, after kicking off the hop SQL, call
    `highlightAncestors(cy, e.target)`.
  - `cy` is the instance returned by `renderGraph`; capture it
    (`const cy = renderGraph(...)`).

### Data flow (per tap)

```
tap column colId            tap edge (src -> dst)
   │                            │
   │ showRecreate(colId)        │ hop SQL for src->dst
   ▼                            ▼
highlightAncestors(cy, colId)  highlightAncestors(cy, dst)
   │  clearHighlight(cy)
   │  keep = colId.predecessors() ∪ colId ∪ their .parents()
   ▼
cy.elements().not(keep).addClass("dimmed")   → non-ancestry dims

tap empty canvas → clearHighlight(cy)        → all opacity restored
```

### Why `.predecessors()`

Cytoscape's `.predecessors()` returns the transitive closure of incoming
directed edges (all ancestor nodes AND the edges linking them) in one call,
exactly matching "all the way to the ancestors" over the already-rendered
(staging-collapsed) graph. No manual BFS, no new graph traversal code.

## Error handling / edge cases

- **Source/leaf column (no ancestors):** `.predecessors()` is empty; `keep` is
  just the column + its table box, so everything else dims — correctly signalling
  the column has no upstream builder in the current view.
- **Edge spanning collapsed staging:** the edge's `target` is a real column id in
  the rendered graph, so `highlightAncestors(cy, e.target)` works on what is
  actually shown (consistent with how hop SQL already falls back).
- **Tap a table box (expandable):** unchanged — it toggles staging and re-renders,
  which resets any highlight. Not treated as a highlight trigger.
- **Missing id / destroyed cy:** `getElementById` returns an empty collection;
  `.predecessors()`/`.not()` are no-ops — no throw.

## Testing

- **Playwright e2e** (`tests/e2e/`, home-only; auto-skips when playwright/chromium
  absent so the org suite stays green):
  - Load a table column graph, tap a column that has an ancestor, assert at least
    one non-ancestor element has class `dimmed` and the ancestor chain elements do
    NOT; assert the recreate SQL panel still populated.
  - Tap empty canvas, assert no element has class `dimmed`.
  - Tap an edge, assert the highlight reflects the target column's ancestry.
- **Manual/screenshot:** a Playwright screenshot of a highlighted graph to verify
  the dim/lit contrast visually before completion.
- Full suite stays green (baseline 139 passed; new e2e cases run only at home).

## Open questions / risks

- **Dim intensity (0.12):** chosen for strong contrast; trivially tunable in the
  single style rule if it reads too faint in dark mode.
- **`:parent.dimmed` opacity inheritance:** a dimmed parent box also fades its
  (already-dimmed) children; since kept parents are explicitly excluded from
  `dimmed`, lit columns in a lit box render at full opacity. If Cytoscape parent
  opacity compounds oddly, a `:parent.dimmed` override can be added — decided at
  implementation against a screenshot.
