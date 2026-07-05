// src/vcl/viewer/static/js/api.js
const BASE = "/api";

async function getJSON(path) {
  const res = await fetch(BASE + path);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${path}`);
  return res.json();
}

function qs(params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") p.set(k, v);
  }
  const s = p.toString();
  return s ? "?" + s : "";
}

export const api = {
  health: () => getJSON("/health"),
  schemas: () => getJSON("/schemas"),
  tables: (schema, q) => getJSON("/tables" + qs({ schema, q })),
  tableColumns: (id) => getJSON(`/tables/${encodeURIComponent(id)}/columns`),
  tableGraph: (id, dir) =>
    getJSON(`/tables/${encodeURIComponent(id)}/graph` + qs({ direction: dir })),
  tableColumnGraph: (id, dir) =>
    getJSON(`/tables/${encodeURIComponent(id)}/column-graph` + qs({ direction: dir })),
  recreate: (colId) => getJSON(`/columns/${encodeURIComponent(colId)}/recreate`),
  hop: (src, dst) => getJSON("/column-edges/hop" + qs({ src, dst })),
};
