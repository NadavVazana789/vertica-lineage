// src/vcl/viewer/static/js/columnview.js
//
// Column view: like the table view it groups columns into table boxes, but it
// does NOT collapse staging (so every hop is visible) and the taps surface SQL:
// tapping a column shows its recreate SQL, tapping a line shows that hop's SQL.
import { api } from "./api.js";
import { renderGraph } from "./graph.js";
import { buildCompound, typeMapFor } from "./compound.js";
import { setSql } from "./sqlpanel.js";

export async function showColumnGraph(tableId, direction, { isCurrent, onRecenter } = {}) {
  if (window.__cy) { try { window.__cy.destroy(); } catch (e) {} window.__cy = null; }
  const data = await api.tableColumnGraph(tableId, direction);
  const typeById = await typeMapFor(data.nodes);
  if (isCurrent && !isCurrent()) return; // a newer render superseded this one

  const elements = buildCompound(data, { focusTableId: tableId, typeById });

  renderGraph(document.getElementById("cy"), elements, {
    label: (n) => n.label,
    classer: (n) => n._classes || "",
    onNodeTap: async (n) => {
      if (!n.parent) {                 // a table box -> recenter onto it
        if (onRecenter) onRecenter(n.id);
        return;
      }
      setSql("Recreate: " + n.id, "");
      try {
        const r = await api.recreate(n.id);
        setSql("Recreate: " + n.id,
               r.recreate_sql || "(source/leaf column — no recreate SQL)");
      } catch (err) {
        setSql("Recreate: " + n.id, "Failed to load recreate SQL: " + err.message);
      }
    },
    onEdgeTap: async (e) => {
      setSql(`Hop: ${e.source} → ${e.target}`, "");
      try {
        const r = await api.hop(e.source, e.target);
        setSql(`Hop: ${e.source} → ${e.target}`,
               r.hop_sql || "(swap edge — no per-hop SQL)");
      } catch (err) {
        setSql(`Hop: ${e.source} → ${e.target}`, "Failed to load hop SQL: " + err.message);
      }
    },
  });
}
