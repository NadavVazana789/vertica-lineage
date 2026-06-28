// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";
import { showHealth } from "./health.js";
import { showTableInfo } from "./tableinfo.js";
import { clearSql } from "./sqlpanel.js";
import { api } from "./api.js";
import { upstreamRows, downstreamRows } from "./csvexport.js";
import { toCsv, downloadCsv } from "./csv.js";

const state = {
  tableId: null,
  direction: "both",
  expanded: new Set(), // real table ids whose staging is currently expanded
};

// Navigation history (Back button). Each entry is a {tableId, expanded}.
const history = [];

function setTitle() {
  document.getElementById("view-title").textContent = state.tableId || "Select a table";
}

function updateBackBtn() {
  document.getElementById("back-btn").disabled = history.length === 0;
}

function pushHistory() {
  if (state.tableId) {
    history.push({ tableId: state.tableId, expanded: new Set(state.expanded) });
    updateBackBtn();
  }
}

// Renders are async (they fetch). If two are kicked off close together, an older
// one must not clobber the newer graph. Each render takes a token; the view only
// paints if still current.
let renderSeq = 0;

async function render() {
  if (!state.tableId) return;
  const token = ++renderSeq;
  const isCurrent = () => token === renderSeq;
  setTitle();
  await showTableGraph(state.tableId, state.direction, {
    expanded: state.expanded,
    isCurrent,
    onRecenter: (id) => focusTable(id),
    onToggleStaging: (id) => {
      if (state.expanded.has(id)) state.expanded.delete(id);
      else state.expanded.add(id);
      render();
    },
  });
}

// Focus a table (records history, resets staging expansion + SQL).
function focusTable(id) {
  pushHistory();
  state.tableId = id;
  document.getElementById("csv-btn").disabled = false;
  state.expanded = new Set();
  clearSql();
  showTableInfo(id);
  render();
}

function goBack() {
  const prev = history.pop();
  if (!prev) return;
  state.tableId = prev.tableId;
  document.getElementById("csv-btn").disabled = false;
  state.expanded = prev.expanded;
  clearSql();
  showTableInfo(state.tableId);
  render();
  updateBackBtn();
}

async function downloadSources() {
  if (!state.tableId) return;
  const dirs = state.direction === "both" ? ["upstream", "downstream"] : [state.direction];
  for (const dir of dirs) {
    const g = await api.tableColumnGraph(state.tableId, dir);
    const rows = dir === "upstream"
      ? upstreamRows(g, state.tableId)
      : downstreamRows(g, state.tableId);
    const csv = toCsv(["schema", "table", "columns_used"], rows);
    const suffix = dir === "upstream" ? "_sources.csv" : "_consumers.csv";
    downloadCsv(state.tableId + suffix, csv);
  }
}

function wireTheme() {
  const btn = document.getElementById("theme-btn");
  const apply = (dark) => {
    document.body.classList.toggle("dark", dark);
    btn.textContent = dark ? "Light" : "Dark";
  };
  apply(localStorage.getItem("vcl-theme") === "dark");
  btn.addEventListener("click", () => {
    const dark = !document.body.classList.contains("dark");
    localStorage.setItem("vcl-theme", dark ? "dark" : "light");
    apply(dark);
    render(); // rebuild the graph so node/label colors follow the new theme
  });
}

function wireToolbar() {
  document.getElementById("back-btn").addEventListener("click", goBack);
  document.getElementById("csv-btn").addEventListener("click", downloadSources);
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    render();
  });
  document.getElementById("copy-btn").addEventListener("click", () => {
    const text = document.getElementById("sql-text").textContent || "";
    if (text) navigator.clipboard.writeText(text);
  });
  document.getElementById("health-btn").addEventListener("click", () => {
    showHealth();
  });
  wireTheme();
}

async function main() {
  wireToolbar();
  // Right-click on the graph is used to "open" a table — suppress the browser menu.
  document.getElementById("cy").addEventListener("contextmenu", (e) => e.preventDefault());
  await initBrowse({ onSelectTable: (id) => focusTable(id) });
  setTitle();
}

main();
