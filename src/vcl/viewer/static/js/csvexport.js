// src/vcl/viewer/static/js/csvexport.js
// Pure aggregation over a column-graph (shape: API ColumnGraph). No DOM, no fetch.
//
// upstreamRows  : for each non-staging source table, the columns of THAT table
//                 used to build the selected table (group-by over nodes).
// downstreamRows: for each non-staging consumer table, the columns of the
//                 SELECTED table used by it (forward reachability).

// "schema.name" -> ["schema", "name"] splitting on the first dot only.
function splitTableId(tableId) {
  const i = tableId.indexOf(".");
  return i < 0 ? [tableId, ""] : [tableId.slice(0, i), tableId.slice(i + 1)];
}

// Turn a Map<table_id, Set<colName>> into sorted [schema, table, "a, b"] rows.
function toRows(byTable) {
  const rows = [];
  for (const [tableId, names] of byTable) {
    const [schema, table] = splitTableId(tableId);
    const cols = [...names].sort().join(", ");
    rows.push([schema, table, cols]);
  }
  rows.sort((a, b) => (a[0] === b[0] ? a[1].localeCompare(b[1]) : a[0].localeCompare(b[0])));
  return rows;
}

export function upstreamRows(colGraph, focusTableId) {
  const byTable = new Map();
  for (const n of colGraph.nodes) {
    if (n.table_id === focusTableId || n.is_staging) continue;
    if (!byTable.has(n.table_id)) byTable.set(n.table_id, new Set());
    byTable.get(n.table_id).add(n.name);
  }
  return toRows(byTable);
}

export function downstreamRows(colGraph, focusTableId) {
  const nodeById = new Map(colGraph.nodes.map((n) => [n.id, n]));

  // forward adjacency: src column id -> [dst column id, ...]
  const adj = new Map();
  for (const e of colGraph.edges) {
    if (!adj.has(e.src)) adj.set(e.src, []);
    adj.get(e.src).push(e.dst);
  }

  const byTable = new Map(); // consumer table_id -> Set<focus column name>
  const focusCols = colGraph.nodes.filter((n) => n.table_id === focusTableId);

  for (const f of focusCols) {
    // BFS forward from this focus column; traverse through staging, record
    // every non-staging, non-focus table reached, attributed to f's name.
    const visited = new Set([f.id]);
    const queue = [f.id];
    while (queue.length) {
      const cur = queue.shift();
      for (const nxt of adj.get(cur) || []) {
        if (visited.has(nxt)) continue;
        visited.add(nxt);
        queue.push(nxt);
        const dn = nodeById.get(nxt);
        if (!dn || dn.table_id === focusTableId || dn.is_staging) continue;
        if (!byTable.has(dn.table_id)) byTable.set(dn.table_id, new Set());
        byTable.get(dn.table_id).add(f.name);
      }
    }
  }
  return toRows(byTable);
}
