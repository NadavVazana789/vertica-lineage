// src/vcl/viewer/static/js/graph.js
let dagreRegistered = false;

function ensureDagre() {
  if (!dagreRegistered && window.cytoscape && window.cytoscapeDagre) {
    window.cytoscape.use(window.cytoscapeDagre);
    dagreRegistered = true;
  }
}

const STYLE = [
  { selector: "node", style: {
      "label": "data(label)", "font-size": 10, "color": "#fff",
      "text-valign": "center", "text-halign": "center",
      "background-color": "#4a7a55", "shape": "round-rectangle",
      "width": "label", "height": "label", "padding": "6px" } },
  { selector: "node.source", style: { "background-color": "#3366cc" } },
  { selector: "node.staging", style: {
      "background-color": "#cc8833", "border-width": 2, "border-color": "#aa6600" } },
  { selector: "node.focus", style: { "border-width": 3, "border-color": "#000" } },
  { selector: "edge", style: {
      "width": 1.5, "line-color": "#999", "target-arrow-color": "#999",
      "target-arrow-shape": "triangle", "curve-style": "bezier" } },
  { selector: "edge.swap", style: {
      "line-color": "#cc8833", "target-arrow-color": "#cc8833", "line-style": "dashed" } },
];

export function renderGraph(container, data, { label, classer, onNodeTap, onEdgeTap }) {
  if (window.__cy) { try { window.__cy.destroy(); } catch (e) {} window.__cy = null; }
  ensureDagre();
  const elements = [];
  for (const n of data.nodes) {
    elements.push({
      data: { ...n, id: n.id, label: label(n) },
      classes: classer ? classer(n) : "",
    });
  }
  for (const e of data.edges) {
    elements.push({
      data: {
        id: `${e.src}__${e.dst}__${e.transform_kind}`,
        source: e.src, target: e.dst, transform_kind: e.transform_kind,
      },
      classes: e.transform_kind === "swap" ? "swap" : "",
    });
  }
  const cy = window.cytoscape({
    container,
    elements,
    style: STYLE,
    layout: { name: "dagre", rankDir: "LR", nodeSep: 30, rankSep: 70 },
  });
  if (data.focus) cy.getElementById(data.focus).addClass("focus");
  if (onNodeTap) cy.on("tap", "node", (ev) => onNodeTap(ev.target.data()));
  if (onEdgeTap) cy.on("tap", "edge", (ev) => onEdgeTap(ev.target.data()));
  window.__cy = cy;
  return cy;
}

export function lineageLabel(n) {
  return n.name + (n.is_staging ? "  ⟨stg⟩" : "");
}

export function lineageClasses(n) {
  return [n.is_staging ? "staging" : "", n.is_source ? "source" : ""]
    .filter(Boolean).join(" ");
}
