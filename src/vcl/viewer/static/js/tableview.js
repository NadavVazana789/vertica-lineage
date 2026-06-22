// src/vcl/viewer/static/js/tableview.js
import { api } from "./api.js";
import { renderGraph, collapseGraph, lineageLabel, lineageClasses } from "./graph.js";

// `expanded` is a Set of real table ids whose staging should be shown.
// onToggleStaging(realId) flips a real table's expansion; onRecenter(id) refocuses.
export async function showTableGraph(tableId, direction, { expanded, onRecenter, onToggleStaging }) {
  const data = await api.tableGraph(tableId, direction);
  const collapsed = collapseGraph(data, (realId) => expanded.has(realId));
  const { expandable, swapMap } = collapsed;
  const container = document.getElementById("cy");

  const label = (n) =>
    lineageLabel(n) +
    (expandable.has(n.id) ? (expanded.has(n.id) ? "  ⊖" : "  ⊕") : "");

  renderGraph(container, collapsed, {
    label,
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
