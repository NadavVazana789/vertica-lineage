// src/vcl/viewer/static/js/columnview.js
import { api } from "./api.js";
import { renderGraph, lineageLabel, lineageClasses } from "./graph.js";

function showSql(title, sql) {
  document.getElementById("sql-title").textContent = title;
  document.getElementById("sql-text").textContent = sql;
}

export async function showColumnGraph(tableId, direction, { isCurrent } = {}) {
  // Null out __cy immediately so tests waiting on window.__cy correctly
  // wait for this view's new Cytoscape instance, not the previous one.
  if (window.__cy) { try { window.__cy.destroy(); } catch (e) {} window.__cy = null; }
  const data = await api.tableColumnGraph(tableId, direction);
  if (isCurrent && !isCurrent()) return; // a newer render superseded this one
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
