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
