// src/vcl/viewer/static/js/tableview.js
//
// Table view: each table is a compound "box" containing its columns as child
// nodes, with column -> column lineage edges (the line for each column points
// back to the column(s) that produced it in the previous hop). Staging tables
// are collapsed by default; tapping the focused table expands/collapses its
// staging, tapping any OTHER table recenters onto it.
import { api } from "./api.js";
import { renderGraph, collapseGraph } from "./graph.js";

// Column lists never change within a session, so cache them across re-renders.
const _colCache = new Map();
async function columnsFor(id) {
  if (_colCache.has(id)) return _colCache.get(id);
  let cols;
  try {
    cols = await api.tableColumns(id);
  } catch (e) {
    cols = [];
  }
  _colCache.set(id, cols);
  return cols;
}

export async function showTableGraph(tableId, direction, { expanded, isCurrent, onRecenter, onToggleStaging }) {
  const colGraph = await api.tableColumnGraph(tableId, direction);
  const origById = {};
  for (const n of colGraph.nodes) origById[n.id] = n;

  // Collapse staging columns unless their table is expanded.
  const collapsed = collapseGraph(colGraph, (realColId) => {
    const n = origById[realColId];
    return n ? expanded.has(n.table_id) : false;
  });

  // Tables that have staging (so they can be expanded): the real columns that a
  // staging column swaps into, mapped back to their table.
  const expandableTables = new Set();
  for (const realColId of collapsed.expandable) {
    const n = origById[realColId];
    if (n) expandableTables.add(n.table_id);
  }

  // Per-table metadata + per-column data types for labels.
  const tables = new Map(); // table_id -> {is_staging, is_source}
  for (const n of collapsed.nodes) {
    if (!tables.has(n.table_id)) {
      tables.set(n.table_id, { is_staging: n.is_staging, is_source: n.is_source });
    }
  }
  const typeById = {};
  await Promise.all(
    [...tables.keys()].map((tid) =>
      columnsFor(tid).then((cols) => {
        for (const c of cols) typeById[c.id] = c.data_type;
      })
    )
  );

  // Build compound elements: one parent node per table + one child per column.
  const nodes = [];
  for (const [tid, meta] of tables) {
    const head =
      tid + (expandableTables.has(tid) ? (expanded.has(tid) ? "  ⊖" : "  ⊕") : "");
    nodes.push({
      id: tid,
      label: head,
      _isTable: true,
      _classes: [
        meta.is_staging ? "staging" : "",
        meta.is_source ? "source" : "",
      ].filter(Boolean).join(" "),
    });
  }
  for (const n of collapsed.nodes) {
    const t = typeById[n.id];
    nodes.push({
      ...n,
      parent: n.table_id,
      label: n.name + (t ? ` : ${t}` : ""),
      _classes: [
        n.is_staging ? "staging" : "",
        n.is_source ? "source" : "",
      ].filter(Boolean).join(" "),
    });
  }

  if (isCurrent && !isCurrent()) return; // a newer render superseded this one
  const container = document.getElementById("cy");
  renderGraph(container, { focus: tableId, nodes, edges: collapsed.edges }, {
    label: (n) => n.label,
    classer: (n) => n._classes || "",
    onNodeTap: (n) => {
      const tid = n.parent || n.id; // a column resolves to its table
      if (tid === tableId && expandableTables.has(tid)) {
        onToggleStaging(tid);       // tap the focused table to expand/collapse staging
      } else {
        onRecenter(tid);            // tap any other table to navigate to it
      }
    },
    onEdgeTap: async (e) => {
      // The line points to the column it produced — show that column's recreate SQL.
      const colId = e.target;
      document.getElementById("sql-title").textContent = "Recreate: " + colId;
      try {
        const r = await api.recreate(colId);
        document.getElementById("sql-text").textContent =
          r.recreate_sql || "(source/leaf column — no recreate SQL)";
      } catch (err) {
        document.getElementById("sql-text").textContent =
          "Failed to load recreate SQL: " + err.message;
      }
    },
  });
}
