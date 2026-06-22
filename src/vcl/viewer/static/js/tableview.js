// src/vcl/viewer/static/js/tableview.js
import { api } from "./api.js";
import { renderGraph, lineageLabel, lineageClasses } from "./graph.js";

export async function showTableGraph(tableId, direction, { onRecenter }) {
  const data = await api.tableGraph(tableId, direction);
  const container = document.getElementById("cy");
  renderGraph(container, data, {
    label: lineageLabel,
    classer: lineageClasses,
    onNodeTap: (n) => onRecenter(n.id),
  });
}
