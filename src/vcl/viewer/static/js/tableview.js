// src/vcl/viewer/static/js/tableview.js
import { api } from "./api.js";
import { renderGraph, collapseGraph, lineageLabel, lineageClasses } from "./graph.js";

// Columns never change within a session, so cache them across re-renders
// (expanding/collapsing staging re-renders the whole graph).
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

function nodeLabel(n, columns, expandable, expanded) {
  const head =
    lineageLabel(n) +
    (expandable.has(n.id) ? (expanded.has(n.id) ? "  ⊖" : "  ⊕") : "");
  const lines = columns.map((c) => (c.data_type ? `${c.name} : ${c.data_type}` : c.name));
  return lines.length ? `${head}\n${"─".repeat(Math.min(head.length + 2, 28))}\n${lines.join("\n")}` : head;
}

// `expanded` is a Set of real table ids whose staging should be shown.
// onToggleStaging(realId) flips a real table's expansion; onRecenter(id) refocuses.
export async function showTableGraph(tableId, direction, { expanded, onRecenter, onToggleStaging }) {
  const data = await api.tableGraph(tableId, direction);
  const collapsed = collapseGraph(data, (realId) => expanded.has(realId));
  const { expandable, swapMap } = collapsed;

  // Fetch (cached) columns for every visible node so each table node can show
  // its column list with types under the table name.
  const colsByTable = {};
  await Promise.all(
    collapsed.nodes.map((n) =>
      columnsFor(n.id).then((cols) => { colsByTable[n.id] = cols; })
    )
  );

  const container = document.getElementById("cy");
  renderGraph(container, collapsed, {
    label: (n) => nodeLabel(n, colsByTable[n.id] || [], expandable, expanded),
    classer: lineageClasses,
    onNodeTap: (n) => {
      if (expandable.has(n.id)) {
        onToggleStaging(n.id);                 // real table with staging: expand/collapse
      } else if (n.is_staging && swapMap[n.id]) {
        onToggleStaging(swapMap[n.id]);        // a shown staging node: collapse its parent
      } else {
        onRecenter(n.id);                      // source / leaf: recenter
      }
    },
  });
}
