// src/vcl/viewer/static/js/graph.js
import { clearHighlight } from "./highlight.js";
let dagreRegistered = false;

function ensureDagre() {
  if (!dagreRegistered && window.cytoscape && window.cytoscapeDagre) {
    window.cytoscape.use(window.cytoscapeDagre);
    dagreRegistered = true;
  }
}

// Built per-render so node/parent label colors follow the light/dark theme.
function buildStyle(dark) {
  const parentLabel = dark ? "#cdd9e5" : "#33414f";
  const parentBorder = dark ? "#3a4a5d" : "#b0bcc8";
  return [
    { selector: "node", style: {
        "label": "data(label)", "font-size": 10, "color": "#fff",
        "font-family": "ui-monospace, monospace",
        "text-valign": "center", "text-halign": "center",
        "text-wrap": "wrap", "text-justification": "left",
        "background-color": "#4a7a55", "shape": "round-rectangle",
        "width": "label", "height": "label", "padding": "6px" } },
    { selector: "node.source", style: { "background-color": "#3366cc" } },
    { selector: "node.staging", style: {
        "background-color": "#cc8833", "border-width": 2, "border-color": "#aa6600" } },
    { selector: "node.focus", style: { "border-width": 3, "border-color": "#000" } },
    // Compound parent = a table box wrapping its column child-nodes.
    { selector: ":parent", style: {
        "label": "data(label)", "font-size": 12, "font-weight": "bold",
        "color": parentLabel, "text-valign": "top", "text-halign": "center",
        "text-margin-y": -2, "font-family": "system-ui, sans-serif",
        "background-color": "#7f8c9b", "background-opacity": dark ? 0.16 : 0.10,
        "border-width": 1, "border-color": parentBorder,
        "shape": "round-rectangle", "padding": "12px" } },
    { selector: ":parent.source", style: { "border-color": "#3366cc", "border-width": 2 } },
    { selector: ":parent.staging", style: {
        "border-color": "#cc8833", "border-width": 2, "background-color": "#cc8833" } },
    { selector: ":parent.focus", style: { "border-color": dark ? "#fff" : "#111", "border-width": 3 } },
    { selector: "edge", style: {
        "width": 1.5, "line-color": "#999", "target-arrow-color": "#999",
        "target-arrow-shape": "triangle", "curve-style": "bezier" } },
    { selector: "edge.swap", style: {
        "line-color": "#cc8833", "target-arrow-color": "#cc8833", "line-style": "dashed" } },
    // Ancestor-focus: non-highlighted nodes/edges fade so the ancestry stands out.
    { selector: ".dimmed", style: { "opacity": 0.12 } },
  ];
}

export function renderGraph(container, data, { label, classer, onNodeTap, onEdgeTap, onNodeCxtTap }) {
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
    style: buildStyle(document.body.classList.contains("dark")),
    layout: { name: "dagre", rankDir: "LR", nodeSep: 30, rankSep: 70 },
    minZoom: 0.2,
    maxZoom: 2.5,
  });
  if (data.focus) cy.getElementById(data.focus).addClass("focus");
  if (onNodeTap) cy.on("tap", "node", (ev) => onNodeTap(ev.target.data()));
  if (onEdgeTap) cy.on("tap", "edge", (ev) => onEdgeTap(ev.target.data()));
  if (onNodeCxtTap) cy.on("cxttap", "node", (ev) => onNodeCxtTap(ev.target.data(), ev));
  // Tapping empty canvas (core tap: ev.target is the core itself) clears highlight.
  cy.on("tap", (ev) => { if (ev.target === cy) clearHighlight(cy); });
  window.__cy = cy;
  return cy;
}

// Collapse staging (*_stg) nodes out of a {focus, nodes, edges} graph unless the
// real table they swap into is "expanded". A staging node S is built then renamed
// into a real table R via a `swap` edge (S -> R); when S is collapsed we drop it
// and re-point every edge that touched S onto R, so the graph reads
// source -> real-table directly. `isExpanded(realId, byId)` decides per real node.
// Returns the rewritten graph plus `expandable` (real-node ids that HAVE staging)
// and `swapMap` (staging id -> real id), which the table view uses to drive taps.
export function collapseGraph(data, isExpanded) {
  const swapMap = {};
  for (const e of data.edges) {
    if (e.transform_kind === "swap") swapMap[e.src] = e.dst;
  }
  const byId = {};
  for (const n of data.nodes) byId[n.id] = n;
  const expandable = new Set(Object.values(swapMap));

  function shown(id) {
    const n = byId[id];
    if (!n || !n.is_staging) return true;
    const real = swapMap[id];
    if (!real) return true; // staging with no swap target — can't collapse it
    return isExpanded(real, byId);
  }
  const resolve = (id) => (shown(id) ? id : swapMap[id]);

  const nodes = data.nodes.filter((n) => shown(n.id));
  const seen = new Set();
  const edges = [];
  for (const e of data.edges) {
    const src = resolve(e.src);
    const dst = resolve(e.dst);
    if (src === dst) continue; // dropped swap edges collapse to self-loops
    const key = `${src}__${dst}__${e.transform_kind}`;
    if (seen.has(key)) continue;
    seen.add(key);
    edges.push({ ...e, src, dst });
  }
  return { focus: data.focus, nodes, edges, expandable, swapMap };
}

export function lineageLabel(n) {
  return n.name + (n.is_staging ? "  ⟨stg⟩" : "");
}

export function lineageClasses(n) {
  return [n.is_staging ? "staging" : "", n.is_source ? "source" : ""]
    .filter(Boolean).join(" ");
}
