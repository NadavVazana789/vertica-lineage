// src/vcl/viewer/static/js/tableview.js
//
// The lineage view: each table is a compound "box" containing its columns as
// child nodes, with column -> column edges. Staging tables collapse by default.
//   - tap a column        -> its recreate SQL
//   - tap a line          -> that hop's SQL (falls back to the produced column's
//                            recreate SQL when the line spans collapsed staging)
//   - tap the focused box  -> expand/collapse its staging
//   - tap another box      -> recenter onto that table
import { api } from "./api.js";
import { renderGraph, collapseGraph } from "./graph.js";
import { buildCompound, typeMapFor } from "./compound.js";
import { setSql } from "./sqlpanel.js";
import { showMenu } from "./contextmenu.js";
import { highlightAncestors } from "./highlight.js";

async function showRecreate(colId) {
  setSql("Recreate: " + colId, "");
  try {
    const r = await api.recreate(colId);
    setSql("Recreate: " + colId,
           r.recreate_sql || "(source/leaf column — no recreate SQL)");
  } catch (err) {
    setSql("Recreate: " + colId, "Failed to load recreate SQL: " + err.message);
  }
}

export async function showTableGraph(tableId, direction,
                                     { expanded, isCurrent, onRecenter, onToggleStaging }) {
  const colGraph = await api.tableColumnGraph(tableId, direction);
  const origById = {};
  for (const n of colGraph.nodes) origById[n.id] = n;

  // Collapse staging columns unless their table is expanded.
  const collapsed = collapseGraph(colGraph, (realColId) => {
    const n = origById[realColId];
    return n ? expanded.has(n.table_id) : false;
  });

  const expandableTables = new Set();
  for (const realColId of collapsed.expandable) {
    const n = origById[realColId];
    if (n) expandableTables.add(n.table_id);
  }

  const typeById = await typeMapFor(collapsed.nodes);
  if (isCurrent && !isCurrent()) return; // a newer render superseded this one

  const elements = buildCompound(collapsed, {
    focusTableId: tableId, typeById, expandableTables, expanded,
  });

  const cy = renderGraph(document.getElementById("cy"), elements, {
    label: (n) => n.label,
    classer: (n) => n._classes || "",
    onNodeTap: (n) => {
      if (n.parent) {
        showRecreate(n.id);                 // tap a column -> its recreate SQL
        highlightAncestors(cy, n.id);       // + dim non-ancestors of this column
      } else if (expandableTables.has(n.id)) {
        onToggleStaging(n.id);              // tap any table box with staging -> expand/collapse it
      }
    },
    onNodeCxtTap: (n, ev) => {
      const tid = n.parent || n.id;         // right-click a table (or its column) -> menu
      const items = [{ label: "Go to table: " + tid, action: () => onRecenter(tid) }];
      if (expandableTables.has(tid)) {
        items.push({
          label: (expanded.has(tid) ? "Collapse" : "Expand") + " staging",
          action: () => onToggleStaging(tid),
        });
      }
      const oe = ev && ev.originalEvent;
      showMenu(oe ? oe.clientX : 120, oe ? oe.clientY : 120, items);
    },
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
  });
}
