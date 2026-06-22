// src/vcl/viewer/static/js/tableview.js
//
// Table view: each table is a compound "box" containing its columns as child
// nodes, with column -> column lineage edges. Staging tables are collapsed by
// default. Tapping the focused table's box expands/collapses its staging;
// tapping another table's box recenters onto it; tapping a column opens the
// column view; clicking a line shows that column's recreate SQL.
import { api } from "./api.js";
import { renderGraph, collapseGraph } from "./graph.js";
import { buildCompound, typeMapFor } from "./compound.js";
import { setSql } from "./sqlpanel.js";

export async function showTableGraph(tableId, direction,
                                     { expanded, isCurrent, onRecenter, onToggleStaging, onOpenColumns }) {
  const colGraph = await api.tableColumnGraph(tableId, direction);
  const origById = {};
  for (const n of colGraph.nodes) origById[n.id] = n;

  // Collapse staging columns unless their table is expanded.
  const collapsed = collapseGraph(colGraph, (realColId) => {
    const n = origById[realColId];
    return n ? expanded.has(n.table_id) : false;
  });

  // Tables that have staging (so they can be expanded).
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

  renderGraph(document.getElementById("cy"), elements, {
    label: (n) => n.label,
    classer: (n) => n._classes || "",
    onNodeTap: (n) => {
      if (n.parent) {
        onOpenColumns(n.parent);    // tap a column -> column view for its table
      } else if (n.id === tableId && expandableTables.has(n.id)) {
        onToggleStaging(n.id);      // tap the focused table box -> expand/collapse staging
      } else {
        onRecenter(n.id);           // tap another table box -> navigate to it
      }
    },
    onEdgeTap: async (e) => {
      // The line points to the column it produced — show that column's recreate SQL.
      const colId = e.target;
      setSql("Recreate: " + colId, "");
      try {
        const r = await api.recreate(colId);
        setSql("Recreate: " + colId,
               r.recreate_sql || "(source/leaf column — no recreate SQL)");
      } catch (err) {
        setSql("Recreate: " + colId, "Failed to load recreate SQL: " + err.message);
      }
    },
  });
}
