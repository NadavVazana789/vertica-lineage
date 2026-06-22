// src/vcl/viewer/static/js/compound.js
// Build Cytoscape compound elements from a column-level graph: one parent box
// per table (labelled with the table id) containing its columns as child nodes,
// plus the column -> column edges. Shared by the table view and column view.
//
// Each node carries a precomputed `label` and `_classes` so the caller can pass
// renderGraph a trivial `label: n => n.label` / `classer: n => n._classes`.
import { api } from "./api.js";

// Column lists never change within a session, so cache them across re-renders.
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

// Fetch (cached) column data types for every table present in `nodes`,
// returning a { columnId: dataType } map for labels.
export async function typeMapFor(nodes) {
  const tableIds = [...new Set(nodes.map((n) => n.table_id))];
  const typeById = {};
  await Promise.all(
    tableIds.map((tid) =>
      columnsFor(tid).then((cols) => {
        for (const c of cols) typeById[c.id] = c.data_type;
      })
    )
  );
  return typeById;
}

function typeClasses(n) {
  return [n.is_staging ? "staging" : "", n.is_source ? "source" : ""]
    .filter(Boolean).join(" ");
}

// graph: { nodes:[{id,table_id,name,is_staging,is_source}], edges:[{src,dst,transform_kind}] }
// opts.focusTableId   -> table id to highlight (parent gets the "focus" class)
// opts.typeById       -> { columnId: dataType } for column labels
// opts.expandableTables-> Set of table ids that have staging (shown as ⊕/⊖)
// opts.expanded       -> Set of expanded table ids (drives ⊖ vs ⊕)
export function buildCompound(graph, opts = {}) {
  const { focusTableId, typeById = {}, expandableTables = new Set(), expanded = new Set() } = opts;

  const tables = new Map(); // table_id -> {is_staging, is_source}
  for (const n of graph.nodes) {
    if (!tables.has(n.table_id)) {
      tables.set(n.table_id, { is_staging: n.is_staging, is_source: n.is_source });
    }
  }

  const nodes = [];
  for (const [tid, meta] of tables) {
    const marker = expandableTables.has(tid) ? (expanded.has(tid) ? "  ⊖" : "  ⊕") : "";
    nodes.push({
      id: tid,
      label: tid + marker,
      _isTable: true,
      _classes: typeClasses(meta),
    });
  }
  for (const n of graph.nodes) {
    const t = typeById[n.id];
    nodes.push({
      ...n,
      parent: n.table_id,
      label: n.name + (t ? ` : ${t}` : ""),
      _classes: typeClasses(n),
    });
  }

  return { focus: focusTableId, nodes, edges: graph.edges };
}
